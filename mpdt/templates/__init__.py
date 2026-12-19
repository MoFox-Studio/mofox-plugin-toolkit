"""
组件模板索引

此模块导出所有组件模板的获取函数。
"""

from datetime import datetime

from mpdt.templates.action_template import get_action_template
from mpdt.templates.adapter_template import get_adapter_template
from mpdt.templates.chatter_template import get_chatter_template
from mpdt.templates.config_template import get_config_template
from mpdt.templates.event_template import get_event_handler_template
from mpdt.templates.plus_command_template import get_plus_command_template
from mpdt.templates.router_template import get_router_template
from mpdt.templates.service_template import get_service_template
from mpdt.templates.tool_template import get_tool_template
from mpdt.utils.component_types import COMPONENT_DIR_MAP, normalize_component_type

# 导出所有模板获取函数
__all__ = [
    "get_action_template",
    "get_tool_template",
    "get_event_handler_template",
    "get_adapter_template",
    "get_plus_command_template",
    "get_chatter_template",
    "get_router_template",
    "get_service_template",
    "get_config_template",
    "get_component_template",
    "prepare_component_context",
]


def get_component_template(component_type: str) -> str:
    """
    根据组件类型获取对应的模板

    Args:
        component_type: 组件类型 (action, tool, command, event_handler, adapter,
            chatter, router, config, service)；兼容旧别名 plus_command / event

    Returns:
        模板字符串

    Raises:
        ValueError: 不支持的组件类型
    """
    template_map = {
        "action": get_action_template,
        "tool": get_tool_template,
        "command": get_plus_command_template,
        "plus_command": get_plus_command_template,
        "event_handler": get_event_handler_template,
        "event": get_event_handler_template,
        "adapter": get_adapter_template,
        "chatter": get_chatter_template,
        "router": get_router_template,
        "config": get_config_template,
        "service": get_service_template,
    }

    normalized = normalize_component_type(component_type)
    template_key = normalized if normalized in template_map else component_type
    if template_key not in template_map:
        raise ValueError(
            f"不支持的组件类型: {component_type}. "
            f"支持的类型: action, tool, command, event_handler, adapter, "
            f"chatter, router, config, service"
        )

    return template_map[template_key]()


def prepare_component_context(
    component_type: str,
    component_name: str,
    plugin_name: str,
    author: str = "",
    description: str = "",
) -> dict[str, str]:
    """
    准备组件模板上下文

    Args:
        component_type: 组件类型 (action, tool, command, event_handler, adapter,
            chatter, router, service, config)；兼容旧别名
        component_name: 组件名称 (snake_case)
        plugin_name: 插件名称
        author: 作者
        description: 描述

    Returns:
        模板上下文字典
    """
    from mpdt.utils.file_ops import to_pascal_case

    canonical_type = normalize_component_type(component_type)

    # 转换为 PascalCase 并添加类型后缀
    class_name = to_pascal_case(component_name)

    date = datetime.now().strftime("%Y-%m-%d")

    # 基础上下文
    context = {
        "component_name": component_name,
        "class_name": class_name,
        "plugin_name": plugin_name,
        "author": author,
        "description": description or f"{class_name} 组件",
        "date": date,
        "async_keyword": "async ",
        "await_keyword": "await ",
        "component_type": COMPONENT_DIR_MAP.get(canonical_type, f"{canonical_type}s"),
        "module_name": component_name,
        "method_name": _get_method_name(canonical_type),
    }

    # 特定组件类型的额外字段
    if canonical_type == "command":
        context["command_name"] = component_name
    elif canonical_type == "tool":
        context["tool_name"] = component_name
    elif canonical_type == "event_handler":
        context["event_type"] = component_name.replace("_handler", "").replace("_event", "")
    elif canonical_type == "adapter":
        context["adapter_name"] = component_name
    elif canonical_type == "chatter":
        context["chatter_name"] = component_name
    elif canonical_type == "router":
        context["router_name"] = component_name
    elif canonical_type == "service":
        context["service_name"] = component_name
    elif canonical_type == "config":
        context["config_name"] = component_name

    return context


def _get_method_name(component_type: str) -> str:
    """
    根据组件类型获取主要方法名

    Args:
        component_type: 规范化后的组件类型

    Returns:
        方法名
    """
    method_map = {
        "action": "execute",
        "command": "execute",
        "tool": "execute",
        "event_handler": "execute",
        "adapter": "from_platform_message",
        "chatter": "execute",
        "router": "register_endpoints",
    }
    return method_map.get(component_type, "execute")
