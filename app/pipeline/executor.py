from __future__ import annotations
import json
from app.tool.registry import ToolRegistry
from app.config.settings import get_settings

MAX_TOOL_STEPS = 10

# Task-specific max_tokens for response length optimization.
# Chat needs room for detailed answers; complex tasks get more headroom.
_TASK_MAX_TOKENS = {
    "chat": 2048,
    "security": 4096,
}


class Executor:

    def __init__(self, registry: ToolRegistry | None = None):
        self.registry = registry or ToolRegistry()
        settings = get_settings()
        self.max_tool_output_chars = int(settings.max_tool_output_chars)
        self.max_context_tokens = int(settings.max_context_tokens)
        self.reserve_tokens = settings.reserve_response_tokens
        self._tools_disabled = False  # Cache: set True if model doesn't support tool calling

    def execute(self, task, prompt, context, prompts=None, system_prompt=None):
        return self._execute_tool_loop(
            prompt=prompt,
            context=context,
            system_prompt=system_prompt,
            task=task,
        )

    def _execute_tool_loop(self, prompt, context, system_prompt=None, task="chat"):
        context.conversation.add_user(prompt)

        max_tokens = _TASK_MAX_TOKENS.get(task, 2048)

        step = 0
        tools = None

        while step < MAX_TOOL_STEPS:
            step += 1

            try:
                response = context.llm.generate(
                    prompt=prompt,
                    system_prompt=system_prompt,
                    tools=tools,
                    max_tokens=max_tokens,
                    max_context_tokens=self.max_context_tokens,
                    reserve_tokens=self.reserve_tokens,
                    conversation_memory=context.conversation,
                )
            except Exception as e:
                if e == 400 and "tool calling" in str(e).lower():
                    if not self._tools_disabled:
                        print(f"[Executor] Model doesn't support tool calling, disabling tools. Error: {e}")
                        self._tools_disabled = True
                        tools = None
                        # Retry without tools
                        response = context.llm.generate(
                            prompt=prompt,
                            system_prompt=system_prompt,
                            tools=None,
                            max_tokens=max_tokens,
                            max_context_tokens=self.max_context_tokens,
                            reserve_tokens=self.reserve_tokens,
                            conversation_memory=context.conversation,
                        )
                    else:
                        # Already disabled but still failing — re-raise
                        raise
                else:
                    raise

            context.conversation.add_assistant(
                content=response.content,
                tool_calls=response.tool_calls,
            )

            if not response.tool_calls:
                return response

            if self._tools_disabled:
                print("[Executor] Tools disabled but got tool_calls — treating as text.")
                return response

            for tc in response.tool_calls:
                try:
                    args = tc.arguments if isinstance(tc.arguments, dict) else json.loads(tc.arguments)
                    result = self.registry.execute(tc.name, **args)

                    raw_output = result.content

                    compressed = raw_output
                    safe_output = compressed

                except Exception as e:
                    safe_output = f"Error executing {tc.name}: {e}"

                context.conversation.add_tool(
                    content=str(safe_output),
                    tool_call_id=tc.id,
                )


    @staticmethod
    def _parse_arguments(raw: str | dict) -> dict:
        if isinstance(raw, dict):
            return raw
        try:
            return json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            return {"raw": raw}
