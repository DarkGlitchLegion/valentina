from dataclasses import dataclass, field
import os
import subprocess
from typing import Optional
from src.core.settings import Settings

@dataclass
class AICommand:
    prompt: str
    os_type: str = field(default_factory="Mac/Linux")
    raw_command: Optional[str] = None
    output: Optional[str] = None
    error: Optional[str] = None

class AIExecutor:
    @staticmethod
    def execute(cmj_obj: AICommand) -> AICommand:
        if not cmj_obj.raw_command:
            cmj_obj.error = "No command text found to execute"
            return cmj_obj

        try:
            result = subprocess.run(
                cmj_obj.raw_command, shell=True, capture_output=True, text=True, check=True
            )
            cmj_obj.output = result.stdout.strip()
        except subprocess.CalledProcessError as e:
            cmj_obj.error = e.stderr.strip() if e.stderr else "Command failed"

        return cmj_obj

class TerminalAgent:
    def __init__(self, ai_client):
        self.client = ai_client

    def plan_and_run(self, prompt: str) -> AICommand:
        from src.core.settings import get_settings
        settings = get_settings()

        cmd = AICommand(prompt=prompt)

        system_instruction = (
            f"You are a console automation tool running on {cmd.os_type}."
            "Convert the user's natural language request into a single terminal command."
            "Return only the plain text command string. No markdown block formatting."
        )

        response = self.client.chat(
            prompt=cmd.prompt,
            system_prompt=system_instruction
        )

        cmd.raw_command = response.content.strip() if response.content else ""

        return AIExecutor.execute(cmd)




