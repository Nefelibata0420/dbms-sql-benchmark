class DbslowgenError(Exception):
    """框架基础异常。"""

class ConfigError(DbslowgenError):
    """配置错误。"""

class ValidationError(DbslowgenError):
    """请求参数校验错误。"""
