import asyncio
import ipaddress
import re
import shlex
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

from rich.markdown import Markdown
from rich.text import Text
from textual.app import App
from textual.widgets import Input, RichLog, Static

from src.core.artificial_intelligence import ArtificialIntelligence
from src.tools.scanner import (
    ScanPlan,
    ScanSafetyError,
    build_scan_plan,
    format_command,
    run_scan,
)
from src.services.memory import MemoryStore, new_assessment_id


SYSTEM_PROMPT = (
    Path(__file__).resolve().parents[2] / "prompt" / "security.md"
).read_text(encoding="utf-8")


class Dashboard(App):
    CSS = """
        Screen {
            background: transparent
        }
        #chat-log {
            height: 1fr;
            margin: 1 2;
            border: tall $primary;
            overflow-y: scroll;
        }
        #activity {
            height: 1;
            margin: 0 2;
            color: $text-muted;
        }
        #ai-stream {
            height: 8;
            margin: 0 2;
            padding: 0 1;
            border: round $secondary;
            overflow-y: auto;
            display: none;
        }
        Input {
            dock: bottom;
            margin: 1 2;
        }
    """

    def __init__(self):
        super().__init__(ansi_color=True)
        self.ai = ArtificialIntelligence()
        self.memory_enabled = self.ai.settings.memory_enabled
        self.memory_store = None
        self.memory_error = None
        try:
            self.memory_store = MemoryStore(
                self.ai.settings.memory_path,
                self.ai.settings.memory_index_path,
                self.ai.settings.memory_approved_dirs,
            )
            if self.memory_enabled:
                self.conversation_history = self.memory_store.load_conversation()
            else:
                self.conversation_history = []
        except Exception as error:
            self.memory_error = str(error)
            self.conversation_history = []
        self.pending_scan: ScanPlan | None = None
        self.scan_cancel_event: threading.Event | None = None
        self.scan_started_at: float | None = None
        self.activity_message = "Ready"
        self.activity_frame = 0
        self.ai_stream_text = ""

    def compose(self):
        yield RichLog(id="chat-log", highlight=True, markup=True)
        yield Static(id="ai-stream")
        yield Static("Ready", id="activity")
        yield Input(placeholder="Ask Valentina, or use /scan <URL-or-IP>...")

    def on_mount(self) -> None:
        self.set_interval(0.15, self._animate_activity)

    def _animate_activity(self) -> None:
        if not self.is_mounted:
            return
        frames = ("⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏")
        if self.scan_started_at is None:
            rendered = self.activity_message
        else:
            elapsed = int(time.monotonic() - self.scan_started_at)
            suffix = " · /stop to cancel" if self.scan_cancel_event is not None else ""
            rendered = f"{frames[self.activity_frame % len(frames)]} {self.activity_message} · {elapsed}s{suffix}"
            self.activity_frame += 1
        self.query_one("#activity", Static).update(rendered)

    def _set_activity(self, message: str) -> None:
        self.activity_message = message
        self._animate_activity()

    def _scanner_progress(self, event: dict) -> None:
        if event.get("type") == "tool_started":
            message = f"Running {event['name']} ({event['index']}/{event['total']})"
        else:
            message = (
                f"{event['name']}: {event['status']} · {event['findings']} filtered findings "
                f"({event['completed']}/{event['total']} checks)"
            )
        self.call_from_thread(self._set_activity, message)

    def _append_ai_chunk(self, chunk: str) -> None:
        self.ai_stream_text += chunk
        self.query_one("#ai-stream", Static).update(Markdown(self.ai_stream_text))

    @staticmethod
    def _write_labeled(log: RichLog, label: str, content: str, style: str) -> None:
        line = Text(label, style=style)
        line.append(content)
        log.write(line)

    async def on_input_submitted(self, event: Input.Submitted):
        user_text = event.value.strip()
        if not user_text:
            return

        log = self.query_one("#chat-log", RichLog)
        event.input.value = ""
        self._write_labeled(log, "You: ", user_text, "bold cyan")

        if self.pending_scan is not None:
            await self._handle_pending_scan_command(user_text, log)
            return

        if user_text == "/stop":
            if self.scan_cancel_event is None:
                log.write("No scan is currently running.")
            else:
                self.scan_cancel_event.set()
                self._set_activity("Stopping active check; remaining checks will be skipped")
                log.write("Cancellation requested. Waiting for the active scanner to stop...")
            return

        if user_text == "/scan" or user_text.startswith("/scan "):
            await self._prepare_scan(user_text, log)
            return

        if user_text == "/memory" or user_text.startswith("/memory "):
            await self._handle_memory_command(user_text, log)
            return

        if user_text == "/pentests" or user_text.startswith("/pentests "):
            await self._handle_pentests_command(user_text, log)
            return

        if user_text in {"/confirm", "/cancel"}:
            log.write("There is no pending scan to confirm or cancel.")
            return

        if self.scan_cancel_event is not None:
            log.write("A scan is running. Use /stop to cancel it before starting another request.")
            return

        self._set_activity("Valentina is thinking")
        self.scan_started_at = time.monotonic()
        log.write("[bold magenta]Valentina is thinking...[/bold magenta]")

        def show_tool_call(tool_call):
            section = tool_call.arguments.get("section", "unknown")
            log.write(f"[bold yellow]Reading local system information: {section}[/bold yellow]")

        def show_tool_result(_tool_call, result):
            limit = 3000
            visible_result = result[:limit]
            if len(result) > limit:
                visible_result += "\n… (tool output truncated in chat)"
            log.write(Text(visible_result))

        memory_context = ""
        allow_context = self._can_send_memory_context()
        if self.memory_enabled and self.memory_store is not None and allow_context:
            try:
                memory_context = await asyncio.to_thread(self._retrieve_context, user_text)
            except Exception as error:
                log.write(Text(f"Local memory retrieval unavailable: {error}"))
        response = await self.ai.chat_with_tools(
            user_text,
            SYSTEM_PROMPT,
            on_tool_call=show_tool_call,
            on_tool_result=show_tool_result,
            conversation_history=self.conversation_history if allow_context else [],
            memory_context=memory_context,
        )
        log.write("[bold magenta]Valentina:[/bold magenta]")
        log.write(Markdown(response.content or ""))
        log.write("-" * 20)
        self.conversation_history.extend((
            {"role": "user", "content": user_text},
            {"role": "assistant", "content": response.content or ""},
        ))
        self.conversation_history = self.conversation_history[-20:]
        if self.memory_enabled and self.memory_store is not None:
            try:
                await asyncio.to_thread(self.memory_store.append_conversation_turn, user_text, response.content or "")
            except OSError as error:
                log.write(Text(f"Could not save conversation history: {error}"))
        self.scan_started_at = None
        self._set_activity("Ready")

    def _retrieve_context(self, query: str) -> str:
        if self.memory_store is None:
            return ""
        settings = self.ai.settings
        chunks = []
        remaining = settings.memory_context_chars
        for hit in self.memory_store.search(query, limit=settings.memory_top_k):
            block = f"[Historical local source: {hit.source}#{hit.section}; modified {hit.modified_at}]\n{hit.content}"
            if len(block) > remaining:
                block = block[:remaining]
            if not block:
                break
            chunks.append(block)
            remaining -= len(block)
            if remaining <= 0:
                break

        target = self._target_mentioned(query)
        if target and remaining > 0:
            for record in self.memory_store.search_pentests(target=target)[:3]:
                findings = "; ".join(str(item) for item in record.get("findings", [])[:10]) or "No findings were extracted."
                checks = ", ".join(
                    f"{item.get('name', 'check')}: {item.get('status', 'unknown')}"
                    for item in record.get("checks", [])[:10] if isinstance(item, dict)
                )
                block = (
                    f"[HISTORICAL PENTEST {record.get('assessment_id', 'unknown')} | "
                    f"{record.get('completed_at', 'unknown')} | {record.get('status', 'unknown')} | "
                    f"{record.get('target', target)}]\nChecks: {checks}\nFindings: {findings}\n"
                    "This history does not establish current security and does not authorize a scan."
                )
                chunks.append(block[:remaining])
                remaining -= len(block)
                if remaining <= 0:
                    break
        return "\n\n".join(chunks)

    def _can_send_memory_context(self) -> bool:
        if self.ai.settings.memory_allow_external_context:
            return True
        try:
            hostname = urlsplit(self.ai.settings.base_url).hostname
            if hostname in {"localhost", "localhost.localdomain"}:
                return True
            return bool(hostname and ipaddress.ip_address(hostname).is_loopback)
        except ValueError:
            return False

    @staticmethod
    def _target_mentioned(text: str) -> str | None:
        url_match = re.search(r"https?://[^\s,;]+", text, re.IGNORECASE)
        if url_match:
            parsed = urlsplit(url_match.group(0).rstrip(".,)"))
            if parsed.hostname:
                authority = f"[{parsed.hostname}]" if ":" in parsed.hostname else parsed.hostname
                if parsed.port:
                    authority += f":{parsed.port}"
                return f"{parsed.scheme.lower()}://{authority}"
        match = re.search(
            r"(?<![\w.-])(?:\d{1,3}(?:\.\d{1,3}){3}|(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,})(?![\w.-])",
            text,
            re.IGNORECASE,
        )
        return match.group(0) if match else None

    async def _handle_memory_command(self, user_text: str, log: RichLog) -> None:
        if self.memory_store is None or not self.memory_enabled:
            log.write(Text("Persistent memory is disabled or unavailable." + (f" {self.memory_error}" if self.memory_error else "")))
            return
        try:
            parts = shlex.split(user_text)
        except ValueError as error:
            log.write(Text(f"Invalid memory command: {error}"))
            return
        if len(parts) < 2:
            log.write(Text("/memory remember <text> | edit <id> <text> | search <query> | list | forget <id> | reindex"))
            return
        action = parts[1].lower()
        try:
            if action == "remember" and len(parts) >= 3:
                memory_id = await asyncio.to_thread(self.memory_store.remember, " ".join(parts[2:]))
                log.write(Text(f"Saved private memory {memory_id}."))
            elif action == "edit" and len(parts) >= 4:
                await asyncio.to_thread(self.memory_store.edit, parts[2], " ".join(parts[3:]))
                log.write(Text(f"Updated memory {parts[2]}."))
            elif action == "forget" and len(parts) == 3:
                await asyncio.to_thread(self.memory_store.forget, parts[2])
                log.write(Text(f"Forgot memory {parts[2]} and invalidated its retrieval entry."))
            elif action == "list" and len(parts) == 2:
                memories = await asyncio.to_thread(self.memory_store.list_memories)
                if not memories:
                    log.write(Text("No explicit memories are stored."))
                for memory_id, filename, preview in memories:
                    log.write(Text(f"{memory_id} · {filename}\n{preview}"))
            elif action == "search" and len(parts) >= 3:
                hits = await asyncio.to_thread(self.memory_store.search, " ".join(parts[2:]), self.ai.settings.memory_top_k)
                if not hits:
                    log.write(Text("No matching local memory was found."))
                for hit in hits:
                    log.write(Text(f"{hit.source}#{hit.section} · {hit.modified_at}\n{hit.content}"))
            elif action == "reindex" and len(parts) == 2:
                count = await asyncio.to_thread(self.memory_store.reindex)
                log.write(Text(f"Memory index refreshed; {count} source file(s) changed."))
            else:
                log.write(Text("Usage: /memory remember <text> | edit <id> <text> | search <query> | list | forget <id> | reindex"))
        except Exception as error:
            log.write(Text(f"Memory operation failed: {error}"))

    async def _handle_pentests_command(self, user_text: str, log: RichLog) -> None:
        if self.memory_store is None:
            log.write(Text("Pentest history is unavailable because persistent memory is disabled."))
            return
        try:
            parts = shlex.split(user_text)
        except ValueError as error:
            log.write(Text(f"Invalid pentest-history command: {error}"))
            return
        if len(parts) < 2:
            log.write(Text("/pentests list [YYYY-MM] | show <id> | search [--target HOST] [--from DATE] [--to DATE] [--status STATUS] [--severity VALUE] [--tool NAME] <terms> | compare <earlier-id> <later-id>"))
            return
        action = parts[1].lower()
        try:
            if action == "list" and len(parts) <= 3:
                records = await asyncio.to_thread(self.memory_store.list_pentests, parts[2] if len(parts) == 3 else None)
                if not records:
                    log.write(Text("No historical pentest records found."))
                for record in records:
                    log.write(Text(f"{record.get('assessment_id')} · {record.get('completed_at')} · {record.get('status')} · {record.get('target')}"))
            elif action == "show" and len(parts) == 3:
                text = await asyncio.to_thread(self.memory_store.read_pentest, parts[2])
                log.write(Text("HISTORICAL ASSESSMENT — does not describe current state or authorize testing."))
                log.write(Markdown(text) if not text.lstrip().startswith("{") else Text(text))
            elif action == "compare" and len(parts) == 4:
                result = await asyncio.to_thread(self.memory_store.compare_pentests, parts[2], parts[3])
                log.write(Text(f"Comparing {result['earlier'].get('assessment_id')} with {result['later'].get('assessment_id')} (historical)."))
                log.write(Text("Present in both: " + ("; ".join(result["present_in_both"]) or "None")))
                log.write(Text("Only earlier (not proof fixed): " + ("; ".join(result["only_earlier"]) or "None")))
                log.write(Text("Only later: " + ("; ".join(result["only_later"]) or "None")))
                if result["inconclusive"]:
                    log.write(Text("Comparison is inconclusive because scope or completed checks differ."))
            elif action == "search":
                values = {"--target": "target", "--from": "date_from", "--to": "date_to", "--status": "status", "--severity": "severity", "--tool": "tool"}
                filters = {}
                terms = []
                index = 2
                while index < len(parts):
                    token = parts[index]
                    if token in values:
                        if index + 1 >= len(parts):
                            raise ValueError(f"{token} requires a value.")
                        filters[values[token]] = parts[index + 1]
                        index += 2
                    else:
                        terms.append(token)
                        index += 1
                records = await asyncio.to_thread(self.memory_store.search_pentests, " ".join(terms), **filters)
                if not records:
                    log.write(Text("No matching historical assessments found."))
                for record in records:
                    log.write(Text(f"{record.get('assessment_id')} · {record.get('completed_at')} · {record.get('status')} · {record.get('target')}"))
            else:
                log.write(Text("Use /pentests list, show <id>, search [filters] <terms>, or compare <earlier-id> <later-id>."))
        except Exception as error:
            log.write(Text(f"Pentest history operation failed: {error}"))

    async def _prepare_scan(self, user_text: str, log: RichLog) -> None:
        _, separator, target_text = user_text.partition(" ")
        if not separator or not target_text.strip():
            log.write("Usage: /scan <one URL-or-IP>")
            return

        self._set_activity("Validating target and checking available scanners")
        log.write("Validating the single target and checking available scanners...")
        try:
            plan = await asyncio.to_thread(build_scan_plan, target_text.strip(), self.memory_store)
        except ScanSafetyError as error:
            line = Text("Scan not prepared: ", style="bold red")
            line.append(str(error))
            log.write(line)
            self._set_activity("Ready")
            return
        except Exception as error:
            line = Text("Could not prepare scan: ", style="bold red")
            line.append(str(error))
            log.write(line)
            self._set_activity("Ready")
            return

        if not plan.steps:
            log.write("No supported scanner is available. Install at least one selected CLI scanner and try again.")
            if plan.missing_tools:
                log.write("Unavailable: " + ", ".join(plan.missing_tools))
            self._set_activity("Ready")
            return

        log.write("[bold yellow]Review this exact one-host scan plan:[/bold yellow]")
        log.write(Text("Target origin: " + plan.target.normalized))
        log.write(Text("Resolved addresses: " + ", ".join(plan.target.resolved_ips)))
        log.write("Only this host and origin are in scope; paths, query strings, subdomains, and CIDRs are not scanned.")
        for step in plan.steps:
            line = Text(f"{step.name}: ", style="bold yellow")
            line.append(format_command(step))
            log.write(line)
        if plan.missing_tools:
            log.write(Text("Skipped unavailable checks: " + ", ".join(plan.missing_tools)))
        if plan.history:
            log.write("[bold]Historical records for this exact target (not current evidence):[/bold]")
            for record in plan.history:
                log.write(Text(f"{record.get('completed_at', 'unknown')}: {record.get('summary', '')}"))

        log.write(
            "[bold yellow]Authorization required:[/bold yellow] Confirm that you own or have explicit permission "
            "to test this exact target. Type /confirm to run these commands, or /cancel to discard the plan. "
            "The target and filtered findings summary will be sent to your configured AI provider for explanation; "
            "raw tool output stays local. Prior pentest history is sent only to a loopback AI endpoint or when "
            "MEMORY_ALLOW_EXTERNAL_CONTEXT=true. "
            "The plan expires after two minutes."
        )
        self.pending_scan = plan
        self._set_activity("Awaiting authorization confirmation")

    async def _handle_pending_scan_command(self, user_text: str, log: RichLog) -> None:
        plan = self.pending_scan
        if plan is None:
            return
        if user_text == "/cancel":
            self.pending_scan = None
            log.write("Pending scan discarded. No scanner was run.")
            self._set_activity("Ready")
            return
        if user_text != "/confirm":
            log.write("A scan is waiting for confirmation. Type /confirm to authorize this exact plan or /cancel to discard it.")
            return
        if time.monotonic() - plan.created_at > 120:
            self.pending_scan = None
            log.write("The scan plan expired. Run /scan again to validate the target and review a fresh plan.")
            self._set_activity("Ready")
            return

        self.pending_scan = None
        log.write("[bold yellow]Authorization confirmed. Running the approved checks sequentially...[/bold yellow]")
        assessment_id, assessment_started_at = new_assessment_id()
        self.scan_cancel_event = threading.Event()
        self.scan_started_at = time.monotonic()
        self._set_activity(f"Starting approved checks for {plan.target.normalized}")
        try:
            report = await asyncio.to_thread(
                run_scan,
                plan,
                self._scanner_progress,
                self.scan_cancel_event,
            )
        except Exception as error:
            log.write(f"[bold red]Scan failed:[/bold red] {error}")
            if self.memory_store is not None:
                failed_report = SimpleNamespace(
                    target=plan.target.normalized,
                    completed_at=datetime.now(timezone.utc).isoformat(),
                    results=(),
                    findings=(),
                    cancelled=False,
                    summary="Assessment execution failed before a complete report was produced.",
                )
                try:
                    path = await asyncio.to_thread(
                        self.memory_store.write_pentest,
                        plan,
                        failed_report,
                        assessment_id,
                        assessment_started_at,
                        "failed",
                        str(error),
                    )
                    log.write(Text(f"Failed assessment {assessment_id} recorded at {path}."))
                except OSError as write_error:
                    log.write(Text(f"Assessment record could not be saved: {write_error}"))
            self.scan_cancel_event = None
            self.scan_started_at = None
            self._set_activity("Ready")
            return
        finally:
            self.scan_cancel_event = None
            self.scan_started_at = None

        log.write("[bold]Filtered scan report:[/bold]")
        log.write(Text(report.summary))
        if self.memory_store is not None:
            try:
                path = await asyncio.to_thread(
                    self.memory_store.write_pentest,
                    plan,
                    report,
                    assessment_id,
                    assessment_started_at,
                )
                log.write(Text(f"Historical assessment {assessment_id} saved to {path}."))
            except OSError as error:
                log.write(Text(f"Assessment record could not be saved: {error}"))
        log.write("[bold magenta]Valentina's explanation:[/bold magenta]")
        self._set_activity("Valentina is analyzing the filtered findings")
        self.scan_started_at = time.monotonic()
        self.ai_stream_text = ""
        stream_widget = self.query_one("#ai-stream", Static)
        stream_widget.update("")
        stream_widget.display = True
        received_chunks = [False]

        def on_ai_chunk(chunk: str) -> None:
            received_chunks[0] = True
            self.call_from_thread(self._append_ai_chunk, chunk)

        try:
            explanation = await asyncio.to_thread(
                self.ai.explain_scan_results,
                report.target,
                report.summary,
                list(plan.history) if self._can_send_memory_context() else [],
                on_ai_chunk,
            )
            if not received_chunks[0]:
                stream_widget.update(Markdown(explanation))
        except Exception as error:
            stream_widget.update(f"AI explanation unavailable: {error}")

        log.write("-" * 20)
        self.scan_started_at = None
        self._set_activity("Scan cancelled" if report.cancelled else "Ready")
