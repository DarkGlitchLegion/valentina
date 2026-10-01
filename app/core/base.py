from abc import ABC, abstractmethod
from app.models.response import AIResponse


class LLMProvider(ABC):
    @abstractmethod
    def generate(self, prompt: str, histoy=None, tool_result=None, system_prompt=None, tools=None) -> AIResponse:
        raise NotImplementedError()
