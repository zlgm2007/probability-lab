"""数据库表结构定义：SQLite（SCHEMA）与 MySQL（MYSQL_DDL）。"""
from __future__ import annotations

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    name TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS draws (
    code TEXT PRIMARY KEY,
    issue_year INTEGER NOT NULL,
    seq INTEGER NOT NULL,
    draw_date TEXT NOT NULL,
    week TEXT,
    reds TEXT NOT NULL,          -- 6 个红球，逗号分隔，升序，两位数
    blue INTEGER NOT NULL,
    sales INTEGER,
    poolmoney INTEGER,
    content TEXT,
    source TEXT DEFAULT 'cwl.gov.cn',
    raw_json TEXT,
    fetched_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_draws_date ON draws(draw_date);
CREATE INDEX IF NOT EXISTS idx_draws_year ON draws(issue_year, seq);

CREATE TABLE IF NOT EXISTS prizes (
    code TEXT NOT NULL,
    type INTEGER NOT NULL,       -- 1..6 对应一至六等奖，7 为特别规定福运奖
    num INTEGER,                 -- 中奖注数
    money INTEGER,               -- 单注奖金（元）
    money_raw TEXT,
    PRIMARY KEY (code, type),
    FOREIGN KEY (code) REFERENCES draws(code) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS prediction_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    target_issue TEXT NOT NULL,
    model TEXT NOT NULL,
    reds TEXT NOT NULL,
    blues TEXT NOT NULL,         -- 多个蓝球逗号分隔
    budget INTEGER NOT NULL,     -- 元
    special INTEGER DEFAULT 0,   -- 是否按特别规定（福运奖）演算
    tickets_json TEXT NOT NULL,  -- 完整投注单
    created_at TEXT NOT NULL,
    source TEXT DEFAULT 'manual', -- 记录来源：auto 全模型自动留档 / manual 手动保存方案
    evaluated INTEGER DEFAULT 0,
    result_json TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_pred_issue_model_budget_special
    ON prediction_log(target_issue, model, budget, special);

CREATE TABLE IF NOT EXISTS backtest_cache (
    cache_key TEXT PRIMARY KEY,
    payload TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""

MYSQL_DDL = [
    """
    CREATE TABLE IF NOT EXISTS meta (
        name VARCHAR(64) NOT NULL PRIMARY KEY,
        value TEXT
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS draws (
        code VARCHAR(16) NOT NULL PRIMARY KEY,
        issue_year INT NOT NULL,
        seq INT NOT NULL,
        draw_date VARCHAR(16) NOT NULL,
        week VARCHAR(16),
        reds VARCHAR(32) NOT NULL,
        blue INT NOT NULL,
        sales BIGINT,
        poolmoney BIGINT,
        content LONGTEXT,
        source VARCHAR(64) DEFAULT 'cwl.gov.cn',
        raw_json LONGTEXT,
        fetched_at VARCHAR(40),
        KEY idx_draws_date (draw_date),
        KEY idx_draws_year (issue_year, seq)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS prizes (
        code VARCHAR(16) NOT NULL,
        type INT NOT NULL,
        num INT,
        money BIGINT,
        money_raw VARCHAR(64),
        PRIMARY KEY (code, type),
        CONSTRAINT fk_prizes_draw FOREIGN KEY (code) REFERENCES draws(code) ON DELETE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS prediction_log (
        id INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
        target_issue VARCHAR(16) NOT NULL,
        model VARCHAR(32) NOT NULL,
        reds VARCHAR(64) NOT NULL,
        blues VARCHAR(32) NOT NULL,
        budget INT NOT NULL,
        special TINYINT DEFAULT 0,
        tickets_json LONGTEXT NOT NULL,
        created_at VARCHAR(40) NOT NULL,
        source VARCHAR(16) DEFAULT 'manual',
        evaluated TINYINT DEFAULT 0,
        result_json LONGTEXT,
        UNIQUE KEY idx_pred_issue_model_budget_special (target_issue, model, budget, special)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS backtest_cache (
        cache_key VARCHAR(128) NOT NULL PRIMARY KEY,
        payload LONGTEXT NOT NULL,
        updated_at VARCHAR(40) NOT NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
]

# 中文注释（表/字段），由 scripts/apply_db_comments.py 同步到 MySQL 的 COMMENT 元数据；
# 完整数据字典与字段语义见 docs/ssq_database.md。
COMMENT_MAP: dict[str, dict[str, str]] = {
    "draws": {
        "__table__": "双色球开奖记录：每期一行（数据源：中国福彩网官方接口）",
        "code": "期号，7位=年份(4位)+年内序号(3位)，如 2026146；字符串排序即时间顺序",
        "issue_year": "开奖年份，如 2026（期号前4位）",
        "seq": "年内序号，如 146（期号后3位）",
        "draw_date": "开奖日期 YYYY-MM-DD",
        "week": "开奖星期（中文，如 日）",
        "reds": "6个红球，两位数字、逗号分隔、升序，如 02,11,13,15,25,31",
        "blue": "蓝球号码 1~16",
        "sales": "当期销售额（元）",
        "poolmoney": "开奖后奖池资金（元）；>=15亿时下期触发特别规定福运奖",
        "content": "官网开奖公告正文（如一等奖中出地区）",
        "source": "数据来源标识，默认 cwl.gov.cn",
        "raw_json": "官网接口返回的该期原始 JSON（审计/离线重建用）",
        "fetched_at": "最近一次抓取入库时间（ISO 8601 带时区）",
    },
    "prizes": {
        "__table__": "奖级明细：每期每个奖级一行（1~6 一至六等奖，7 特别规定福运奖）",
        "code": "期号（外键 -> draws.code，级联删除）",
        "type": "奖级：1~6=一至六等奖，7=特别规定福运奖（3红0蓝 ¥5）",
        "num": "该奖级中奖注数（官网未公布时为 NULL）",
        "money": "该奖级单注奖金（元；一/二等奖为浮动奖）",
        "money_raw": "奖金原文（可能带括号说明，如 10000000元(含...)）",
    },
    "prediction_log": {
        "__table__": "预测留档：记录模型/方案对下一期的预测与完整投注单，开奖后自动回填结算",
        "id": "记录ID（自增主键）",
        "target_issue": "被预测期号（保存时为下一期，如 2026147）",
        "model": "模型 key（uniform/hot/omission/markov/bayes/rhythm/positional/logistic/ensemble）",
        "reds": "模型 Top6 红球（两位数字、逗号分隔、升序）",
        "blues": "模型 Top1 蓝球（字符串数字）",
        "budget": "投注预算（元，2 的倍数，2~2000）",
        "special": "是否按特别规定（含福运奖）演算：1是/0否",
        "tickets_json": "完整投注单 JSON 数组，每项 {\"reds\":[2,7,...],\"blue\":14}",
        "created_at": "创建/最近覆盖时间（ISO 8601 带时区）",
        "source": "记录来源：auto=每期全模型自动留档（1 注基准预测）；manual=用户保存的方案",
        "evaluated": "是否已按开奖结算：1已结算/0待结算",
        "result_json": "结算结果 JSON（中奖注数、奖级、奖金、回报），未结算为 NULL",
    },
    "backtest_cache": {
        "__table__": "回测结果缓存：单注回测与多注组合回测的完整报告 JSON",
        "cache_key": "缓存键：backtest_v1=单注回测；backtest_portfolio_v1:{budget}:{special}=多注组合回测",
        "payload": "完整回测报告 JSON（与 reports/*.json 同构）",
        "updated_at": "缓存写入时间（ISO 8601 带时区）",
    },
    "meta": {
        "__table__": "系统元信息（键值）：抓取与自动刷新状态",
        "name": "元信息键，如 last_check_at / last_check_result / last_update_fetch",
        "value": "文本值（ISO 时间或状态描述）",
    },
}
