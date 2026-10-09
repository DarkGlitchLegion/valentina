from textual.app import App
from textual.widgets import Static, Input, RichLog
from textual.containers import Horizontal, VerticalScroll
from src.view import banner
from src.core.artificial_intelligence import ArtificialIntelligence

class Dashboard(App):
    CSS = """
        Screen {
            background: transparent
        }
        Static {
            background: transparent
        }
        .header-container {
            height: auto;
            align: left middle;
        }
        .logo-widget {
            width: auto;
            height: auto;
        }
        .title-widget {
            width: auto;
            height: auto;
            text-style: bold;
            color: $accent;
            margin-left: 2;
            content-align: left middle;
        }
        .description-widget {
            width: auto;
            height: auto;
            color: $text-muted;
            margin-left: 4;
            content-align: left middle;
        }
        #chat-log {
            height: 1fr;
            margin: 1 2;
            border: tall $primary;
        }
        Input {
            dock: bottom;
        }
    """
    def __init__(self):
        super().__init__(ansi_color=True)
        self.ai = ArtificialIntelligence()

    def compose(self):
        with Horizontal(classes="header-container"):
            yield Static(banner.logo(), classes="logo-widget")
            yield Static("Valentina", classes="title-widget")

        yield Static("Ability Mimicry Framework", classes="description-widget")
        yield Static("Inspired by Valentina & Hermes", classes="description-widget")
        yield Static("Designed for authorized security testing. Capture, analyze, and replicate functionalities", classes="description-widget")

        # We keep RichLog for history, but will print the final response to the real terminal stdout
        yield RichLog(id="chat-log", highlight=True, markup=True)
        yield Input(placeholder="Ask Valentina something...")

    async def on_input_submitted(self, event: Input.Submitted):
        user_text = event.value.strip()
        if not user_text:
            return

        log = self.query_one("#chat-log", RichLog)
        input_widget = event.input

        log.write(f"[bold cyan]You:[/bold cyan] {user_text}")
        input_widget.value = ""

        log.write("[bold magenta]Valentina is thinking...[/bold magenta]")

        response = await self.ai.chat(
            prompt=user_text,
            system_prompt="You are Valentina, an expert in authorized security testing and ability mimicry."
        )

        # 1. Log it in the dashboard for history
        log.write(f"[bold magenta]Valentina:[/bold magenta] {response.content}")

        # 2. Print it to the actual terminal stdout so you can copy it easily
        print(f"\n--- Valentina Response ---\n{response.content}\n--------------------------\n")






