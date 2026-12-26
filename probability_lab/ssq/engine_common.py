"""服务层公共常量与异常定义（被 engine 及各 mixin 共用，避免循环导入）。"""
from __future__ import annotations

from ..paths import ROOT, SSQ_RULES_PATH

RULES_PATH = SSQ_RULES_PATH
MAX_BUDGET = 2000
CURVE_BUDGETS = [2, 4, 8, 10, 16, 20, 32, 50, 100, 200, 300, 500, 1000, 2000]
DEFAULT_SEED = 20261221


class ServiceError(ValueError):
    """业务校验错误（返回 HTTP 400）。"""
