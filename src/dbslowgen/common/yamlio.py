from pathlib import Path
from typing import Any
import yaml
from dbslowgen.common.errors import ConfigError

def read_yaml(path: Path) -> dict[str, Any]:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except OSError as exc:
        raise ConfigError(f"读取配置失败: {path}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"配置根节点必须是对象: {path}")
    return data
