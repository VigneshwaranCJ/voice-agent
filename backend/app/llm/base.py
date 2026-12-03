import json
import re
from dataclasses import dataclass, field


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: str  # JSON string


@dataclass
class LLMResponse:
    content: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    # Token counts the provider reported for this request (see normalize_usage), or None if it reported none.
    usage: dict | None = None
    model: str | None = None

    def assistant_message(self) -> dict:
        msg: dict = {"role": "assistant", "content": self.content or ""}
        if self.tool_calls:
            msg["tool_calls"] = [{"id": c.id, "type": "function",
                                  "function": {"name": c.name, "arguments": c.arguments}} for c in self.tool_calls]
        return msg


_THINK = re.compile(r"<think>.*?</think>", re.DOTALL)


def clean_content(text: str | None) -> str:
    return _THINK.sub("", text or "").strip()


def _int(v) -> int | None:
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None


def normalize_usage(raw: object) -> dict | None:
    """OpenAI-style ``usage`` (what Sarvam returns) -> {prompt, completion, total, reasoning, cached} tokens.
    None when the provider sent nothing usable, so missing counts are never shown as zero."""
    if not isinstance(raw, dict):
        return None
    prompt, completion = _int(raw.get("prompt_tokens")), _int(raw.get("completion_tokens"))
    total = _int(raw.get("total_tokens"))
    if total is None and prompt is not None and completion is not None:
        total = prompt + completion
    if prompt is None and completion is None and total is None:
        return None
    details_c = raw.get("completion_tokens_details") if isinstance(raw.get("completion_tokens_details"), dict) else {}
    details_p = raw.get("prompt_tokens_details") if isinstance(raw.get("prompt_tokens_details"), dict) else {}
    return {"prompt_tokens": prompt, "completion_tokens": completion, "total_tokens": total,
            "reasoning_tokens": _int(details_c.get("reasoning_tokens")), "cached_tokens": _int(details_p.get("cached_tokens"))}


def parse_openai_message(msg: dict) -> LLMResponse:
    calls = []
    for c in msg.get("tool_calls") or []:
        fn = c.get("function", {})
        args = fn.get("arguments", "{}")
        if not isinstance(args, str):
            args = json.dumps(args)
        calls.append(ToolCall(id=c.get("id") or fn.get("name", "call"), name=fn.get("name", ""), arguments=args))
    return LLMResponse(content=clean_content(msg.get("content")), tool_calls=calls)
