from __future__ import annotations
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Callable


@dataclass(slots=True)
class ToolResult:
    success: bool
    content: str = ""
    error: str | None = None
    truncated: bool = False
    original_length: int = 0
    metadata: dict = field(default_factory=dict)

    @property
    def output(self) -> str:
        return self.content

    @output.setter
    def output(self, value: str) -> None:
        self.content = value


@dataclass(slots=True)
class ToolParameter:
    type: str
    description: str = ""
    enum: list[str] | None = None
    default: Any = None


@dataclass(slots=True)
class ToolOperation:
    name: str
    description: str
    parameters: dict
    fn: Callable[..., ToolResult]


class Tool(ABC):
    name: str = ""
    description: str = ""

    @abstractmethod
    def operations(self) -> list[ToolOperation]:
        raise NotImplementedError
