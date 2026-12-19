"""组件类型标准化工具。

Neo-MoFox 当前组件类型名与早期版本存在差异：
- ``plus_command`` 已统一为 ``command``
- ``event`` 统一为 ``event_handler``
- ``collection`` 已从框架移除

这里集中维护别名、规范类型和默认目录映射，避免各命令/校验器各自维护一份。
"""

from __future__ import annotations

# 旧类型名/命令行别名 -> Neo-MoFox 规范组件类型名
COMPONENT_TYPE_ALIASES: dict[str, str] = {
    "plus_command": "command",
    "plus-command": "command",
    "event": "event_handler",
    "event-handler": "event_handler",
}

# 规范组件类型 -> components/ 下的默认目录名
COMPONENT_DIR_MAP: dict[str, str] = {
    "action": "actions",
    "tool": "tools",
    "command": "commands",
    "event_handler": "events",
    "adapter": "adapters",
    "chatter": "chatters",
    "router": "routers",
    "service": "services",
    "config": "configs",
    "agent": "agents",
}

KNOWN_COMPONENT_TYPES = frozenset(COMPONENT_DIR_MAP)

# 需要向用户提示迁移的旧类型名
LEGACY_COMPONENT_TYPE_HINTS: dict[str, str] = {
    "plus_command": "command",
    "event": "event_handler",
}


def normalize_component_type(component_type: str) -> str:
    """将组件类型别名规范化为 Neo-MoFox 当前类型名。"""
    raw = str(component_type or "").strip().lower()
    if raw in COMPONENT_TYPE_ALIASES:
        return COMPONENT_TYPE_ALIASES[raw]
    normalized = raw.replace("-", "_")
    return COMPONENT_TYPE_ALIASES.get(normalized, normalized)


def normalize_template_type(template: str) -> str:
    """规范化 init 模板类型名，保留历史模板别名兼容。"""
    value = str(template or "basic").strip().lower()
    if value in ("plus_command", "plus-command", "command"):
        return "command"
    return value
