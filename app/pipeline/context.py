from __future__ import annotations
from dataclasses import dataclass, field
from app.core.base import LLMProvider
from app.memory.conversation import ConversationMemory
from app.memory.project import ProjectMemory


@dataclass(slots=True)
class PipelineContext:
    llm: LLMProvider
    conversation: ConversationMemory
    project: ProjectMemory
    metadata: dict = field(default_factory=dict)
