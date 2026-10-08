from textual.app import App
from textual.widgets import Static, Input


class Dashboard(App):
    CSS = """
        Screen {
            background: transparent
        }
        Static {
            background: transparent
        }
        Input {
            dock: bottom;
        }
    """
    def __init__(self):
        super().__init__(ansi_color=True)
        
    def compose(self):
        yield Static("Dashboard")
    
        yield Input(placeholder="Ask")
