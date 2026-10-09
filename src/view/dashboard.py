from textual.app import App
from textual.widgets import Static, Input, RichLog
from textual.containers import Horizontal
from src.view import banner
from src.core.artificial_intelligence import ArtificialIntelligence
import textwrap

class Dashboard(App):
    CSS = """
        Screen {
            background: transparent
        }
        Static {
            background: transparent
        }
        #chat-log {
            height: 1fr;
            margin: 1 2;
            border: tall $primary;
            overflow-y: scroll;
        }
        Input {
            dock: bottom;
            margin: 1 2;
        }
    """
    def __init__(self):
        super().__init__(ansi_color=True)
        self.ai = ArtificialIntelligence()

    def compose(self):
        # Removed header, logo, and descriptions to maximize space for the chat log
        yield RichLog(id="chat-log", highlight=True, markup=True)
        yield Input(placeholder="Ask Valentina something...")

    async def on_input_submitted(self, event: Input.Submitted):
        user_text = event.value.strip()
        if not user_text:
            return

        log = self.query_one("#chat-log", RichLog)
        input_widget = event.input
        input_widget.value = ""

        # Wrap user text to prevent horizontal scrolling
        wrapped_user_text = textwrap.fill(user_text, width=80)
        log.write(f"[bold cyan]You:[/bold cyan] {wrapped_user_text}")
        log.write("[bold magenta]Valentina is thinking...[/bold magenta]")

        # Define a callback to show the user which command is being run
        def handle_tool_call(tool_call):
            import json
            try:
                args = json.loads(tool_call.arguments)
                cmd = args.get("command", "unknown")
                log.write(f"[bold yellow]Executing command:[/bold yellow] {cmd}")
            except:
                log.write("[bold yellow]Executing a command...[/bold yellow]")

        # Use the new tool-enabled chat method
        response = await self.ai.chat_with_tools(
            prompt=user_text,
            system_prompt="You are Valentina, an expert in authorized security testing and ability mimicry. "
                           "You have direct access to the system console via the 'execute_command' tool. "
                           "When a user asks about system features, files, or hardware, DO NOT give generic advice. "
                           "Instead, use the 'execute_command' tool to run the appropriate shell commands (like lscpu, free -h, uname -a, etc.) "
                           "and report the actual real-time results from the computer.",
            on_tool_call=handle_tool_call
        )

        # Wrap AI response to prevent horizontal scrolling
        wrapped_response = textwrap.fill(response.content, width=80)
        log.write(f"[bold magenta]Valentina:[/bold magenta] {wrapped_response}")
        log.write("-" * 20)
