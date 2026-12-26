"""超级大乐透独立数据库表结构（库名 dlt / SQLite data/dlt.db，与双色球 ssq 库完全隔离）。

表：meta / draws / prizes / prediction_log / backtest_cache
- draws.fronts 前区 5 码、draws.backs 后区 2 码；draws.rules_era 记录该期适用的规则时代（A/B/C）。
- prizes.tier 为「该期规则时代下」的官方奖级序号（A 1~6，B 1~9，C 1~7）；只存基本投注单注奖金（不含追加/派奖）。
"""
from __future__ import annotations

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    name TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS draws (
    code TEXT PRIMARY KEY,            -- 5 位期号：YY+3位年内序号，如 26147
    issue_year INTEGER NOT NULL,      -- 四位年份，如 2026
    seq INTEGER NOT NULL,
    draw_date TEXT NOT NULL,          -- YYYY-MM-DD
    week TEXT,
    fronts TEXT NOT NULL,             -- 前区 5 码，两位数字、逗号分隔、升序
    backs TEXT NOT NULL,              -- 后区 2 码，两位数字、逗号分隔、升序
    sales INTEGER,
    poolmoney INTEGER,
    rules_era TEXT NOT NULL DEFAULT 'C',   -- 规则时代 A=6奖级 B=9奖级 C=7奖级(现行)
    source TEXT DEFAULT 'sporttery.cn',
    raw_json TEXT,
    fetched_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_dlt_draws_date ON draws(draw_date);
CREATE INDEX IF NOT EXISTS idx_dlt_draws_year ON draws(issue_year, seq);

CREATE TABLE IF NOT EXISTS prizes (
    code TEXT NOT NULL,
    tier INTEGER NOT NULL,            -- 该期规则时代的官方奖级序号（基本投注，不含追加）
    tier_label TEXT,                  -- 官方奖级名，如 一等奖
    num INTEGER,                      -- 中奖注数（基本投注）
    money INTEGER,                    -- 单注奖金（元，基本投注）
    money_raw TEXT,
    PRIMARY KEY (code, tier),
    FOREIGN KEY (code) REFERENCES draws(code) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS prediction_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    target_issue TEXT NOT NULL,
    model TEXT NOT NULL,
    fronts TEXT NOT NULL,             -- 模型首选前区 5 码
    backs TEXT NOT NULL,              -- 模型首选后区 2 码
    budget INTEGER NOT NULL,          -- 元
    appended INTEGER DEFAULT 0,       -- 是否追加投注（每注 3 元）
    tickets_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    source TEXT DEFAULT 'manual',
    evaluated INTEGER DEFAULT 0,
    result_json TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_dlt_pred_issue_model_budget_app
    ON prediction_log(target_issue, model, budget, appended);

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
        fronts VARCHAR(32) NOT NULL,
        backs VARCHAR(16) NOT NULL,
        sales BIGINT,
        poolmoney BIGINT,
        rules_era VARCHAR(2) NOT NULL DEFAULT 'C',
        source VARCHAR(64) DEFAULT 'sporttery.cn',
        raw_json LONGTEXT,
        fetched_at VARCHAR(40),
        KEY idx_dlt_draws_date (draw_date),
        KEY idx_dlt_draws_year (issue_year, seq)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS prizes (
        code VARCHAR(16) NOT NULL,
        tier INT NOT NULL,
        tier_label VARCHAR(32),
        num INT,
        money BIGINT,
        money_raw VARCHAR(64),
        PRIMARY KEY (code, tier),
        CONSTRAINT fk_dlt_prizes_draw FOREIGN KEY (code) REFERENCES draws(code) ON DELETE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS prediction_log (
        id INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
        target_issue VARCHAR(16) NOT NULL,
        model VARCHAR(32) NOT NULL,
        fronts VARCHAR(48) NOT NULL,
        backs VARCHAR(24) NOT NULL,
        budget INT NOT NULL,
        appended TINYINT DEFAULT 0,
        tickets_json LONGTEXT NOT NULL,
        created_at VARCHAR(40) NOT NULL,
        source VARCHAR(16) DEFAULT 'manual',
        evaluated TINYINT DEFAULT 0,
        result_json LONGTEXT,
        UNIQUE KEY idx_dlt_pred_issue_model_budget_app (target_issue, model, budget, appended)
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

COMMENT_MAP: dict[str, dict[str, str]] = {
    "draws": {
        "__table__": "超级大乐透开奖记录：每期一行（数据源：中国体彩网官方接口 webapi.sporttery.cn，gameNo=85）",
        "code": "期号，5 位=年份后两位+年内序号(3位)，如 26147；字符串排序即时间顺序",
        "issue_year": "开奖年份，如 2026",
        "seq": "年内序号，如 147",
        "draw_date": "开奖日期 YYYY-MM-DD（周一、周三、周六开奖）",
        "week": "开奖星期（中文，如 三）",
        "fronts": "前区 5 码（1~35），两位数字、逗号分隔、升序，如 05,08,21,28,33",
        "backs": "后区 2 码（1~12），两位数字、逗号分隔、升序，如 03,11",
        "sales": "当期销售额（元）",
        "poolmoney": "当期开奖后奖池资金（元）",
        "rules_era": "该期适用的规则时代：A=2007~2019-02-18 六奖级；B=2019-02-20~2026-01-31 九奖级；C=2026-02-02 起七奖级（现行）",
        "source": "数据来源标识，默认 sporttery.cn",
        "raw_json": "官方接口返回的该期原始 JSON（审计/离线重建用）",
        "fetched_at": "最近一次抓取入库时间（ISO 8601 带时区）",
    },
    "prizes": {
        "__table__": "大乐透奖级明细：每期每个官方奖级一行，只存基本投注单注奖金（不含追加与派奖）",
        "code": "期号（外键 -> draws.code，级联删除）",
        "tier": "该期规则时代下的官方奖级序号：A 1~6；B 1~9；C 1~7",
        "tier_label": "官方奖级名（一等奖…九等奖）",
        "num": "该奖级基本投注中奖注数",
        "money": "该奖级基本投注单注奖金（元；一/二等奖为浮动奖）",
        "money_raw": "奖金原文",
    },
    "prediction_log": {
        "__table__": "大乐透预测留档：模型/方案对下一期的预测与完整投注单，开奖后自动结算盈亏",
        "id": "记录ID（自增主键）",
        "target_issue": "被预测期号（保存时为下一期，如 26148）",
        "model": "模型 key（uniform/hot/omission/markov/bayes/rhythm/positional/logistic/ensemble）",
        "fronts": "模型 Top5 前区（两位数字、逗号分隔、升序）",
        "backs": "模型 Top2 后区（两位数字、逗号分隔、升序）",
        "budget": "投注预算（元；非追加为 2 的倍数，追加为 3 的倍数，2~2000）",
        "appended": "是否追加投注（每注 3 元，一、二等奖追加奖金为基本奖金 80%）：1是/0否",
        "tickets_json": "完整投注单 JSON 数组，每项 {\"fronts\":[2,7,...],\"backs\":[3,11]}",
        "created_at": "创建/最近覆盖时间（ISO 8601 带时区）",
        "source": "记录来源：auto=全模型自动留档；manual=用户保存的方案",
        "evaluated": "是否已按开奖结算：1已结算/0待结算",
        "result_json": "结算结果 JSON（中奖注数、奖级、奖金、盈亏），未结算为 NULL",
    },
    "backtest_cache": {
        "__table__": "大乐透回测结果缓存：单注回测与多注组合回测报告 JSON",
        "cache_key": "缓存键：dlt_backtest_v1；dlt_backtest_portfolio_v1:{budget}",
        "payload": "完整回测报告 JSON",
        "updated_at": "缓存写入时间（ISO 8601 带时区）",
    },
    "meta": {
        "__table__": "大乐透系统元信息（键值）：抓取与自动刷新状态",
        "name": "元信息键，如 last_check_at / last_check_result / last_update_fetch",
        "value": "文本值（ISO 时间或状态描述）",
    },
}