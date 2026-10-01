from __future__ import annotations
from app.models.message import Message
from app.memory.conversation import ConversationMemory

_CHAR_PER_TOKEN = 4

def _estimate_tokens_for_messages(messages: list[Message]) -> int:
    total = 0
    for msg in messages:
        total += len(msg.content) // _CHAR_PER_TOKEN + 1
        total += 4
        if msg.tool_calls:
            for tc in msg.tool_calls:
                total += len(str(tc)) // _CHAR_PER_TOKEN + 1
        if msg.tool_call_id:
            total += len(msg.tool_call_id) // _CHAR_PER_TOKEN + 1
    return total

def build_messages(system_prompt: str | None, conversation: ConversationMemory | None, current_user_message: str, max_content_tokens: int = 60000, reserve_tokens: int = 50000) -> list[dict]:
    messages: list[dict] = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})

    if conversation and len(conversation) > 0:
        system_tokens = _estimate_tokens_for_messages([Message(role="system", content=system_prompt or "", tool_call_id="")])

        available_for_history = max_content_tokens - reserve_tokens - system_tokens

        trimmed = conversation.trim_to_fit(max_tokens=available_for_history, reserve_tokens=0)

        for msg in trimmed:
            if msg.role == "system":
                continue
            messages.append(msg.to_dict())

    messages.append({
        "role": "user",
        "content": current_user_message,
    })

    return messages


