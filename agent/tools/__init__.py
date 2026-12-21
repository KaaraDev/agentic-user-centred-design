"""The model's tools, by role. An organiser's run gets the planning tools, a helper's run only the tools
about their own tasks and profile. No tool changes anything for good: see agent/actions.py."""
from .base import Tool, ToolContext, ToolRegistry, ToolResult, to_json, truncated
from .helper import helper_tools
from .planning import organizer_tools


def build_registry(ctx: ToolContext) -> ToolRegistry:
    if getattr(ctx.user, 'role', None) == 'organisator':
        return ToolRegistry(organizer_tools(ctx))
    return ToolRegistry(helper_tools(ctx))


__all__ = ['Tool', 'ToolContext', 'ToolRegistry', 'ToolResult', 'build_registry', 'to_json', 'truncated']
