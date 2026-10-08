from textual.app import App
from textual.widgets import Static, Input
from textual.containers import Horizontal
from src.view import banner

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

    def compose(self):
        with Horizontal(classes="header-container"):
            yield Static(banner.logo(), classes="logo-widget")
            yield Static("Valentina", classes="title-widget")

        yield Static("Ability Mimicry Framework", classes="description-widget")
        yield Static("Inspired by Valentina & Hermes", classes="description-widget")
        yield Static("Designed for authorized security testing. Capture, analyze, and replicate functionalities", classes="description-widget")

        yield Input(placeholder="Ask")





