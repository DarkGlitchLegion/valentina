from __future__ import annotations
from app.core.factory import LLMFactory
from app.memory.conversation import ConversationMemory
from app.memory.project import ProjectMemory
from app.pipeline.context import PipelineContext
from app.pipeline.pipeline import Pipeline
from app.tool import registry


def create_pipeline() -> Pipeline:
    memory = ConversationMemory()

    context = PipelineContext(
        llm=LLMFactory.create(),
        conversation=memory,
        project=ProjectMemory(),
    )
    return Pipeline(context, registry=registry)

def main() -> None:
    pipeline = create_pipeline()
    while True:
        print("\n\n")
        ask = input("Ask: ")
        
        if ask == "exit":
            break

        response = pipeline.run(ask)
        print("Answer: ", response.content)

if __name__ == "__main__":
    main()
