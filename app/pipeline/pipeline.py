from __future__ import annotations
from app.pipeline.context import PipelineContext
from app.pipeline.router import Router
from app.pipeline.executor import Executor
from app.config.prompt import PromptLoader
from app.tool.registry import ToolRegistry


class Pipeline:

    def __init__(self, context: PipelineContext, registry: ToolRegistry | None = None):
        self.context = context
        self.router = Router()
        self.executor = Executor(registry=registry)

    def run(self, prompt: str):

        route = self.router.route(prompt)

        # Dynamically load the prompts template based on the user's intent
        system_prompt = PromptLoader.load(route.prompts)

        return self.executor.execute(
            task=route.task,
            prompt=prompt,
            prompts=route.prompts,
            context=self.context,
            system_prompt=system_prompt,
        )
