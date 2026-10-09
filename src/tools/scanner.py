"""Scoped command plans and summaries for one-host educational assessments."""

from __future__ import annotations

import ipaddress
import json
import os
import re
import shlex
import shutil
import socket
import stat
import subprocess
import threading
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit


MAX_SCAN_SECONDS = 600
MAX_REQUESTS_PER_SECOND = 5
MEMORY_FILE = Path.home() / ".valentina" / "memories" / "pentest_scans.jsonl"


class ScanSafetyError(ValueError):
    """The target or scan plan is outside the supported scope."""


@dataclass(frozen=True)
class ScanTarget:
    normalized: str
    hostname: str
    scheme: str
    port: int
    resolved_ips: tuple[str, ...]
    is_ip: bool


@dataclass(frozen=True)
class ScanStep:
    name: str
    argv: tuple[str, ...]


@dataclass(frozen=True)
class ScanPlan:
    target: ScanTarget
    steps: tuple[ScanStep, ...]
    missing_tools: tuple[str, ...]
    history: tuple[dict, ...]
    created_at: float


@dataclass(frozen=True)
class ToolResult:
    name: str
    argv: tuple[str, ...]
    status: str
    return_code: int | None
    findings: tuple[str, ...]
    note: str = ""


@dataclass(frozen=True)
class ScanReport:
    target: str
    completed_at: str
    results: tuple[ToolResult, ...]
    findings: tuple[str, ...]
    summary: str
    cancelled: bool = False


_ANSI_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
_SECRET_RE = re.compile(
    r"(?i)\b(authorization|cookie|set-cookie|password|passwd|secret|api[_-]?key|access[_-]?token)"
    r"\b\s*[:=]\s*[^\s,;]+"
)


def _normalize_hostname(hostname: str) -> tuple[str, bool]:
    if not hostname or "%" in hostname:
        raise ScanSafetyError("Enter one hostname or IP address; scoped IPv6 addresses are not supported.")

    try:
        address = ipaddress.ip_address(hostname)
    except ValueError:
        host = hostname.rstrip(".").encode("idna").decode("ascii").lower()
        if len(host) > 253:
            raise ScanSafetyError("The hostname is too long.")
        labels = host.split(".")
        if any(
            not label
            or len(label) > 63
            or not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?", label)
            for label in labels
        ):
            raise ScanSafetyError("Enter a valid hostname or IP address.")
        return host, False

    if address.is_multicast or address.is_unspecified or address.is_link_local or (address.is_reserved and not address.is_loopback):
        raise ScanSafetyError("Multicast, link-local, unspecified, and reserved IP addresses are outside the supported scope.")
    return address.compressed, True


def _resolve_host(hostname: str, is_ip: bool) -> tuple[str, ...]:
    if is_ip:
        return (hostname,)
    try:
        records = socket.getaddrinfo(hostname, None, type=socket.SOCK_STREAM)
    except OSError as error:
        raise ScanSafetyError(f"Could not resolve {hostname}: {error}") from error

    addresses = set()
    for record in records:
        address = ipaddress.ip_address(record[4][0].split("%", 1)[0])
        if address.is_multicast or address.is_unspecified or address.is_link_local or (address.is_reserved and not address.is_loopback):
            raise ScanSafetyError("The hostname resolves to a reserved, link-local, or multicast address; scan stopped.")
        if not address.is_global and not (hostname == "localhost" and address.is_loopback):
            raise ScanSafetyError(
                "A hostname must resolve to public addresses. For a private lab, enter its IP directly or use localhost."
            )
        addresses.add(address.compressed)
    if not addresses:
        raise ScanSafetyError(f"No IP addresses were returned for {hostname}.")
    return tuple(sorted(addresses, key=lambda value: (ipaddress.ip_address(value).version, value)))


def validate_target(value: str) -> ScanTarget:
    """Normalize one URL or host and resolve it for explicit scope review."""
    value = value.strip()
    if not value or any(character.isspace() for character in value):
        raise ScanSafetyError("Use `/scan <one URL-or-IP>` with no extra targets.")
    if any(character in value for character in ("*", ",", ";")) or "/" in value and "://" not in value:
        raise ScanSafetyError("CIDRs, wildcards, lists, and path-based scopes are not supported.")

    has_scheme = "://" in value
    if has_scheme:
        try:
            parsed = urlsplit(value)
            port = parsed.port
        except ValueError as error:
            raise ScanSafetyError("The URL has an invalid port or authority.") from error
        if parsed.scheme.lower() not in {"http", "https"}:
            raise ScanSafetyError("Only HTTP and HTTPS URLs are accepted.")
        if parsed.username is not None or parsed.password is not None:
            raise ScanSafetyError("URLs containing usernames or passwords are not accepted.")
        if not parsed.hostname:
            raise ScanSafetyError("The URL must include a hostname or IP address.")
        scheme = parsed.scheme.lower()
        hostname, is_ip = _normalize_hostname(parsed.hostname)
        port = port if port is not None else (443 if scheme == "https" else 80)
        explicit_port = parsed.port is not None
    else:
        try:
            raw_ip = ipaddress.ip_address(value.strip("[]"))
        except ValueError:
            if any(character in value for character in ("/", "?", "#", "@", "[", "]")):
                raise ScanSafetyError("Enter one hostname or IP address, or a full HTTP(S) URL.")
            raw_hostname = value
        else:
            raw_hostname = raw_ip.compressed
        scheme = "https"
        hostname, is_ip = _normalize_hostname(raw_hostname)
        port = 443
        explicit_port = False

    if not 1 <= port <= 65535:
        raise ScanSafetyError("The port must be between 1 and 65535.")

    rendered_host = f"[{hostname}]" if ":" in hostname else hostname
    include_port = explicit_port or port != (443 if scheme == "https" else 80)
    authority = f"{rendered_host}:{port}" if include_port else rendered_host
    normalized = urlunsplit((scheme, authority, "", "", ""))
    resolved_ips = _resolve_host(hostname, is_ip)
    return ScanTarget(normalized, hostname, scheme, port, resolved_ips, is_ip)


def _tool_path(*names: str) -> str | None:
    for name in names:
        path = shutil.which(name)
        if path:
            return path
    return None


def _tool_ready(path: str, version_args: tuple[str, ...]) -> bool:
    try:
        result = subprocess.run(
            (path, *version_args),
            shell=False,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0


def _render_ip(address: str) -> str:
    return f"[{address}]" if ":" in address else address


def _target_uri(target: ScanTarget, address: str) -> str:
    rendered = _render_ip(address)
    default_port = 443 if target.scheme == "https" else 80
    authority = f"{rendered}:{target.port}" if target.port != default_port else rendered
    return f"{target.scheme}://{authority}"


def _host_uri(target: ScanTarget) -> str:
    rendered = f"[{target.hostname}]" if ":" in target.hostname else target.hostname
    default_port = 443 if target.scheme == "https" else 80
    return f"{rendered}:{target.port}" if target.port != default_port else rendered


def _nuclei_template_dirs() -> tuple[Path, ...]:
    candidates = []
    configured = os.environ.get("NUCLEI_TEMPLATES_DIR", "").strip()
    if configured:
        candidates.append(Path(configured).expanduser())
    candidates.extend(
        (
            Path.home() / "nuclei-templates",
            Path.home() / ".local" / "nuclei-templates",
            Path.home() / ".config" / "nuclei" / "templates",
            Path("/usr/share/nuclei-templates"),
        )
    )
    for candidate in candidates:
        if not candidate.is_dir():
            continue
        safe_categories = tuple(
            directory.resolve()
            for directory in (
                candidate / "http" / "misconfiguration",
                candidate / "http" / "exposures",
            )
            if directory.is_dir() and any(directory.rglob("*.yaml"))
        )
        if safe_categories:
            return safe_categories
    return ()


def load_target_history(target: str, limit: int = 3, memory_store=None) -> tuple[dict, ...]:
    """Load only compact, exact-target records; raw tool output is never stored."""
    records = []
    try:
        if memory_store is None:
            from src.services.memory import MemoryStore
            memory_store = MemoryStore()

        for record in memory_store.search_pentests(target=target):
            if record.get("legacy"):
                continue
            findings = record.get("findings", [])
            records.append({
                "historical": True,
                "assessment_id": record.get("assessment_id", "unknown"),
                "completed_at": record.get("completed_at", "unknown"),
                "status": record.get("status", "unknown"),
                "summary": "; ".join(str(item) for item in findings[:12]) or "No findings were extracted.",
            })
    except (OSError, ValueError):
        pass
    legacy_path = Path(memory_store.memory_root) / "pentest_scans.jsonl" if memory_store is not None else MEMORY_FILE
    try:
        lines = legacy_path.read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = []

    for line in reversed(lines[-1000:]):
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if record.get("target") == target:
            records.append(
                {
                    "historical": True,
                    "assessment_id": record.get("assessment_id", "legacy"),
                    "completed_at": record.get("completed_at", "unknown"),
                    "status": record.get("status", "unknown"),
                    "summary": record.get("summary", ""),
                }
            )
    records.sort(key=lambda item: str(item.get("completed_at", "")), reverse=True)
    return tuple(records[:limit])


def build_scan_plan(value: str, memory_store=None) -> ScanPlan:
    target = validate_target(value)
    steps = []
    missing = []

    nmap = _tool_path("nmap")
    if nmap and _tool_ready(nmap, ("-V",)):
        by_family = {
            version: tuple(address for address in target.resolved_ips if ipaddress.ip_address(address).version == version)
            for version in (4, 6)
        }
        for version, addresses in by_family.items():
            if not addresses:
                continue
            argv = [nmap, "-n", "-sT", "-sV", "--version-light", "--top-ports", "100", "--max-rate", str(MAX_REQUESTS_PER_SECOND), "-T2", "--host-timeout", "90s", "-oX", "-"]
            if version == 6:
                argv.append("-6")
            argv.extend(addresses)
            label = "Nmap IPv6" if version == 6 else "Nmap"
            steps.append(ScanStep(label, tuple(argv)))
    else:
        missing.append("nmap")

    if target.scheme == "https":
        testssl = _tool_path("testssl.sh", "testssl")
        if testssl and _tool_ready(testssl, ("--version",)):
            for address in target.resolved_ips:
                argv = [
                    testssl, "--quiet", "--warnings", "batch",
                    "--socket-timeout", "10", "--openssl-timeout", "10",
                    "--ip", _render_ip(address), "--nodns", "none", _host_uri(target),
                ]
                steps.append(ScanStep("TLS inspection", tuple(argv)))
        else:
            missing.append("testssl.sh (not installed or failed local preflight)")
    else:
        missing.append("testssl.sh (HTTPS target required)")

    nikto = _tool_path("nikto")
    if nikto and _tool_ready(nikto, ("-nocheck", "-Version")):
        for address in target.resolved_ips:
            argv = [
                nikto, "-host", _target_uri(target, address),
                "-vhost", _render_ip(target.hostname), "-nolookup", "-nocookies", "-timeout", "5",
                "-Pause", "0.2", "-maxtime", "120s", "-nointeractive",
                "-Tuning", "123b",
            ]
            steps.append(ScanStep("Nikto", tuple(argv)))
    else:
        missing.append("nikto (not installed or failed local preflight)")

    nuclei = _tool_path("nuclei")
    templates_dirs = _nuclei_template_dirs()
    if nuclei and templates_dirs and _tool_ready(nuclei, ("-version", "-disable-update-check")):
        for address in target.resolved_ips:
            argv = [
                nuclei, "-target", _target_uri(target, address),
            ]
            for templates_dir in templates_dirs:
                argv.extend(("-templates", str(templates_dir)))
            argv.extend([
                "-header", f"Host: {_render_ip(target.hostname)}",
                "-tags", "misconfig,exposure",
                "-exclude-tags", "intrusive,dos,bruteforce,fuzz",
                "-severity", "info,low,medium",
                "-type", "http,ssl",
                "-rate-limit", str(MAX_REQUESTS_PER_SECOND),
                "-concurrency", "1",
                "-timeout", "5",
                "-retries", "0",
                "-disable-redirects",
                "-no-interactsh",
                "-disable-update-check",
                "-omit-raw",
                "-jsonl",
                "-silent",
            ])
            if target.scheme == "https" and not target.is_ip:
                argv.extend(("-sni", target.hostname))
            steps.append(ScanStep("Nuclei", tuple(argv)))
    else:
        missing.append("nuclei/templates (not installed, templates unavailable locally, or failed local preflight)")

    history = load_target_history(target.normalized, memory_store=memory_store)
    return ScanPlan(target, tuple(steps), tuple(missing), history, time.monotonic())


def format_command(step: ScanStep) -> str:
    """Render the exact argv safely for the user's confirmation screen."""
    return shlex.join(step.argv)


def _redact(value: str) -> str:
    value = _ANSI_RE.sub("", value)
    value = _SECRET_RE.sub(r"\1=[REDACTED]", value)
    value = re.sub(r"(?i)(https?://[^\s?]+)\?[^\s]+", r"\1?[REDACTED]", value)
    return "".join(character for character in value if character in "\n\t" or ord(character) >= 32).strip()


def _parse_nmap(stdout: str) -> list[str]:
    findings = []
    try:
        root = ET.fromstring(stdout)
    except ET.ParseError:
        return findings
    for port in root.findall(".//port"):
        state = port.find("state")
        if state is None or state.get("state") != "open":
            continue
        service = port.find("service")
        service_name = service.get("name", "unknown") if service is not None else "unknown"
        service_name = re.sub(r"[^a-zA-Z0-9_.+-]", "", service_name)[:40] or "unknown"
        findings.append(f"Open TCP port {port.get('portid')}/{service_name}")
    return findings


def _parse_nuclei(stdout: str) -> list[str]:
    findings = []
    for line in stdout.splitlines():
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(item, dict):
            continue
        info = item.get("info") or {}
        if not isinstance(info, dict):
            info = {}
        template_id = re.sub(r"[^a-zA-Z0-9_./-]", "", str(item.get("template-id") or "template"))[:120]
        severity = str(info.get("severity") or "unknown").lower()
        if severity not in {"info", "low", "medium", "high", "critical", "unknown"}:
            severity = "unknown"
        findings.append(f"Nuclei {severity} match: {template_id}")
    return findings


def _parse_text_tool(name: str, stdout: str) -> list[str]:
    findings = []
    for line in stdout.splitlines():
        clean = _redact(line)
        lowered = clean.lower()
        if name == "Nikto":
            if clean.startswith("+"):
                if "osvdb" in lowered or "vulnerab" in lowered:
                    findings.append("Nikto reported a known-issue or vulnerability check.")
                elif "header" in lowered:
                    findings.append("Nikto reported an HTTP header configuration check.")
                elif "server" in lowered:
                    findings.append("Nikto reported server configuration information.")
                elif re.search(r"\+\s+/[^\s]*", clean):
                    findings.append("Nikto reported a web path or file check.")
        elif name == "TLS inspection":
            if "expired" in lowered:
                findings.append("TLS inspection reported a certificate expiry warning.")
            elif "vulnerable" in lowered:
                findings.append("TLS inspection reported a vulnerability check requiring review.")
            elif "weak" in lowered:
                findings.append("TLS inspection reported a weak protocol or cipher configuration.")
            elif "warning" in lowered or "warn" in lowered:
                findings.append("TLS inspection reported a configuration warning.")
    return findings


def _summarize_tool(step: ScanStep, stdout: str) -> tuple[str, ...]:
    if step.name.startswith("Nmap"):
        findings = _parse_nmap(stdout)
    elif step.name == "Nuclei":
        findings = _parse_nuclei(stdout)
    else:
        findings = _parse_text_tool(step.name, stdout)
    return tuple(dict.fromkeys(findings))[:30]


def _current_addresses(target: ScanTarget) -> tuple[str, ...]:
    return _resolve_host(target.hostname, target.is_ip)


def run_scan(plan: ScanPlan, progress_callback=None, cancel_event: threading.Event | None = None) -> ScanReport:
    """Run only the approved plan, serially, with a ten-minute total limit."""
    deadline = time.monotonic() + MAX_SCAN_SECONDS
    results = []
    all_findings = []
    cancelled = False

    def emit(event: dict) -> None:
        if progress_callback is not None:
            try:
                progress_callback(event)
            except Exception:
                # UI progress must never interfere with the approved scan.
                pass
    proxy_names = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy")
    env = os.environ.copy()
    for name in proxy_names:
        env.pop(name, None)

    for index, step in enumerate(plan.steps):
        if cancel_event is not None and cancel_event.is_set():
            cancelled = True
            results.extend(
                ToolResult(later.name, later.argv, "not-run", None, (), "Scan cancelled by user.")
                for later in plan.steps[index:]
            )
            break
        if time.monotonic() >= deadline:
            results.append(ToolResult(step.name, step.argv, "not-run", None, (), "Ten-minute scan limit reached."))
            continue
        try:
            if _current_addresses(plan.target) != plan.target.resolved_ips:
                raise ScanSafetyError("DNS results changed after confirmation; remaining checks were stopped.")
        except ScanSafetyError as error:
            results.append(ToolResult(step.name, step.argv, "stopped", None, (), str(error)))
            break

        remaining = max(1, int(deadline - time.monotonic()))
        timeout = min(180, remaining)
        emit({"type": "tool_started", "name": step.name, "index": index + 1, "total": len(plan.steps)})
        process = None
        try:
            process = subprocess.Popen(
                step.argv,
                shell=False,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                errors="replace",
                env=env,
            )
            started_at = time.monotonic()
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    process.terminate()
                    try:
                        stdout, _ = process.communicate(timeout=3)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        stdout, _ = process.communicate()
                    findings = _summarize_tool(step, stdout or "")
                    all_findings.extend(findings)
                    results.append(ToolResult(step.name, step.argv, "cancelled", process.returncode, tuple(findings), "Stopped by user."))
                    results.extend(
                        ToolResult(later.name, later.argv, "not-run", None, (), "Scan cancelled by user.")
                        for later in plan.steps[index + 1:]
                    )
                    cancelled = True
                    break
                elapsed = time.monotonic() - started_at
                if elapsed >= timeout:
                    process.kill()
                    stdout, _ = process.communicate()
                    findings = _summarize_tool(step, stdout or "")
                    all_findings.extend(findings)
                    results.append(ToolResult(step.name, step.argv, "timeout", None, tuple(findings), f"Stopped after {timeout} seconds."))
                    break
                try:
                    stdout, _ = process.communicate(timeout=min(0.2, max(0.05, timeout - elapsed)))
                    break
                except subprocess.TimeoutExpired:
                    continue
            if cancelled or (results and results[-1].name == step.name and results[-1].status in {"cancelled", "timeout"}):
                if results and results[-1].name == step.name:
                    emit({"type": "tool_finished", "name": step.name, "status": results[-1].status, "findings": len(results[-1].findings), "completed": index + 1, "total": len(plan.steps)})
                if cancelled:
                    break
                continue
            findings = _summarize_tool(step, stdout or "")
            all_findings.extend(findings)
            if process.returncode == 0:
                result = ToolResult(step.name, step.argv, "completed", 0, tuple(findings))
            else:
                note = f"Scanner exited with code {process.returncode}."
                result = ToolResult(step.name, step.argv, "partial", process.returncode, tuple(findings), note)
            results.append(result)
            emit({"type": "tool_finished", "name": step.name, "status": result.status, "findings": len(findings), "completed": index + 1, "total": len(plan.steps)})
        except OSError as error:
            result = ToolResult(step.name, step.argv, "failed", None, (), "Could not start the scanner process.")
            results.append(result)
            emit({"type": "tool_finished", "name": step.name, "status": result.status, "findings": 0, "completed": index + 1, "total": len(plan.steps)})
        try:
            if _current_addresses(plan.target) != plan.target.resolved_ips:
                results.append(ToolResult("Remaining checks", (), "stopped", None, (), "DNS results changed during the scan."))
                break
        except ScanSafetyError as error:
            results.append(ToolResult("Remaining checks", (), "stopped", None, (), str(error)))
            break

    completed_at = datetime.now(timezone.utc).isoformat()
    findings = tuple(dict.fromkeys(all_findings))[:100]
    lines = [f"Target: {plan.target.normalized}", "Tool results:"]
    if plan.missing_tools:
        lines.append("Skipped checks: " + ", ".join(plan.missing_tools))
    for result in results:
        line = f"- {result.name}: {result.status}"
        if result.note:
            line += f" ({_redact(result.note)})"
        lines.append(line)
    if findings:
        lines.append("Filtered findings:")
        lines.extend(f"- {_redact(finding)}" for finding in findings)
    else:
        lines.append("No findings were extracted from the selected checks. This does not establish that the target is secure.")
    if cancelled:
        lines.append("Scan cancelled by user; remaining checks were not run.")
    summary = _redact("\n".join(lines))[:8000]
    return ScanReport(plan.target.normalized, completed_at, tuple(results), findings, summary, cancelled)


def save_scan_summary(plan: ScanPlan, report: ScanReport, authorization_confirmed: bool) -> None:
    """Append a private compact record; never store captured raw tool output."""
    MEMORY_FILE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name == "posix":
        if not stat.S_ISDIR(MEMORY_FILE.parent.lstat().st_mode):
            raise OSError("Scan memory path is not a regular directory.")
        os.chmod(MEMORY_FILE.parent, 0o700)

    record = {
        "target": report.target,
        "completed_at": report.completed_at,
        "authorization_confirmed": bool(authorization_confirmed),
        "resolved_ips": list(plan.target.resolved_ips),
        "status": "cancelled" if report.cancelled else ("partial" if plan.missing_tools or any(result.status != "completed" for result in report.results) else "completed"),
        "tools": [
            {
                "name": result.name,
                "arguments": list(result.argv),
                "status": result.status,
                "return_code": result.return_code,
                "note": _redact(result.note)[:300],
            }
            for result in report.results
        ],
        "summary": _redact(report.summary)[:8000],
    }
    flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0)
    file_descriptor = os.open(MEMORY_FILE, flags, 0o600)
    try:
        if os.name == "posix":
            if not stat.S_ISREG(os.fstat(file_descriptor).st_mode):
                raise OSError("Scan memory file is not a regular file.")
            os.fchmod(file_descriptor, 0o600)
        with os.fdopen(file_descriptor, "a", encoding="utf-8") as memory_file:
            memory_file.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception:
        try:
            os.close(file_descriptor)
        except OSError:
            pass
        raise
