"""Extract one untrusted candidate from a completed provider response."""
from .core import Rejected, canonical, require


def single(items):
    require(type(items) is list and len(items) == 1, "expected one output")
    return items[0]


def candidate(api, response):
    try:
        if api == "chat":
            choice = single(response["choices"])
            require(choice["finish_reason"] == "stop", "incomplete")
            msg = choice["message"]
            require(not msg.get("tool_calls") and not msg.get("refusal"), "ambiguous")
            raw = msg["content"]
        elif api == "responses":
            require(response["status"] == "completed", "incomplete")
            msg = single([o for o in response["output"] if o["type"] != "reasoning"])
            require(msg["type"] == "message", "expected message")
            part = single(msg["content"])
            require(part["type"] == "output_text", "expected text")
            raw = part["text"]
        elif api == "anthropic":
            require(response["stop_reason"] == "end_turn", "incomplete")
            part = single(response["content"])
            require(part["type"] == "text", "expected text")
            raw = part["text"]
        elif api == "gemini":
            item = single(response["candidates"])
            require(item["finishReason"] == "STOP", "incomplete")
            part = single(item["content"]["parts"])
            require("functionCall" not in part, "ambiguous")
            raw = part["text"]
        elif api == "ollama":
            require(response["done"] is True and response["done_reason"] == "stop"
                    and not response["message"].get("tool_calls"), "incomplete")
            raw = response["message"]["content"]
        else:
            raise Rejected("unknown adapter")
        require(type(raw) is str, "expected text")
        return raw
    except (AttributeError, KeyError, TypeError) as exc:
        raise Rejected("bad response") from exc
