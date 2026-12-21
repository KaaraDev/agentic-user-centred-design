"""Tool registry (taken over from the exercise repository): tools describe themselves to the model and
are executed by name. Every problem with a call becomes an error result for the model; the loop never
has to catch a tool exception.
"""
import json
from dataclasses import dataclass, field, replace
from typing import Callable

from ..errors import Refused, ToolError

MAX_RESULT_CHARS = 5000


def to_json(data) -> str:
    """Compact JSON for the model: every character is sent again with each later step."""
    return json.dumps(data, ensure_ascii=False, separators=(',', ':'))


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    parameters: dict
    func: Callable[..., str]

    def schema(self) -> dict:
        return {"type": "function",
                "function": {"name": self.name, "description": self.description, "parameters": self.parameters}}


@dataclass(frozen=True)
class ToolResult:
    tool: str
    args: dict
    content: str
    ok: bool
    acted: bool = False   # the tool created a proposal or changed a draft (shown to the user as a card)


def truncated(result: ToolResult) -> ToolResult:
    if len(result.content) <= MAX_RESULT_CHARS:
        return result
    return replace(result, content=result.content[:MAX_RESULT_CHARS] + '... [gekürzt]')


@dataclass
class ToolContext:
    """What a tool may use: the domain actions, who is asking, and where cards for the user go."""
    acts: object
    user: object
    cards: list = field(default_factory=list)      # chat.Msg objects shown after the answer
    executed: list = field(default_factory=list)   # what took effect directly (autonomy 'direkt')


def obj(properties: dict, required: list[str] | None = None) -> dict:
    return {"type": "object", "properties": properties, "required": required or []}


class ToolRegistry:
    def __init__(self, tools: list[Tool]):
        self._tools = {tool.name: tool for tool in tools}

    def names(self) -> list[str]:
        return list(self._tools)

    def schemas(self) -> list[dict]:
        return [tool.schema() for tool in self._tools.values()]

    def execute(self, name: str, raw_args: str | None) -> ToolResult:
        try:
            args = json.loads(raw_args or '{}')
        except json.JSONDecodeError as e:
            return self._error(name, {}, f"Argumente sind kein gültiges JSON: {e}")
        if not isinstance(args, dict):
            return self._error(name, {}, "Argumente müssen ein JSON-Objekt sein.")
        if name not in self._tools:
            return self._error(name, args, f"Unbekanntes Werkzeug {name}. Verfügbar: {', '.join(self._tools)}")
        args = {k: v for k, v in args.items() if v is not None and k}
        try:
            content = self._tools[name].func(**args)
        except (ToolError, Refused) as e:
            return self._error(name, args, str(e))
        except TypeError as e:
            return self._error(name, args, f"Falsche Argumente für {name}: {e}")
        except Exception as e:  # a bug in a tool must not end the conversation
            return self._error(name, args, f"{type(e).__name__}: {e}")
        acted = isinstance(content, tuple)
        if acted:
            content = content[0]
        return ToolResult(name, args, content, ok=True, acted=acted)

    @staticmethod
    def _error(name: str, args: dict, message: str) -> ToolResult:
        return ToolResult(name, args, to_json({"error": message}), ok=False)
