from __future__ import annotations

import json
from pathlib import Path

from mpdt.checkers.validators import ComponentValidator, ConfigValidator, MetadataValidator
from mpdt.commands.generate import generate_component
from mpdt.commands.init import init_plugin
from mpdt.utils.component_types import normalize_component_type, normalize_template_type
from mpdt.utils.managers.manifest_manager import ManifestManager


def test_component_type_aliases_are_normalized() -> None:
    assert normalize_component_type("plus_command") == "command"
    assert normalize_component_type("plus-command") == "command"
    assert normalize_component_type("event") == "event_handler"
    assert normalize_component_type("event_handler") == "event_handler"
    assert normalize_template_type("plus_command") == "command"
    assert normalize_template_type("command") == "command"


def test_init_command_template_uses_commands_dir_and_manifest_type(tmp_path: Path) -> None:
    init_plugin(
        plugin_name="compat_init",
        template="command",
        author="Tester",
        output_dir=str(tmp_path),
        init_git=False,
    )

    plugin_dir = tmp_path / "compat_init"
    assert (plugin_dir / "components" / "commands" / "example_command.py").exists()
    assert not (plugin_dir / "components" / "plus_command").exists()

    manifest = json.loads((plugin_dir / "manifest.json").read_text(encoding="utf-8"))
    assert any(item["component_type"] == "command" for item in manifest["include"])
    assert all(item["component_type"] != "plus_command" for item in manifest["include"])

    plugin_source = (plugin_dir / "plugin.py").read_text(encoding="utf-8")
    assert "plugin_version" not in plugin_source
    assert "plugin_author" not in plugin_source
    assert "plugin_description" not in plugin_source


def test_generate_config_updates_configs_and_aliases_register_components(tmp_path: Path) -> None:
    init_plugin(
        plugin_name="compat_generate",
        template="basic",
        author="Tester",
        output_dir=str(tmp_path),
        init_git=False,
    )
    plugin_dir = tmp_path / "compat_generate"

    # 将 configs 改成带类型注解的 AnnAssign 形式，验证生成器能正确追加配置类
    plugin_file = plugin_dir / "plugin.py"
    source = plugin_file.read_text(encoding="utf-8")
    source = source.replace(
        "    configs = [Config]",
        "    configs: list[type] = [Config]",
    )
    plugin_file.write_text(source, encoding="utf-8")

    generate_component(
        component_type="config",
        component_name="extra_config",
        description="Extra config",
        output_dir=str(plugin_dir),
        force=True,
    )
    generate_component(
        component_type="plus-command",
        component_name="hello_cmd",
        description="Hello command",
        output_dir=str(plugin_dir),
        force=True,
    )
    generate_component(
        component_type="event",
        component_name="on_message",
        description="Message event",
        output_dir=str(plugin_dir),
        force=True,
    )

    plugin_source = plugin_file.read_text(encoding="utf-8")
    assert "from .components.configs.extra_config import ExtraConfig" in plugin_source
    assert "configs: list[type] = [Config, ExtraConfig]" in plugin_source
    assert "from .components.commands.hello_cmd import HelloCmd" in plugin_source
    assert "from .components.events.on_message import OnMessage" in plugin_source
    assert "return [HelloCmd, OnMessage]" in plugin_source
    assert (plugin_dir / "components" / "commands" / "hello_cmd.py").exists()
    assert (plugin_dir / "components" / "events" / "on_message.py").exists()

    manifest = json.loads((plugin_dir / "manifest.json").read_text(encoding="utf-8"))
    component_types = {item["component_type"] for item in manifest["include"]}
    assert {"config", "command", "event_handler"}.issubset(component_types)
    assert "plus_command" not in component_types
    assert "event" not in component_types

    config_result = ConfigValidator(plugin_dir).validate()
    config_errors = [i.message for i in config_result.issues if i.level.value == "error"]
    assert config_errors == []


def test_action_without_associated_types_is_rejected_by_validator(tmp_path: Path) -> None:
    init_plugin(
        plugin_name="compat_action",
        template="action",
        author="Tester",
        output_dir=str(tmp_path),
        init_git=False,
    )
    plugin_dir = tmp_path / "compat_action"
    action_file = plugin_dir / "components" / "actions" / "example_action.py"
    source = action_file.read_text(encoding="utf-8")
    source = source.replace('    associated_types: list[str] = ["text"]\n', "")
    action_file.write_text(source, encoding="utf-8")

    result = ComponentValidator(plugin_dir).validate()
    errors = [i.message for i in result.issues if i.level.value == "error"]
    assert any("associated_types" in message for message in errors)


def test_manifest_validation_checks_api_version_and_new_fields(tmp_path: Path) -> None:
    plugin_dir = tmp_path / "manifest_plugin"
    plugin_dir.mkdir()
    manifest = {
        "name": "manifest_plugin",
        "version": "1.0.0",
        "description": "demo",
        "author": "Tester",
        "dependencies": {"plugins": [], "components": []},
        "entry_point": "plugin.py",
        "min_core_version": "not-a-version",
        "api_version": {"unknown_api": "1.0.0", "log_api": "bad"},
        "python_dependencies": ["requests>=2.28"],
        "dependencies_required": "yes",
    }
    (plugin_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    ok, errors = ManifestManager(plugin_dir).validate()
    assert not ok
    assert any("min_core_version" in error for error in errors)
    assert any("api_version.unknown_api" in error for error in errors)
    assert any("api_version.log_api" in error for error in errors)
    assert any("dependencies_required" in error for error in errors)

    result = MetadataValidator(plugin_dir).validate()
    metadata_errors = [i.message for i in result.issues if i.level.value == "error"]
    assert any("未知的 API 模块" in message for message in metadata_errors)
    assert any("dependencies_required" in message for message in metadata_errors)


def test_dev_bridge_and_entrypoint_use_current_neo_mofox_names() -> None:
    project_root = Path(__file__).resolve().parents[1]
    dev_source = (project_root / "mpdt" / "commands" / "dev.py").read_text(encoding="utf-8")
    assert "uv run main.py" in dev_source
    assert "uv run bot.py" not in dev_source

    bridge_source = (
        project_root / "mpdt" / "dev" / "bridge_plugin" / "plugin.py"
    ).read_text(encoding="utf-8")
    assert "async def on_plugin_unloaded" in bridge_source
    assert "async def on_plugin_unload(" not in bridge_source
