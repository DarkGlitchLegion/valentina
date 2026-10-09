from textual.app import App
from textual.widgets import Static, Input
from textual.containers import Horizontal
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

        yield Input(placeholder="Ask Valentina something...")

    async def on_input_submitted(self, event: Input.Submitted):
        user_text = event.value.strip()
        if not user_text:
            return

        input_widget = event.input
        input_widget.value = ""

        # Since we are in a TUI, we use notify() to show progress
        # and a log file for the actual content you want to copy.
        self.notify("Valentina is thinking...", title="AI Status")

        response = await self.ai.chat(
            prompt=user_text,
            system_prompt="You are Valentina, an expert in authorized security testing and ability mimicry."
        )

        # Save the response to a file so you can copy it easily from any editor
        with open("valentina_responses.txt", "a", encoding="utf-8") as f:
            f.write(f"\nUser: {user_text}\n")
            f.write(f"Valentina: {response.content}\n")
            f.write("-" * 40 + "\n")

        self.notify("Response saved to valentina_responses.txt", title="Success")
