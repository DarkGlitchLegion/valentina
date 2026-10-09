from dataclasses import dataclass
from src.model.tool_call import TallCall
from src.model.usage import Usage

@dataclass(frozen=True)
class AIResponse:
    content: str | None
    model: str
    usage: Usage
    finish_reason: str | None = None
    tool_calls: list[ToolCall] = field(default_factory=list)

