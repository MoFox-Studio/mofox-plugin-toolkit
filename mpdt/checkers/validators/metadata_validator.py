"""
插件元数据验证器
"""

from packaging.version import InvalidVersion, Version

from mpdt.utils.component_types import (
    KNOWN_COMPONENT_TYPES,
    LEGACY_COMPONENT_TYPE_HINTS,
    normalize_component_type,
)
from mpdt.utils.managers.manifest_manager import (
    ALLOWED_CATEGORIES,
    KNOWN_API_MODULES,
    ManifestManager,
)
from ..base import BaseValidator, ValidationResult


class MetadataValidator(BaseValidator):
    """插件清单验证器

    检查 manifest.json 是否完整且格式正确
    """

    # 必需的元数据字段
    REQUIRED_FIELDS = ["name", "version", "description", "author", "dependencies", "entry_point"]

    # 推荐的元数据字段
    RECOMMENDED_FIELDS = [
        "min_core_version",
        "api_version",
        "python_dependencies",
        "dependencies_required",
        "include",
        "categories",
        "tags",
    ]

    # Neo-MoFox 当前 PLUGIN_API_VERSIONS 中的合法 API 模块名
    KNOWN_API_MODULES = KNOWN_API_MODULES

    def validate(self) -> ValidationResult:
        """执行清单验证

        Returns:
            ValidationResult: 验证结果
        """
        # 使用 ManifestManager 加载 manifest
        manifest_manager = ManifestManager(self.plugin_path)
        
        if not manifest_manager.exists:
            self.result.add_error(
                "manifest.json 文件不存在",
                suggestion="请创建 manifest.json 文件并定义插件清单 | 可运行 'mpdt check --fix' 自动修复",
            )
            return self.result

        # 读取并解析 manifest.json
        try:
            manifest_data = manifest_manager.load()
            if manifest_data is None:
                self.result.add_error(
                    "无法加载 manifest.json",
                    file_path="manifest.json",
                )
                return self.result
        except ValueError as e:
            # ManifestManager 抛出 ValueError 表示 JSON 解析错误
            self.result.add_error(
                f"manifest.json 存在 JSON 语法错误: {e}",
                file_path="manifest.json",
                suggestion="请检查 JSON 格式是否正确",
            )
            return self.result
        except Exception as e:
            self.result.add_error(
                f"读取 manifest.json 失败: {e}",
                file_path="manifest.json",
            )
            return self.result

        self.result.add_info("找到 manifest.json 文件")

        # 检查必需字段
        missing_required = []
        for field in self.REQUIRED_FIELDS:
            if field not in manifest_data or not manifest_data[field]:
                missing_required.append(field)

        if missing_required:
            for field in missing_required:
                self.result.add_error(
                    f"manifest.json 缺少必需字段: {field}",
                    file_path="manifest.json",
                    suggestion=f'请在 manifest.json 中添加 "{field}" 字段 | 可运行 \'mpdt check --fix\' 自动修复',
                )
        else:
            self.result.add_info("所有必需的元数据字段都已提供")

        # 检查推荐字段
        missing_recommended = []
        for field in self.RECOMMENDED_FIELDS:
            if field not in manifest_data:
                missing_recommended.append(field)
            elif field in ("python_dependencies", "dependencies_required", "include"):
                # 空列表 / False 也是有效声明
                continue
            elif not manifest_data[field]:
                missing_recommended.append(field)

        if missing_recommended:
            fields_str = ", ".join(f'"{f}"' for f in missing_recommended)
            self.result.add_warning(
                f"建议添加以下元数据字段: {', '.join(missing_recommended)}",
                file_path="manifest.json",
                suggestion=f"在 manifest.json 中添加: {fields_str}",
            )

        # 验证 dependencies 结构
        if "dependencies" in manifest_data:
            deps = manifest_data["dependencies"]
            if not isinstance(deps, dict):
                self.result.add_error(
                    "dependencies 字段必须是一个对象",
                    file_path="manifest.json",
                    suggestion='请使用格式: "dependencies": {"plugins": [], "components": []}',
                )
            else:
                # 检查 plugins 和 components 列表
                if "plugins" in deps and not isinstance(deps["plugins"], list):
                    self.result.add_error(
                        'dependencies.plugins 必须是数组',
                        file_path="manifest.json",
                    )
                if "components" in deps and not isinstance(deps["components"], list):
                    self.result.add_error(
                        'dependencies.components 必须是数组',
                        file_path="manifest.json",
                    )

        # 验证 include 结构（如果存在）
        if "include" in manifest_data:
            include_list = manifest_data["include"]
            if not isinstance(include_list, list):
                self.result.add_error(
                    "include 字段必须是一个数组",
                    file_path="manifest.json",
                    suggestion='请使用格式: "include": [{"component_type": "...", "component_name": "..."}]',
                )
            else:
                # 验证每个 include 项
                for i, item in enumerate(include_list):
                    if not isinstance(item, dict):
                        self.result.add_warning(
                            f"include[{i}] 必须是对象",
                            file_path="manifest.json",
                        )
                        continue

                    # 检查必需的组件字段
                    if "component_type" not in item:
                        self.result.add_warning(
                            f"include[{i}] 缺少 component_type 字段",
                            file_path="manifest.json",
                        )
                    else:
                        raw_component_type = item.get("component_type")
                        if not isinstance(raw_component_type, str) or not raw_component_type.strip():
                            self.result.add_warning(
                                f"include[{i}].component_type 必须是非空字符串",
                                file_path="manifest.json",
                            )
                        else:
                            component_type = normalize_component_type(raw_component_type)
                            if component_type == "collection":
                                self.result.add_warning(
                                    f"include[{i}] 使用了已移除的组件类型 collection",
                                    file_path="manifest.json",
                                    suggestion="Neo-MoFox 已移除 Collection 组件，请改用 action/tool 等组件",
                                )
                            elif raw_component_type in LEGACY_COMPONENT_TYPE_HINTS:
                                suggested = LEGACY_COMPONENT_TYPE_HINTS[raw_component_type]
                                self.result.add_warning(
                                    f"include[{i}].component_type '{raw_component_type}' 已过时，应使用 '{suggested}'",
                                    file_path="manifest.json",
                                    suggestion=f'将 component_type 改为 "{suggested}"',
                                )
                            elif component_type not in KNOWN_COMPONENT_TYPES:
                                self.result.add_warning(
                                    f"include[{i}].component_type '{raw_component_type}' 不是已知组件类型",
                                    file_path="manifest.json",
                                )
                    if "component_name" not in item:
                        self.result.add_warning(
                            f"include[{i}] 缺少 component_name 字段",
                            file_path="manifest.json",
                        )

                    # 验证 dependencies 字段（组件级依赖）
                    if "dependencies" in item and not isinstance(item["dependencies"], list):
                        self.result.add_warning(
                            f"include[{i}].dependencies 必须是数组",
                            file_path="manifest.json",
                        )

        # 验证 entry_point 文件是否存在
        if "entry_point" in manifest_data:
            entry_point = self.plugin_path / manifest_data["entry_point"]
            if not entry_point.exists():
                self.result.add_warning(
                    f"entry_point 指向的文件不存在: {manifest_data['entry_point']}",
                    file_path="manifest.json",
                    suggestion=f"请确保文件 {manifest_data['entry_point']} 存在",
                )

        # 验证版本号格式
        if "version" in manifest_data:
            version = manifest_data["version"]
            try:
                Version(str(version))
            except InvalidVersion:
                self.result.add_warning(
                    f"版本号格式建议使用语义化版本（如 1.0.0）: {version}",
                    file_path="manifest.json",
                )

        # 验证 min_core_version 格式（加载器会严格解析，格式错误会导致插件被拒绝）
        if "min_core_version" in manifest_data and manifest_data["min_core_version"]:
            min_core_version = manifest_data["min_core_version"]
            if not isinstance(min_core_version, str):
                self.result.add_error(
                    "min_core_version 必须是字符串",
                    file_path="manifest.json",
                )
            else:
                try:
                    Version(min_core_version)
                except InvalidVersion:
                    self.result.add_error(
                        f"min_core_version 版本号格式无效: {min_core_version}",
                        file_path="manifest.json",
                        suggestion="请使用语义化版本（如 1.3.0）",
                    )

        # 验证 api_version（字符串或按 API 模块声明的对象）
        if "api_version" in manifest_data and manifest_data["api_version"]:
            api_version = manifest_data["api_version"]
            if isinstance(api_version, str):
                try:
                    Version(api_version)
                except InvalidVersion:
                    self.result.add_error(
                        f"api_version 版本号格式无效: {api_version}",
                        file_path="manifest.json",
                    )
            elif isinstance(api_version, dict):
                if not api_version:
                    self.result.add_error(
                        "api_version 不能为空对象",
                        file_path="manifest.json",
                    )
                for api_name, required_version in api_version.items():
                    if api_name not in self.KNOWN_API_MODULES:
                        self.result.add_error(
                            f"api_version 声明了未知的 API 模块: {api_name}",
                            file_path="manifest.json",
                            suggestion="API 模块名应与 src/app/plugin_system/api/ 下的 *_api 模块一致",
                        )
                        continue
                    if not isinstance(required_version, str) or not required_version.strip():
                        self.result.add_error(
                            f"api_version.{api_name} 必须是非空版本字符串",
                            file_path="manifest.json",
                        )
                        continue
                    try:
                        Version(required_version)
                    except InvalidVersion:
                        self.result.add_error(
                            f"api_version.{api_name} 版本号格式无效: {required_version}",
                            file_path="manifest.json",
                        )
            else:
                self.result.add_error(
                    "api_version 必须是字符串或对象",
                    file_path="manifest.json",
                    suggestion='示例: "api_version": {"log_api": "1.0.0"}',
                )

        # 验证 python_dependencies / dependencies_required
        if "python_dependencies" in manifest_data:
            python_dependencies = manifest_data["python_dependencies"]
            if not isinstance(python_dependencies, list) or any(
                not isinstance(item, str) for item in python_dependencies
            ):
                self.result.add_error(
                    "python_dependencies 必须是字符串列表",
                    file_path="manifest.json",
                    suggestion='示例: "python_dependencies": ["requests>=2.28.0"]',
                )

        if "dependencies_required" in manifest_data and not isinstance(
            manifest_data["dependencies_required"], bool
        ):
            self.result.add_error(
                "dependencies_required 必须是布尔值",
                file_path="manifest.json",
            )

        # 验证 categories（分类）
        categories = manifest_manager.get_categories()
        if not categories:
            self.result.add_warning(
                "manifest.json 缺少 categories 字段",
                file_path="manifest.json",
                suggestion=f"请添加 categories 字段，取值范围: {', '.join(ALLOWED_CATEGORIES)}",
            )
        elif len(categories) != 1:
            self.result.add_warning(
                f"categories 必须只包含一个值（当前: {len(categories)} 个）",
                file_path="manifest.json",
                suggestion=f"请选择一个分类: {', '.join(ALLOWED_CATEGORIES)}",
            )
        elif categories[0] not in ALLOWED_CATEGORIES:
            self.result.add_warning(
                f"categories 的值 '{categories[0]}' 不在允许的范围内",
                file_path="manifest.json",
                suggestion=f"允许的分类: {', '.join(ALLOWED_CATEGORIES)}",
            )
        else:
            self.result.add_info(f"categories 验证通过: {categories[0]}")

        # 验证 tags（标签）
        tags = manifest_manager.get_tags()
        if not tags:
            self.result.add_warning(
                "manifest.json 缺少 tags 字段或 tags 为空",
                file_path="manifest.json",
                suggestion="请添加至少一个标签（多个标签用数组表示）",
            )
        else:
            self.result.add_info(f"tags 验证通过: {len(tags)} 个标签")

        return self.result
