"""
组件验证器模块

该模块提供组件验证功能，用于检查插件组件是否符合 Neo-MoFox 框架规范。
主要验证内容包括：
- 插件类的元数据和必需方法
- 组件类的元数据字段
- 组件类的必需方法及其签名
- 方法的实现完整性
"""

import json
import re
from pathlib import Path

import libcst as cst

from ...utils.code_parser import CodeParser
from ..base import BaseValidator, ValidationResult


class ComponentValidator(BaseValidator):
    """组件验证器类

    该验证器负责检查插件中的各类组件是否符合规范。验证流程如下：
    1. 解析 plugin.py 中的插件主类和 get_components() 方法
    2. 提取所有注册的组件类信息
    3. 对每个组件类进行规范性检查

    验证内容包括：
    - 插件类的基本元数据（plugin_name 等）
    - 插件类的必需方法（get_components）
    - 组件类的统一元数据字段（name, description）
      旧属性名（如 action_name, tool_description）通过 BaseComponent 桥接仍可使用，
      但会触发弃用警告。
    - 组件类的必需方法（如 execute, register_endpoints 等）
    - 方法签名的正确性（参数、返回类型、是否异步）
    - 方法实现的完整性（是否为空实现）
    """

    # ========================================
    # 配置常量：组件类型定义
    # ========================================

    # 不同组件类型的必需元数据字段映射表
    # 注意：根据 Neo-MoFox BaseComponent 统一约定，所有组件使用统一的属性名：
    # - name: 组件名称（统一属性，替代旧的 tool_name/action_name/...）
    # - description: 组件描述（统一属性，替代旧的 tool_description/action_description/...）
    # 旧属性名仍可通过 BaseComponent 的 _legacy_name_attr / _legacy_desc_attr 桥接，
    # 但会发出 DeprecationWarning，因此这里把统一属性作为必需字段，
    # 并通过 LEGACY_FIELD_ALIASES 在缺失时回退检查旧属性名并发出弃用警告。
    COMPONENT_REQUIRED_FIELDS = {
        "Action": ["name", "description"],
        "BaseAction": ["name", "description"],
        "Command": ["name", "description"],
        "BaseCommand": ["name", "description"],
        "Tool": ["name", "description"],
        "BaseTool": ["name", "description"],
        "EventHandler": ["name", "description"],
        "BaseEventHandler": ["name", "description"],
        "Adapter": ["name", "description"],
        "BaseAdapter": ["name", "description"],
        "Chatter": ["name", "description"],
        "BaseChatter": ["name", "description"],
        "Agent": ["name", "description"],
        "BaseAgent": ["name", "description"],
        "Service": ["name", "description"],
        "BaseService": ["name", "description"],
        "Router": ["name", "description"],
        "BaseRouter": ["name", "description"],
        "BaseRouterComponent": ["name", "description"],
    }

    # 旧属性名到统一属性名的映射（用于向后兼容检查）
    # 当统一属性缺失、但旧属性存在时，发出弃用警告而非错误。
    LEGACY_FIELD_ALIASES = {
        "name": [
            "tool_name",
            "action_name",
            "command_name",
            "handler_name",
            "adapter_name",
            "chatter_name",
            "service_name",
            "router_name",
            "config_name",
            "agent_name",
            "prompt_name",
        ],
        "description": [
            "tool_description",
            "action_description",
            "command_description",
            "handler_description",
            "adapter_description",
            "chatter_description",
            "service_description",
            "router_description",
            "config_description",
            "agent_description",
            "prompt_description",
        ],
    }

    # 不同组件类型的必需方法映射表
    # 格式: {基类名: [必需方法名列表]}
    COMPONENT_REQUIRED_METHODS = {
        "BaseAction": ["execute"],
        "BaseTool": ["execute"],
        "BaseEventHandler": ["execute"],
        "BaseAdapter": ["from_platform_message", "get_bot_info"],
        "BaseChatter": ["execute"],
        "BaseAgent": ["execute"],
        "BaseRouter": ["register_endpoints"],
        "BaseRouterComponent": ["register_endpoints"],
    }

    # 方法签名规范定义
    # 格式: {基类名: {方法名: {"params": [...], "return_type": "...", "is_async": bool}}}
    # 注意：对于接受 *args, **kwargs 的方法，params 设为 "variable"
    COMPONENT_METHOD_SIGNATURES = {
        "BaseAction": {
            "execute": {
                "params": "variable",  # async def execute(self, *args, **kwargs)
                "return_type": "tuple[bool, str]",
                "is_async": True,
            },
        },
        "BaseCommand": {
            "execute": {
                "params": [("message_text", "str")],  # async def execute(self, message_text: str)
                "return_type": "tuple[bool, str]",
                "is_async": True,
            },
        },
        "BaseTool": {
            "execute": {
                "params": "variable",  # async def execute(self, *args, **kwargs)
                "return_type": "tuple[bool, str | dict]",
                "is_async": True,
            },
        },
        "BaseEventHandler": {
            "execute": {
                "params": [("event_name", "str"), ("params", "dict[str, Any]")],
                "return_type": "tuple[EventDecision, dict[str, Any]]",
                "is_async": True,
            },
        },
        "BaseAdapter": {
            "from_platform_message": {
                "params": [("raw", "Any")],  # async def from_platform_message(self, raw: Any)
                "return_type": "MessageEnvelope | None",
                "is_async": True,
            },
            "get_bot_info": {
                "params": [],  # async def get_bot_info(self)
                "return_type": "dict[str, Any]",
                "is_async": True,
            },
        },
        "BaseChatter": {
            "execute": {
                "params": [],  # async def execute(self)
                "return_type": "AsyncGenerator",
                "is_async": True,
            },
        },
        "BaseAgent": {
            "execute": {
                "params": "variable",  # async def execute(self, *args, **kwargs)
                "return_type": "tuple[bool, str | dict]",
                "is_async": True,
            },
        },
        "BaseRouter": {
            "register_endpoints": {
                "params": [],  # def register_endpoints(self)
                "return_type": "None",
                "is_async": False,
            },
        },
        "BaseRouterComponent": {
            "register_endpoints": {
                "params": [],  # def register_endpoints(self)
                "return_type": "None",
                "is_async": False,
            },
        },
    }

    # ========================================
    # 主入口方法
    # ========================================

    # ========================================
    # 主入口方法
    # ========================================

    def validate(self) -> ValidationResult:
        """执行组件验证流程

        这是验证器的主入口方法，执行完整的组件验证流程：
        1. 获取插件名称
        2. 检查 plugin.py 文件是否存在
        3. 验证插件类本身的元数据
        4. 从 get_components() 中提取所有组件
        5. 对每个组件进行规范性验证

        Returns:
            ValidationResult: 验证结果对象，包含所有错误、警告和建议
        """
        # 获取插件名称
        plugin_name = self._get_plugin_name()
        if not plugin_name:
            self.result.add_error("无法确定插件名称")
            return self.result

        plugin_dir = self.plugin_path
        plugin_file = plugin_dir / "plugin.py"

        if not plugin_file.exists():
            self.result.add_error("插件文件不存在: plugin.py")
            return self.result

        # 验证插件类本身的元数据
        self._validate_plugin_class(plugin_file, plugin_name)

        # 解析 plugin.py 获取组件信息
        components = self._extract_components_from_plugin(plugin_file, plugin_name)

        if not components:
            # 仅通过 configs 属性声明配置类的插件也属于有效组件注册
            has_configs = False
            try:
                parser = CodeParser.from_file(plugin_file)
                configs_value = parser.find_class_attribute(
                    base_class="BasePlugin",
                    attribute_name="configs",
                )
                has_configs = isinstance(configs_value, list) and len(configs_value) > 0
            except Exception:
                has_configs = False

            if not has_configs:
                self.result.add_warning(
                    "未找到任何组件注册",
                    file_path="plugin.py",
                    suggestion="请在 get_components() 方法中返回组件类列表，例如: return [MyAction, MyTool]",
                )
            return self.result

        # 验证每个组件
        for component_info in components:
            self._validate_component(component_info, plugin_dir, plugin_name)

        return self.result

    # ========================================
    # 插件类验证方法
    # ========================================

    def _validate_plugin_class(self, plugin_file: Path, plugin_name: str) -> None:
        """验证插件类本身的元数据和必需方法

        检查 plugin.py 中继承自 BasePlugin 的插件主类是否符合规范要求：
        - 必须定义 plugin_name 类属性
        - plugin_name 不能为空
        - 必须实现 get_components() 方法
        - get_components() 方法签名应正确
        - 建议添加返回类型注解

        Args:
            plugin_file: plugin.py 文件的路径对象
            plugin_name: 插件名称字符串
        """
        try:
            parser = CodeParser.from_file(plugin_file)
        except Exception as e:
            self.result.add_error(f"解析 plugin.py 失败: {e}")
            return

        # 查找继承自 BasePlugin 的类
        plugin_classes = parser.find_class(base_class="BasePlugin")

        if not plugin_classes:
            self.result.add_warning(
                "未找到继承自 BasePlugin 的插件类",
                file_path="plugin.py",
                suggestion="插件主类应该继承自 BasePlugin",
            )
            return

        plugin_class = plugin_classes[0]
        class_name = plugin_class.name.value

        # 检查 @register_plugin 装饰器（Neo-MoFox 依赖它按 manifest.name 查找插件类）
        has_register_plugin = False
        for decorator in plugin_class.decorators:
            decorator_expr = decorator.decorator
            if isinstance(decorator_expr, cst.Call):
                decorator_expr = decorator_expr.func
            if isinstance(decorator_expr, cst.Name) and decorator_expr.value == "register_plugin":
                has_register_plugin = True
                break
            if (
                isinstance(decorator_expr, cst.Attribute)
                and decorator_expr.attr.value == "register_plugin"
            ):
                has_register_plugin = True
                break

        if not has_register_plugin:
            self.result.add_error(
                f"插件类 {class_name} 缺少 @register_plugin 装饰器",
                file_path="plugin.py",
                suggestion="导入 from src.core.components.loader import register_plugin 并在插件类上添加 @register_plugin",
            )

        # 提取类属性
        class_attributes = parser.find_all_class_attributes(base_class="BasePlugin")

        # 检查必需的类属性
        # plugin_name 是必需的
        if "plugin_name" not in class_attributes:
            self.result.add_error(
                f"插件类 {class_name} 缺少必需的类属性: plugin_name",
                file_path="plugin.py",
                suggestion="在类中添加: plugin_name = '...' | 可运行 'mpdt check --fix' 自动修复",
            )
        elif not class_attributes["plugin_name"]:
            self.result.add_error(
                f"插件类 {class_name} 的 plugin_name 属性为空",
                file_path="plugin.py",
            )
        else:
            # plugin_name 必须与 manifest.json 的 name 一致
            manifest_file = self.plugin_path / "manifest.json"
            if manifest_file.exists():
                try:
                    manifest_data = json.loads(manifest_file.read_text(encoding="utf-8"))
                    manifest_name = manifest_data.get("name")
                    plugin_name_attr = class_attributes["plugin_name"]
                    if manifest_name and str(manifest_name) != str(plugin_name_attr):
                        self.result.add_error(
                            f"插件类 {class_name} 的 plugin_name ('{plugin_name_attr}') "
                            f"与 manifest.json 的 name ('{manifest_name}') 不一致",
                            file_path="plugin.py",
                            suggestion="请确保两者完全一致，否则插件加载时无法找到注册的插件类",
                        )
                except (OSError, ValueError, TypeError):
                    pass

        # 弃用元数据属性检查：版本/描述/作者只应在 manifest.json 中声明
        for deprecated_attr in ("plugin_version", "plugin_description", "plugin_author"):
            if deprecated_attr in class_attributes:
                self.result.add_warning(
                    f"插件类 {class_name} 声明了已弃用的类属性 {deprecated_attr}",
                    file_path="plugin.py",
                    suggestion=(
                        "Neo-MoFox 会从 manifest.json 注入版本/描述元数据；"
                        f"请删除插件类上的 {deprecated_attr} 声明"
                    ),
                )

        # 检查必需的方法：get_components using libcst
        # 检查是否定义了 get_components 方法
        has_get_components = False
        get_components_method = None
        
        for node in plugin_class.body.body:
            if isinstance(node, cst.FunctionDef) and node.name.value == "get_components":
                has_get_components = True
                get_components_method = node
                # 检查方法签名
                if len(node.params.params) != 1:  # 应该只有 self
                    self.result.add_warning(
                        f"插件类 {class_name} 的 get_components 方法签名不正确，应该是: def get_components(self) -> list[type]",
                        file_path="plugin.py",
                    )
                # 检查返回类型注解
                if not node.returns:
                    self.result.add_warning(
                        f"插件类 {class_name} 的 get_components 方法缺少返回类型注解，建议添加: -> list[type]",
                        file_path="plugin.py",
                    )
                break

        if not has_get_components:
            self.result.add_error(
                f"插件类 {class_name} 缺少必需的方法: get_components",
                file_path="plugin.py",
                suggestion="在类中实现方法:\n    def get_components(self) -> list[type]:\n        return [] | 可运行 'mpdt check --fix' 自动修复",
            )

    # ========================================
    # 组件提取方法
    # ========================================

    def _extract_components_from_plugin(self, plugin_file: Path, plugin_name: str) -> list[dict]:
        """从 plugin.py 中提取组件信息

        解析 plugin.py 文件，找到 get_components() 方法并提取其中返回的所有组件类。
        同时收集这些组件类的导入信息，用于后续定位组件源文件。

        处理流程：
        1. 解析 plugin.py 文件为 CST (使用 CodeParser)
        2. 收集文件中的所有导入语句
        3. 查找 get_components() 方法
        4. 分析该方法的返回值，提取组件类列表

        Args:
            plugin_file: plugin.py 文件的路径对象
            plugin_name: 插件名称字符串

        Returns:
            组件信息列表，每个元素为字典，包含:
                - 'class_name': 组件类的类名
                - 'import_from': 导入来源（相对路径，如 '.actions.my_action'）
        """
        try:
            parser = CodeParser.from_file(plugin_file)
        except Exception as e:
            self.result.add_error(f"解析 plugin.py 失败: {e}")
            return []

        components = []

        # 收集所有导入的组件类
        imports = self._collect_imports_from_parser(parser, plugin_name)

        # 查找 get_components 方法
        plugin_classes = parser.find_class(base_class="BasePlugin")
        if plugin_classes:
            plugin_class = plugin_classes[0]
            for node in plugin_class.body.body:
                if isinstance(node, cst.FunctionDef) and node.name.value == "get_components":
                    # 分析函数体，查找返回的组件类列表
                    components.extend(self._extract_components_from_get_components_cst(node, imports))
                    break

        return components

    def _extract_components_from_get_components_cst(
        self, func_node: cst.FunctionDef, imports: dict[str, str]
    ) -> list[dict]:
        """从 get_components 函数节点中提取组件信息 (使用 libcst)

        分析 get_components 方法的实现，支持多种常见的返回模式：
        - 模式1: 直接返回列表 - return [MyAction, MyTool, MyCommand]
        - 模式2: 先赋值再返回 - components = [MyAction, MyTool]; return components
        - 模式3: 动态追加元素 - components = []; components.append(MyAction); return components

        处理步骤：
        1. 遍历函数体，收集所有变量赋值（列表类型）
        2. 收集所有列表的 append 调用
        3. 查找 return 语句
        4. 根据返回值类型（直接列表或变量名）提取组件类名
        5. 结合导入信息，构建完整的组件信息字典

        Args:
            func_node: get_components 函数的 CST 节点
            imports: 导入映射表，格式为 {类名: 导入路径}

        Returns:
            组件信息列表，每个元素包含组件类名和导入来源
        """
        # 收集函数内的所有变量赋值和 append 调用
        local_vars = {}  # 存储列表变量
        local_appends = {}  # 存储 append 调用: {变量名: [追加的元素]}

        for stmt in func_node.body.body:
            # 收集赋值语句: components = [...] 或 components: list[type] = [...]
            if isinstance(stmt, cst.SimpleStatementLine):
                for simple_stmt in stmt.body:
                    if isinstance(simple_stmt, cst.Assign):
                        for target in simple_stmt.targets:
                            if isinstance(target.target, cst.Name) and isinstance(simple_stmt.value, cst.List):
                                var_name = target.target.value
                                local_vars[var_name] = simple_stmt.value
                                if var_name not in local_appends:
                                    local_appends[var_name] = []

                    # 带类型注解的赋值: components: list[type] = [...]
                    elif isinstance(simple_stmt, cst.AnnAssign) and isinstance(simple_stmt.target, cst.Name):
                        if simple_stmt.value is not None and isinstance(simple_stmt.value, cst.List):
                            var_name = simple_stmt.target.value
                            local_vars[var_name] = simple_stmt.value
                            if var_name not in local_appends:
                                local_appends[var_name] = []

                    # 收集 append 调用: components.append(MyAction)
                    elif isinstance(simple_stmt, cst.Expr) and isinstance(simple_stmt.value, cst.Call):
                        call = simple_stmt.value
                        if isinstance(call.func, cst.Attribute) and call.func.attr.value == "append":
                            if isinstance(call.func.value, cst.Name):
                                var_name = call.func.value.value
                                if call.args and isinstance(call.args[0].value, cst.Name):
                                    appended_class = call.args[0].value.value
                                    if var_name not in local_appends:
                                        local_appends[var_name] = []
                                    local_appends[var_name].append(appended_class)

        # 查找 return 语句并提取组件列表
        components = []
        for stmt in func_node.body.body:
            if isinstance(stmt, cst.SimpleStatementLine):
                for simple_stmt in stmt.body:
                    if isinstance(simple_stmt, cst.Return) and simple_stmt.value:
                        component_list = []

                        # 情况1: return [ComponentClass1, ComponentClass2, ...]
                        if isinstance(simple_stmt.value, cst.List):
                            for element in simple_stmt.value.elements:
                                if isinstance(element, cst.Element) and isinstance(element.value, cst.Name):
                                    component_list.append(element.value.value)

                        # 情况2/3: return variable_name
                        elif isinstance(simple_stmt.value, cst.Name):
                            var_name = simple_stmt.value.value

                            # 从初始列表赋值中获取元素
                            if var_name in local_vars:
                                list_node = local_vars[var_name]
                                for element in list_node.elements:
                                    if isinstance(element, cst.Element) and isinstance(element.value, cst.Name):
                                        component_list.append(element.value.value)

                            # 从 append 调用中获取元素
                            if var_name in local_appends:
                                component_list.extend(local_appends[var_name])

                        # 转换为组件信息字典
                        for class_name in component_list:
                            import_from = imports.get(class_name, "")
                            components.append(
                                {
                                    "class_name": class_name,
                                    "import_from": import_from,
                                }
                            )
                        break

        return components

    def _collect_imports_from_parser(self, parser: CodeParser, plugin_name: str) -> dict[str, str]:
        """收集文件中的所有导入语句信息 (使用 CodeParser)

        扫描模块中的所有 ImportFrom 节点，提取导入的类名和路径映射。
        特别处理相对导入和绝对导入两种情况：
        - 相对导入: from .adapter import MyAdapter
        - 绝对导入: from myplugin.adapter import MyAdapter

        只收集本插件内部的导入，外部库的导入会被忽略。

        Args:
            parser: CodeParser 实例
            plugin_name: 插件包名（用于识别绝对导入中的本插件模块）

        Returns:
            导入映射字典，格式为 {类名: 相对导入路径}
            例如: {'MyAction': '.actions.my_action', 'MyTool': '.tools.my_tool'}
        """
        imports = {}

        # 遍历模块中的所有语句
        for stmt in parser.module.body:
            if isinstance(stmt, cst.SimpleStatementLine):
                for simple_stmt in stmt.body:
                    if isinstance(simple_stmt, cst.ImportFrom):
                        # 使用 relative 判断是否是相对导入
                        # relative 是一个 Sequence[Dot] 表示前导点的数量
                        if simple_stmt.relative:
                            # 相对导入: from .adapter import X 或 from ..package.module import X
                            dots = "." * len(simple_stmt.relative)
                            if simple_stmt.module:
                                module_name = CodeParser.get_dotted_name(simple_stmt.module)
                                relative_module = dots + module_name
                            else:
                                relative_module = dots
                            
                            # 收集导入的名称
                            if isinstance(simple_stmt.names, cst.ImportStar):
                                continue  # 跳过 from .module import *
                            else:
                                for name in simple_stmt.names:
                                    if isinstance(name, cst.ImportAlias):
                                        imported_name = name.name.value if isinstance(name.name, cst.Name) else str(name.name)
                                        imports[imported_name] = relative_module
                        elif simple_stmt.module:
                            # 绝对导入，检查是否是本插件的模块
                            module_name = CodeParser.get_dotted_name(simple_stmt.module)
                            if module_name.startswith(plugin_name):
                                # 收集导入的名称
                                if isinstance(simple_stmt.names, cst.ImportStar):
                                    continue  # 跳过 from module import *
                                else:
                                    for name in simple_stmt.names:
                                        if isinstance(name, cst.ImportAlias):
                                            imported_name = name.name.value if isinstance(name.name, cst.Name) else str(name.name)
                                            relative_module = "." + module_name[len(plugin_name):]
                                            imports[imported_name] = relative_module

        return imports

    # ========================================
    # 组件验证方法
    # ========================================

    def _validate_component(self, component_info: dict, plugin_dir: Path, plugin_name: str) -> None:
        """验证单个组件的完整性和规范性

        对指定的组件进行全面验证，包括：
        1. 定位组件源文件
        2. 解析组件类定义
        3. 确定组件的基类类型
        4. 检查必需的统一元数据字段（name, description）
        5. 检查必需的方法（如 execute）
        6. 验证方法签名的正确性

        Args:
            component_info: 组件信息字典，包含 class_name 和 import_from
            plugin_dir: 插件目录路径
            plugin_name: 插件名称，用于错误报告
        """
        class_name = component_info["class_name"]
        import_from = component_info["import_from"]

        # 根据导入路径找到组件文件
        component_file = self._resolve_component_file(import_from, class_name, plugin_dir)

        if not component_file:
            self.result.add_warning(
                f"无法定位组件 {class_name} 的源文件",
                file_path=f"{plugin_name}/plugin.py",
            )
            return

        # 解析组件文件
        try:
            parser = CodeParser.from_file(component_file)
        except Exception as e:
            self.result.add_error(
                f"解析组件文件失败: {component_file.name} - {e}",
                file_path=str(component_file.relative_to(self.plugin_path)),
            )
            return

        # 查找组件类定义
        class_nodes = parser.find_class(class_name=class_name)
        if not class_nodes:
            # 列出文件中所有的类定义，帮助诊断
            all_classes_nodes = parser.find_class()
            all_classes = [node.name.value for node in all_classes_nodes]
            self.result.add_error(
                f"在文件中未找到类定义: {class_name}",
                file_path=str(component_file.relative_to(self.plugin_path)),
                suggestion=f"文件中实际定义的类: {', '.join(all_classes) if all_classes else '(无)'}",
            )
            return

        class_node = class_nodes[0]

        # 确定组件基类
        base_class = parser.get_class_base_name(class_node)

        # 获取该组件类型需要的字段
        required_fields = self.COMPONENT_REQUIRED_FIELDS.get(base_class, [])

        if not required_fields:
            self.result.add_error(
                f"组件 {class_name} 的基类 {base_class} 不在已知类型列表中",
                file_path=str(component_file.relative_to(self.plugin_path)),
            )
            return

        # 检查必需字段
        class_attributes = parser.get_class_attributes(class_node)

        for field in required_fields:
            if field not in class_attributes:
                # 检查是否使用了旧属性名（向后兼容）
                legacy_aliases = self.LEGACY_FIELD_ALIASES.get(field, [])
                legacy_hit = next(
                    (alias for alias in legacy_aliases if alias in class_attributes),
                    None,
                )
                if legacy_hit is not None:
                    # 使用了旧属性名：发出弃用警告而非错误
                    if not class_attributes[legacy_hit]:
                        self.result.add_warning(
                            f"组件 {class_name} 的旧属性 {legacy_hit} 为空（已弃用，请改用 {field}）",
                            file_path=str(component_file.relative_to(self.plugin_path)),
                            suggestion=f"将 {legacy_hit} 重命名为 {field}",
                        )
                    else:
                        self.result.add_warning(
                            f"组件 {class_name} 使用了已弃用的属性 {legacy_hit}，请改用 {field}",
                            file_path=str(component_file.relative_to(self.plugin_path)),
                            suggestion=f"将 {legacy_hit} = ... 重命名为 {field} = ... | 可运行 'mpdt check --fix' 自动修复",
                        )
                else:
                    self.result.add_error(
                        f"组件 {class_name} 缺少必需的类属性: {field}",
                        file_path=str(component_file.relative_to(self.plugin_path)),
                        suggestion=f"在类中添加: {field} = '...' | 可运行 'mpdt check --fix' 自动修复",
                    )
            elif not class_attributes[field]:
                self.result.add_warning(
                    f"组件 {class_name} 的类属性 {field} 为空",
                    file_path=str(component_file.relative_to(self.plugin_path)),
                )

        # Neo-MoFox 在注册 Action / Agent 时会强制校验 associated_types 必须为非空 list[str]
        if base_class in ("BaseAction", "BaseAgent"):
            if "associated_types" not in class_attributes:
                self.result.add_error(
                    f"组件 {class_name} 缺少必需的类属性: associated_types",
                    file_path=str(component_file.relative_to(self.plugin_path)),
                    suggestion='在类中添加: associated_types = ["text"]',
                )
            else:
                associated_types = parser.find_class_attribute(
                    class_name=class_name,
                    attribute_name="associated_types",
                )
                if associated_types is None:
                    self.result.add_warning(
                        f"无法静态确认组件 {class_name} 的 associated_types 值，Neo-MoFox 要求其必须为非空 list[str]",
                        file_path=str(component_file.relative_to(self.plugin_path)),
                        suggestion='请确保 associated_types 最终为非空 list[str]，例如: associated_types = ["text"]',
                    )
                elif (
                    not isinstance(associated_types, list)
                    or not associated_types
                    or any(not isinstance(item, str) or not item.strip() for item in associated_types)
                ):
                    self.result.add_error(
                        f"组件 {class_name} 的 associated_types 必须是非空 list[str]",
                        file_path=str(component_file.relative_to(self.plugin_path)),
                        suggestion='例如: associated_types = ["text"]',
                    )

        # 检查必需方法
        required_methods = self.COMPONENT_REQUIRED_METHODS.get(base_class, [])
        if required_methods:
            self._validate_required_methods(class_node, class_name, required_methods, component_file)

    # ========================================
    # 文件和类解析方法
    # ========================================

    def _resolve_component_file(self, import_from: str, class_name: str, plugin_dir: Path) -> Path | None:
        """解析组件类的源文件路径

        根据导入路径和类名定位组件的实际文件位置。支持多种情况：
        1. 无导入路径：组件在 plugin.py 中定义
        2. 相对导入：根据路径转换为文件路径
        3. 包导入：查找 __init__.py 文件
           - 若类直接定义在该 __init__.py 中，返回该文件
           - 若类通过 __init__.py 重新导出，则跟随导入语句定位真实源文件
        4. 搜索备选：遍历插件目录找到类定义

        例如：
        - ".actions.my_action" -> "plugin_dir/actions/my_action.py"
        - ".adapter" -> "plugin_dir/adapter.py"
        - ".components.router.config" (类由 __init__.py 重新导出)
          -> "plugin_dir/components/router/config/main_config_router.py"

        Args:
            import_from: 导入路径字符串（如 ".actions.my_action"）
            class_name: 组件类名
            plugin_dir: 插件根目录路径

        Returns:
            组件文件的完整路径，如果找不到返回 None
        """
        # 如果没有导入路径，说明组件类在 plugin.py 中定义
        if not import_from:
            plugin_file = plugin_dir / "plugin.py"
            if plugin_file.exists():
                return plugin_file
            return None

        # 转换相对导入路径为文件路径
        # ".actions.my_action" -> "actions/my_action.py"
        # ".adapter" -> "adapter.py"
        module_path = import_from.lstrip(".").replace(".", "/")
        component_file = plugin_dir / f"{module_path}.py"

        if component_file.exists():
            return component_file

        # 尝试查找 __init__.py 中的定义
        init_file = plugin_dir / module_path / "__init__.py"
        if init_file.exists():
            # 情况 A: 类直接定义在该 __init__.py 中
            try:
                init_content = init_file.read_text(encoding="utf-8")
                if re.search(rf"class\s+{re.escape(class_name)}\s*\(", init_content):
                    return init_file
            except Exception:
                pass

            # 情况 B: 类由 __init__.py 重新导出，跟随导入定位真实源文件
            real_file = self._resolve_reexported_class(init_file, class_name)
            if real_file is not None:
                return real_file
            # 找不到时继续向下进入全目录搜索兜底

        # 搜索整个插件目录
        for py_file in plugin_dir.rglob("*.py"):
            if py_file.name == "__init__.py":
                continue
            try:
                with open(py_file, encoding="utf-8") as f:
                    content = f.read()
                    if re.search(rf"class\s+{re.escape(class_name)}\s*\(", content):
                        return py_file
            except Exception:
                continue

        return None

    def _resolve_reexported_class(self, init_file: Path, class_name: str) -> Path | None:
        """根据 __init__.py 中的导入语句定位类的真实源文件

        当 `_resolve_component_file` 命中一个 `__init__.py` 但目标类并非直接
        定义于其中（而是通过 `from .sub_module import ClassName` 重新导出）时，
        使用本方法解析相对导入，定位真实源文件路径。

        解析步骤：
        1. 使用 CodeParser 收集 `__init__.py` 中的所有导入
        2. 查找目标类名对应的相对导入路径（如 `.main_config_router`）
        3. 按前导点数计算相对层级（1 个点=同目录，2 个点=父目录，...）
        4. 将相对模块路径转换为文件路径，返回真实源文件

        Args:
            init_file: __init__.py 文件路径
            class_name: 待定位的组件类名

        Returns:
            真实源文件路径；找不到时返回 None
        """
        try:
            parser = CodeParser.from_file(init_file)
        except Exception:
            return None

        # plugin_name 传空串：相对导入全部收集，绝对导入也全部收集
        imports = self._collect_imports_from_parser(parser, "")
        if class_name not in imports:
            return None

        relative_module = imports[class_name]  # 如 ".main_config_router" 或 "..sub.file"

        # 前导点数表示相对层级：1 个点=同目录，2 个点=上一级，依此类推
        dot_count = len(relative_module) - len(relative_module.lstrip("."))
        module_remainder = relative_module.lstrip(".")

        # 基准目录：从 __init__.py 所在目录开始按需向上回溯
        base_dir = init_file.parent
        for _ in range(max(dot_count - 1, 0)):
            base_dir = base_dir.parent

        if not module_remainder:
            # from . import ClassName 形式——无法仅凭类名定位文件，
            # 交给调用方的全目录搜索兜底
            return None

        # ".main_config_router" -> "main_config_router.py"
        module_path = module_remainder.replace(".", "/")
        candidate = base_dir / f"{module_path}.py"
        if candidate.exists():
            return candidate

        # 模块本身是子包：递归到子包的 __init__.py
        candidate_init = base_dir / module_path / "__init__.py"
        if candidate_init.exists():
            return candidate_init

        return None

    # ========================================
    # 方法验证方法
    # ========================================

    def _validate_required_methods(
        self, class_node: cst.ClassDef, class_name: str, required_methods: list[str], component_file: Path
    ) -> None:
        """验证组件类是否实现了所有必需的方法 (使用 libcst)

        检查组件类中是否定义了所有必需的方法，并验证：
        1. 方法是否存在
        2. 方法是否为空实现（只有 pass 或 raise NotImplementedError）
        3. 方法签名是否符合规范（如果有签名要求）

        Args:
            class_node: 组件类的 CST 节点
            class_name: 组件类名
            required_methods: 必需方法名列表
            component_file: 组件源文件路径
        """
        # 提取类中定义的所有方法
        defined_methods = {}
        for node in class_node.body.body:
            if isinstance(node, cst.FunctionDef):
                defined_methods[node.name.value] = node

        # 获取基类名以查找签名要求（需要创建临时 parser 或传入）
        # 直接从 class_node 获取基类
        base_class = ""
        if class_node.bases:
            base = class_node.bases[0]
            if isinstance(base.value, cst.Name):
                base_class = base.value.value
            elif isinstance(base.value, cst.Attribute):
                base_class = base.value.attr.value
        
        method_signatures = self.COMPONENT_METHOD_SIGNATURES.get(base_class, {})

        # 检查每个必需方法
        for method_name in required_methods:
            if method_name not in defined_methods:
                self.result.add_error(
                    f"组件 {class_name} 缺少必需的方法: {method_name}",
                    file_path=str(component_file.relative_to(self.plugin_path)),
                    suggestion=f"在类中实现方法:\n    async def {method_name}(self, ...):\n        ... | 可运行 'mpdt check --fix' 自动修复",
                )
            else:
                method_node = defined_methods[method_name]

                # 检查方法是否为空实现
                self._check_method_implementation_cst(class_node, method_name, class_name, component_file)

                # 检查方法签名（如果有签名要求）
                if method_name in method_signatures:
                    signature_spec = method_signatures[method_name]
                    self._check_method_signature_cst(method_node, class_name, method_name, signature_spec, component_file)

    def _check_method_implementation_cst(
        self, class_node: cst.ClassDef, method_name: str, class_name: str, component_file: Path
    ) -> None:
        """检查方法是否为空实现或占位实现 (使用 libcst)

        判断方法体是否只包含以下内容：
        - 文档字符串（docstring）
        - pass 语句
        - raise NotImplementedError

        如果方法只包含以上内容，则认为是空实现，会产生警告。

        Args:
            class_node: 类定义节点
            method_name: 方法名
            class_name: 类名
            component_file: 组件文件路径
        """
        # 找到方法定义
        method_node = None
        for node in class_node.body.body:
            if isinstance(node, cst.FunctionDef) and node.name.value == method_name:
                method_node = node
                break

        if not method_node:
            return

        # 检查方法体
        if not method_node.body.body:
            self.result.add_warning(
                f"组件 {class_name} 的方法 {method_name} 为空",
                file_path=str(component_file.relative_to(self.plugin_path)),
            )
            return

        # 检查是否只有 pass 或 raise NotImplementedError
        is_stub = True
        for stmt in method_node.body.body:
            # 处理 SimpleStatementLine
            if isinstance(stmt, cst.SimpleStatementLine):
                for simple_stmt in stmt.body:
                    # 跳过文档字符串
                    if isinstance(simple_stmt, cst.Expr):
                        if isinstance(simple_stmt.value, (cst.SimpleString, cst.ConcatenatedString)):
                            continue

                    # 检查是否为 pass
                    if isinstance(simple_stmt, cst.Pass):
                        continue

                    # 检查是否为 raise NotImplementedError
                    if isinstance(simple_stmt, cst.Raise):
                        if simple_stmt.exc and isinstance(simple_stmt.exc, cst.Call):
                            if isinstance(simple_stmt.exc.func, cst.Name) and simple_stmt.exc.func.value == "NotImplementedError":
                                continue

                    # 如果有其他语句，说明不是空实现
                    is_stub = False
                    break
            else:
                # 如果有复合语句（if, for, while等），说明不是空实现
                is_stub = False
                break

            if not is_stub:
                break

        if is_stub:
            self.result.add_warning(
                f"组件 {class_name} 的方法 {method_name} 只包含 pass 或 raise NotImplementedError，可能未实现",
                file_path=str(component_file.relative_to(self.plugin_path)),
                suggestion=f"请实现方法 {method_name} 的具体逻辑",
            )

    def _check_method_signature_cst(
        self,
        method_node: cst.FunctionDef,
        class_name: str,
        method_name: str,
        signature_spec: dict,
        component_file: Path,
    ) -> None:
        """检查方法签名是否符合规范要求 (使用 libcst)

        根据 COMPONENT_METHOD_SIGNATURES 中定义的规范，验证方法的：
        1. 是否为异步方法（async def）
        2. 参数数量和类型是否正确
        3. 返回类型注解是否存在和匹配

        对于参数为 "variable" 的方法，跳过严格的参数检查（支持 *args, **kwargs）。

        Args:
            method_node: 方法定义的 CST 节点
            class_name: 类名
            method_name: 方法名
            signature_spec: 签名规范字典，包含 params, return_type, is_async
            component_file: 组件文件路径
        """
        # 检查是否为异步方法
        is_async_required = signature_spec.get("is_async", False)
        is_async_actual = method_node.asynchronous is not None

        if is_async_required and not is_async_actual:
            self.result.add_error(
                f"组件 {class_name} 的方法 {method_name} 应该是异步方法（使用 async def）",
                file_path=str(component_file.relative_to(self.plugin_path)),
                suggestion=f"将 'def {method_name}' 改为 'async def {method_name}' | 可运行 'mpdt check --fix' 自动修复",
            )
        elif not is_async_required and is_async_actual:
            self.result.add_warning(
                f"组件 {class_name} 的方法 {method_name} 不应该是异步方法",
                file_path=str(component_file.relative_to(self.plugin_path)),
                suggestion=f"将 'async def {method_name}' 改为 'def {method_name}' | 可运行 'mpdt check --fix' 自动修复",
            )

        # 检查参数（排除 self）
        required_params = signature_spec.get("params", [])

        # 如果 params 为 "variable"，表示接受可变参数 (*args, **kwargs)，跳过严格的参数检查
        if required_params == "variable":
            # 对于可变参数方法，只需要确保方法存在即可
            pass
        elif isinstance(required_params, list):
            actual_args = method_node.params.params[1:] if len(method_node.params.params) > 0 else []  # 跳过 self

            # 检查参数数量
            min_params = sum(1 for param in required_params if param[1] != "optional")
            max_params = len(required_params)

            if len(actual_args) < min_params:
                param_names = [param[0] for param in required_params if param[1] != "optional"]
                self.result.add_error(
                    f"组件 {class_name} 的方法 {method_name} 缺少必需参数，应包含: {', '.join(param_names)}",
                    file_path=str(component_file.relative_to(self.plugin_path)),
                    suggestion=f"方法签名应为: {'async ' if is_async_required else ''}def {method_name}(self, {', '.join(param_names)}) | 可运行 'mpdt check --fix' 自动修复",
                )
            elif len(actual_args) > max_params and not method_node.params.star_arg and not method_node.params.star_kwarg:
                # 如果参数过多且没有 *args 或 **kwargs
                expected_params = [param[0] for param in required_params]
                self.result.add_warning(
                    f"组件 {class_name} 的方法 {method_name} 参数过多，预期: {', '.join(expected_params) if expected_params else '无参数'}",
                    file_path=str(component_file.relative_to(self.plugin_path)),
                    suggestion="可运行 'mpdt check --fix' 尝试自动修复",
                )

        # 检查返回类型注解
        expected_return = signature_spec.get("return_type")
        if expected_return and method_node.returns:
            # 使用临时 parser 来提取类型注解
            temp_parser = CodeParser("")
            actual_return = temp_parser.extract_type_annotation(method_node.returns)
            if actual_return and not self._compare_type_annotations(actual_return, expected_return):
                self.result.add_warning(
                    f"组件 {class_name} 的方法 {method_name} 返回类型注解不匹配，预期: {expected_return}，实际: {actual_return}",
                    file_path=str(component_file.relative_to(self.plugin_path)),
                    suggestion=f"建议修改返回类型注解为: -> {expected_return}",
                )
        elif expected_return and not method_node.returns:
            self.result.add_warning(
                f"组件 {class_name} 的方法 {method_name} 缺少返回类型注解，建议添加: -> {expected_return}",
                file_path=str(component_file.relative_to(self.plugin_path)),
            )

    # ========================================
    # 类型注解比较方法
    # ========================================

    def _compare_type_annotations(self, actual: str, expected: str) -> bool:
        """比较两个类型注解是否匹配（采用宽松比较策略）

        支持多种匹配策略：
        1. 精确匹配: 字符串完全相同
        2. Optional 等价: Optional[str] 等价于 str | None
        3. 泛型基类型匹配: tuple 匹配 tuple[bool, str]
        4. Union 等价: Union[str, None] 等价于 str | None

        这种宽松策略允许不同风格的类型注解通过验证。

        Args:
            actual: 实际的类型注解字符串
            expected: 期望的类型注解字符串

        Returns:
            是否匹配，True 表示匹配，False 表示不匹配
        """
        # 标准化类型字符串（移除空格）
        actual = actual.replace(" ", "")
        expected = expected.replace(" ", "")

        def _normalize_union_syntax(value: str) -> str:
            """将 Optional[X] / Union[X, Y] 统一成 X|Y 形式。"""
            if value.startswith("Optional[") and value.endswith("]"):
                return value[len("Optional[") : -1] + "|None"
            if value.startswith("Union[") and value.endswith("]"):
                inner = value[len("Union[") : -1]
                parts: list[str] = []
                depth = 0
                start = 0
                for idx, char in enumerate(inner):
                    if char in "[(":
                        depth += 1
                    elif char in "])":
                        depth -= 1
                    elif char == "," and depth == 0:
                        parts.append(inner[start:idx])
                        start = idx + 1
                parts.append(inner[start:])
                return "|".join(parts)
            return value

        def _split_top_level_union(value: str) -> list[str]:
            parts: list[str] = []
            depth = 0
            start = 0
            for idx, char in enumerate(value):
                if char in "[(":
                    depth += 1
                elif char in "])":
                    depth -= 1
                elif char == "|" and depth == 0:
                    parts.append(value[start:idx])
                    start = idx + 1
            parts.append(value[start:])
            return parts

        actual = _normalize_union_syntax(actual)
        expected = _normalize_union_syntax(expected)

        # 直接比较
        if actual == expected:
            return True

        # 联合类型：实际类型是期望联合类型的子集即视为兼容
        # 例如 MessageEnvelope 兼容 MessageEnvelope | None
        if "|" in actual or "|" in expected:
            actual_members = set(_split_top_level_union(actual))
            expected_members = set(_split_top_level_union(expected))
            if actual_members == expected_members or actual_members <= expected_members:
                return True

        # 宽松匹配：泛型基类型匹配
        # 例如 tuple 可以匹配 tuple[bool, str]，dict 可以匹配 dict[str, Any]
        actual_base = actual.split("[")[0]
        expected_base = expected.split("[")[0]

        if actual_base == expected_base:
            return True

        return False
