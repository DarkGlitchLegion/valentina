from dataclasses import dataclass, field
from src.model.tool_call import ToolCall
from src.model.usage import Usage

@dataclass(frozen=True)
class AIResponse:
    content: str | None
    model: str
    usage: Usage
    finish_reason: str | None = None
    tool_calls: list[ToolCall] = field(default_factory=list)

