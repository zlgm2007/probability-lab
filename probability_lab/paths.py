"""项目路径的统一入口。

所有运行期目录（config / data / reports / logs / web）都相对项目根目录定位，
模块内不再各自用 ``Path(__file__).parents[...]`` 推算层级。

项目根目录默认是 ``probability_lab`` 包的上一级（仓库根目录）；
也可以通过环境变量 ``PROBABILITY_LAB_HOME`` 指向其它目录（例如把数据放到仓库之外）。
"""
from __future__ import annotations

import os
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = PACKAGE_DIR.parent
ROOT = Path(os.environ.get("PROBABILITY_LAB_HOME") or PROJECT_ROOT).expanduser().resolve()

# 静态前端
WEB_DIR = ROOT / "web"

# 配置（db.json 为本机配置，不入库；db.example.json 为模板）
CONFIG_DIR = ROOT / "config"
CONFIG_PATH = CONFIG_DIR / "db.json"
CONFIG_EXAMPLE_PATH = CONFIG_DIR / "db.example.json"

# 运行期数据（不入库）：SQLite 兜底库、抓取原始 JSON 缓存
DATA_DIR = ROOT / "data"
RAW_DIR = DATA_DIR / "raw"                 # 双色球；大乐透为 RAW_DIR / "dlt"
SSQ_DB_PATH = DATA_DIR / "ssq.db"
DLT_DB_PATH = DATA_DIR / "dlt.db"

# 运行期产物（不入库）：回测报告、服务日志
REPORT_DIR = ROOT / "reports"
LOG_DIR = ROOT / "logs"

# 随源码分发的业务静态资源（规则文本），位于包内、不随数据目录变化
SSQ_RULES_PATH = PACKAGE_DIR / "ssq" / "resources" / "rules.json"
DLT_RULES_PATH = PACKAGE_DIR / "dlt" / "resources" / "rules.json"   # 可选：官网规则文本缓存


def resolve_path(value: str | os.PathLike[str]) -> Path:
    """把配置里的路径统一成绝对路径：相对路径按项目根目录解析。"""
    path = Path(value).expanduser()
    return path if path.is_absolute() else (ROOT / path).resolve()