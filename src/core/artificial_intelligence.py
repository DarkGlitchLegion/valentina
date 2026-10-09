import os
import subprocess
import json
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
        self.tools = [
            {
                "type": "function",
                "function": {
                    "name": "execute_command",
                    "description": "Executes a shell command on the local system and returns the output.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "command": {
                                "type": "string",
                                "description": "The shell command to run.",
                            }
                        },
                        "required": ["command"],
                    },
                },
            }
        ]

    async def chat(self, prompt: str, system_prompt: str | None, history=None) -> AIResponse:
        if history is None:
            history = [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": prompt}
            ]
        else:
            # If history is provided, the prompt is already included in the messages
            history = history

        try:
            response = self.client.chat.completions.create(
                model=self.settings.model,
                messages=history,
                tools=self.tools,
                tool_choice="auto"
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

    def execute_tool(self, tool_call: ToolCall) -> str:
        if tool_call.name == "execute_command":
            try:
                args = json.loads(tool_call.arguments)
                command = args.get("command", "")

                # Using subprocess directly but with a slightly more robust approach
                # similar to AIExecutor in console.py
                result = subprocess.run(
                    command,
                    shell=True,
                    capture_output=True,
                    text=True,
                    timeout=30
                )

                stdout = result.stdout.strip() if result.stdout else ""
                stderr = result.stderr.strip() if result.stderr else ""

                if stdout:
                    return f"STDOUT: {stdout}"
                if stderr:
                    return f"STDERR: {stderr}"
                return "Command executed successfully with no output."

            except subprocess.TimeoutExpired:
                return "Error: Command timed out after 30 seconds."
            except Exception as e:
                return f"Error executing command: {str(e)}"
        return "Unknown tool"

    async def chat_with_tools(self, prompt: str, system_prompt: str | None, on_tool_call=None) -> AIResponse:
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": prompt}
        ]

        max_iterations = 5
        for i in range(max_iterations):
            response = await self.chat("", None, history=messages)

            # Update history with AI's response (including tool calls)
            ai_message = {
                "role": "assistant",
                "content": response.content,
            }
            if response.tool_calls:
                ai_message["tool_calls"] = [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {"name": tc.name, "arguments": json.dumps(json.loads(tc.arguments)) if isinstance(tc.arguments, str) else json.dumps(tc.arguments)}
                    } for tc in response.tool_calls
                ]
            messages.append(ai_message)

            if not response.tool_calls:
                return response

            # Execute tools
            for tc in response.tool_calls:
                if on_tool_call:
                    on_tool_call(tc)

                result = self.execute_tool(tc)
                messages.append({
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "name": tc.name,
                    "content": result
                })

        return AIResponse(
            content="Max tool iterations reached without final answer.",
            model=self.settings.model,
            usage=Usage()
        )
