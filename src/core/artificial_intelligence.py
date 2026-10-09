import os
from openai import OpenAI
from src.core.settings import get_settings
from src.model.response import AIResponse
from src.model.tool_call import ToolCall
from src.model.usage import Usage

class ArtificialIntelligence:
    def __init__(self):
        self.settings = get_settings()
        self.client = OpenAI(
            api_key=self.settings.api_key,
            base_url=self.settings.base_url
        )

    async def chat(self, prompt: str, system_prompt: str | None) -> AIResponse:
        try:
            response = self.client.chat.completions.create(
                model=self.settings.model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": prompt}
                ]
            )
            
            usage_data = response.usage
            usage = Usage(
                prompt_tokens=usage_data.prompt_tokens,
                completion_tokens=usage_data.completion_tokens,
                total_tokens=usage_data.total_tokens
            )

            tool_calls = []
            if response.choices[0].message.tool_calls:
                for tc in response.choices[0].message.tool_calls:
                    tool_calls.append(ToolCall(
                        id=tc.id,
                        name=tc.function.name,
                        arguments=tc.function.arguments
                    ))

            text_content = response.choices[0].message.content or ""
            
            return AIResponse(
                content=text_content,
                model=self.settings.model,
                usage=usage,
                finish_reason=response.choices[0].finish_reason,
                tool_calls=tool_calls
            )

        except Exception as e:
            return AIResponse(
                content=f"Cloud AI Error: {str(e)}",
                model=self.settings.model,
                usage=Usage()
            )

