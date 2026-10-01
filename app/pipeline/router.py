from __future__ import annotations
from dataclasses import dataclass

@dataclass(slots=True)
class Route:
    task: str
    prompts: str

class Router:

    def route(self, user_input: str) -> Route:

        text = user_input.lower()

        if "security" in text:
            return Route(
                task="security",
                prompts="security",
            )

        return Route(
            task="chat",
            prompts="chat",
        )