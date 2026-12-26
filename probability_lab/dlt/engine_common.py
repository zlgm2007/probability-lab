"""大乐透 Service 公共常量与异常。"""
from __future__ import annotations

from ..paths import DLT_RULES_PATH, ROOT

DEFAULT_SEED = 20261226
MAX_BUDGET = 2000
MAX_TICKETS = 1000
RULES_PATH = DLT_RULES_PATH   # 可选：官网规则文本缓存

# 加注模拟预算档位（非追加：2 的倍数；追加：3 的倍数，单注 3 元）
CURVE_BUDGETS_STD = [2, 4, 10, 20, 40, 66, 100, 132, 200, 300, 500, 1000, 1500, 2000]
CURVE_BUDGETS_APPEND = [3, 6, 15, 30, 60, 99, 150, 198, 300, 450, 750, 1200, 1500, 1800]
BACK_PAIRS_TOTAL = 66          # C(12,2)：后区对子全覆盖门槛 = 66 注 / ¥132（非追加）/ ¥198（追加）
GUARANTEE_BUDGET_STD = 132


class ServiceError(ValueError):
    """业务校验错误（由 server 统一转为 400 JSON）。"""