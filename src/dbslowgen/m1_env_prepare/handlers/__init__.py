from dbslowgen.m1_env_prepare.handlers.base import MechanismHandler

_HANDLERS: dict[str, type[MechanismHandler]] = {}

def register(handler: type[MechanismHandler]) -> type[MechanismHandler]:
    _HANDLERS[handler.mechanism_id] = handler
    return handler

def get_handler(mechanism_id: str) -> MechanismHandler:
    handler_type = _HANDLERS.get(mechanism_id)
    if handler_type is None:
        raise KeyError(f"未注册的机理 handler: {mechanism_id}")
    return handler_type()

def registered_ids() -> list[str]:
    return sorted(_HANDLERS)
# 导入内置插件以触发注册。新增机理时可在插件包中注册新的 handler。
from dbslowgen.m1_env_prepare.handlers import builtin as _builtin  # noqa: F401,E402
