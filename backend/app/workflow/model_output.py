from typing import Any


def unwrap_json_fence(content: str) -> str:
    stripped = content.strip()
    lines = stripped.splitlines()
    if (
        len(lines) >= 3
        and lines[0].strip().lower() in {"```", "```json"}
        and lines[-1].strip() == "```"
    ):
        return "\n".join(lines[1:-1]).strip()
    return stripped


def serialize_assistant_tool_message(
    message: Any,
    tool_calls: list[Any],
) -> dict[str, Any]:
    """Preserve provider metadata (e.g. Gemini thought_signature) when replaying tool calls."""
    if hasattr(message, "model_dump"):
        dumped = message.model_dump(exclude_none=True)
        if isinstance(dumped, dict) and dumped.get("tool_calls"):
            dumped.setdefault("role", "assistant")
            dumped.setdefault("content", getattr(message, "content", None) or "")
            return dumped

    serialized_calls = []
    for tc in tool_calls:
        entry: dict[str, Any] = {
            "id": tc.id,
            "type": "function",
            "function": {
                "name": tc.function.name,
                "arguments": tc.function.arguments or "{}",
            },
        }
        extra_content = getattr(tc, "extra_content", None)
        if extra_content is not None:
            entry["extra_content"] = extra_content
        serialized_calls.append(entry)

    return {
        "role": "assistant",
        "content": getattr(message, "content", None) or "",
        "tool_calls": serialized_calls,
    }
