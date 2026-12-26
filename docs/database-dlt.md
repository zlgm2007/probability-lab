# 体彩 · 超级大乐透 数据字典

> 概率实验室 · 体彩大乐透板块。数据与双色球（`ssq` 库）**完全分开存放**，配置见 `config/db.json` 的 `dlt` 段（环境变量 `DLT_*` 可覆盖）。
>
> - 数据来源：中国体彩网官方接口 `https://webapi.sporttery.cn/gateway/lottery/getHistoryPageListV1.qry?gameNo=85&pageSize=100&pageNo=N`
> - 参考页面：<https://www.lottery.gov.cn/dlt/index.html> · <https://www.lottery.gov.cn/kj/kjlb.html?dlt>
> - 数据库：MySQL `dlt`（`dlt.db` 会拒绝 database 名为 `ssq` 的配置，防止误写）
> - 本地 SQLite 兜底：`data/dlt.db`（默认不使用，仅当 `dlt.backend = sqlite`）
> - 采集脚本：`scripts/fetch_dlt.py`（全量）/ `probability_lab/dlt/crawler.py`（增量更新，服务端每 30 分钟自动检查一次）

## 1. 数据总览（截至 2026-12-26）

| 项目 | 值 |
| --- | --- |
| 开奖期数 | 2,965 期（`07001` 2007-05-30 ~ `26147` 2026-12-23） |
| 奖级明细行数 | 21,017 行 |
| 原始 JSON 落盘 | `data/raw/dlt/page_001.json` ~ `page_030.json`（30 页 × 100 期） |
| 规则时代 A（6 奖级） | 1,800 期：`07001` ~ `19018`（2007-05-30 ~ 2019-02-18） |
| 规则时代 B（9 奖级） | 1,031 期：`19019` ~ `26013`（2019-02-20 ~ 2026-01-31） |
| 规则时代 C（现行 7 奖级） | 134 期：`26014` ~ `26147`（2026-02-02 ~ 2026-12-23） |
| 开奖日 | 每周一、周三、周六 |
| 单注金额 | 基本 ¥2；追加 ¥3（一、二等奖奖金 ×1.8） |
| 总组合数 | C(35,5) × C(12,2) = 21,425,712 |
| 任意奖概率 | 1,429,197 / 21,425,712 = 6.67%（约 1/15.0） |

## 2. 表结构

### 2.1 `draws` 开奖表

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `code` | VARCHAR(10) PK | 期号，5 位（如 `26147` = 2026 年第 147 期） |
| `issue_year` | INT | 年份（由期号前两位还原：`26` → 2026） |
| `seq` | INT | 年内序号 |
| `draw_date` | DATE | 开奖日期 |
| `week` | VARCHAR(2) | 星期（一/三/六） |
| `fronts` | VARCHAR(32) | 前区 5 个号码，升序逗号分隔，如 `02,17,18,23,32` |
| `backs` | VARCHAR(16) | 后区 2 个号码，升序逗号分隔，如 `05,12` |
| `sales` | DECIMAL(16,2) | 当期销售额（元） |
| `poolmoney` | DECIMAL(16,2) | 当期开奖后奖池余额（元）；≥ 8 亿时现行固定奖按高档次 |
| `rules_era` | CHAR(1) | 规则时代 `A` / `B` / `C`（按开奖日期自动划分） |
| `source` | VARCHAR(32) | 数据来源标识（`sporttery` / 手动） |
| `raw_json` | MEDIUMTEXT | 官网原始记录（调试/追溯用） |
| `fetched_at` | VARCHAR(40) | 入库时间（ISO8601，UTC+8） |

索引：`code`（主键）、`draw_date`。

### 2.2 `prizes` 奖级明细表

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `code` | VARCHAR(10) | 期号（联合主键） |
| `tier` | INT | 官网奖级序号（A 为 1~6；B 为 1~9；C 为 1~7） |
| `tier_label` | VARCHAR(64) | 官网奖级名称（如 `一等奖`、`一等奖(追加)`、`三等奖派奖` 等） |
| `num` | INT | 中奖注数（官网 `stakeCount`） |
| `money` | DECIMAL(16,2) | 单注奖金（元，官网 `stakeAmount` 解析） |
| `money_raw` | VARCHAR(64) | 官网原始字符串（如 `7,709,196`） |

主键：`(code, tier)`。

> 说明：官网在派奖期间会额外返回 `(追加)`、`派奖` 等行；结算仅取与规则时代对应的基础奖级行（label 必须等于 `一等奖`…`九等奖`），追加奖金由程序按"一、二等奖 × 80%"计算。

### 2.3 `prediction_log` 预测留档表（大乐透专用）

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `id` | INT PK AI | 记录 ID |
| `target_issue` | VARCHAR(10) | 目标期号（保存时为"下一期"） |
| `model` | VARCHAR(32) | 模型 key（9 个之一） |
| `fronts` | VARCHAR(32) | 模型首选前区 5 码（列表展示用） |
| `backs` | VARCHAR(16) | 模型首选后区 2 码 |
| `budget` | INT | 方案预算（元） |
| `appended` | TINYINT | 0 = 基本投注（¥2/注），1 = 追加投注（¥3/注） |
| `tickets_json` | MEDIUMTEXT | 完整投注单 JSON：`[{"fronts":[5],"backs":[2]}, ...]`（N 注） |
| `created_at` | VARCHAR(40) | 留档时间（ISO8601，UTC+8） |
| `source` | VARCHAR(16) | `manual`（智能选号保存） / `auto`（全模型自动） |
| `evaluated` | TINYINT | 0 = 待开奖；1 = 已结算 |
| `result_json` | MEDIUMTEXT | 结算结果：开奖号码、成本、奖金、盈亏、回报率、中奖注数、最高奖级、奖级分布 |

唯一约束：`(target_issue, model, budget, appended)` —— 同一期同一模型同一预算同一投注方式重复保存会**覆盖**旧记录。

结算口径：`_evaluate_saved()` 在每期开奖入库并重启/刷新后自动执行——逐注 `evaluate_condition` 得前区/后区命中数 → 按**开奖当期所属规则时代**（`rules_era`）映射奖级 → `tier_payout` 取当期官方单注奖金（一、二等奖取官网 `money`，缺失时用近 300 期均值兜底；固定奖按当期奖池档位）→ 追加投注一、二等奖 ×1.8 → 展示统一折算为现行 7 奖级。

### 2.4 `backtest_cache` 回测缓存表

| 字段 | 说明 |
| --- | --- |
| `cache_key` | `dlt_backtest_v1`（单注）；`dlt_backtest_portfolio_v1:{budget}`（组合，budget ∈ {4…400} 偶数） |
| `payload` | 回测结果 JSON（与 `reports/dlt_backtest*.json` 相同） |
| `updated_at` | 写入时间 |

缓存失效条件：`total_draws` 或 `eval_end` 与当前库不一致（即来了新开奖）时自动重算。

### 2.5 `meta` 元信息表

`key` / `value`：记录最近一次检查官网时间、结果、新增期数等，供总览页与刷新状态展示。

## 3. MySQL DDL（节选）

```sql
CREATE TABLE IF NOT EXISTS draws (
  code VARCHAR(10) PRIMARY KEY,
  issue_year INT NOT NULL,
  seq INT NOT NULL,
  draw_date DATE NOT NULL,
  week VARCHAR(2) NOT NULL,
  fronts VARCHAR(32) NOT NULL,
  backs VARCHAR(16) NOT NULL,
  sales DECIMAL(16,2) NULL,
  poolmoney DECIMAL(16,2) NULL,
  rules_era CHAR(1) NOT NULL DEFAULT 'C',
  source VARCHAR(32) NULL,
  raw_json MEDIUMTEXT NULL,
  fetched_at VARCHAR(40) NULL,
  KEY idx_draw_date (draw_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS prizes (
  code VARCHAR(10) NOT NULL,
  tier INT NOT NULL,
  tier_label VARCHAR(64) NULL,
  num INT NULL,
  money DECIMAL(16,2) NULL,
  money_raw VARCHAR(64) NULL,
  PRIMARY KEY (code, tier)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS prediction_log (
  id INT AUTO_INCREMENT PRIMARY KEY,
  target_issue VARCHAR(10) NOT NULL,
  model VARCHAR(32) NOT NULL,
  fronts VARCHAR(32) NOT NULL,
  backs VARCHAR(16) NOT NULL,
  budget INT NOT NULL DEFAULT 100,
  appended TINYINT NOT NULL DEFAULT 0,
  tickets_json MEDIUMTEXT NOT NULL,
  created_at VARCHAR(40) NOT NULL,
  source VARCHAR(16) NOT NULL DEFAULT 'manual',
  evaluated TINYINT NOT NULL DEFAULT 0,
  result_json MEDIUMTEXT NULL,
  UNIQUE KEY uq_dlt_pred (target_issue, model, budget, appended)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS backtest_cache (
  cache_key VARCHAR(80) PRIMARY KEY,
  payload MEDIUMTEXT NOT NULL,
  updated_at VARCHAR(40) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS meta (
  `key` VARCHAR(64) PRIMARY KEY,
  `value` MEDIUMTEXT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
```

## 4. 规则时代与奖级映射（`probability_lab/dlt/game.py`）

### 4.1 现行 C 时代（2026-02-02 起，7 奖级）

| 奖级 | 中奖条件（前区+后区） | 组合数 | 单注奖金 | 概率 |
| --- | --- | --- | --- | --- |
| 一等奖 | 5+2 | 1 | 浮动 | 1/21,425,712 |
| 二等奖 | 5+1 | 20 | 浮动 | 1/1,071,286 |
| 三等奖 | 5+0 / 4+2 | 195 | 5,000（奖池≥8亿 6,666） | 1/109,875 |
| 四等奖 | 4+1 | 3,000 | 300（380） | 1/7,142 |
| 五等奖 | 4+0 / 3+2 | 11,100 | 150（200） | 1/1,930 |
| 六等奖 | 3+1 / 2+2 | 127,600 | 15（18） | 1/168 |
| 七等奖 | 3+0 / 2+1 / 1+2 / 0+2 | 1,287,281 | 5（7） | 1/16.6 |
| 合计 | 任意奖级 | 1,429,197 | — | 6.67% |

### 4.2 历史时代（回测按当期时代结算，展示折算为现行 7 奖级）

- **B 时代（2019-02-20 ~ 2026-01-31，9 奖级）**：一 5+2、二 5+1 浮动；三 5+0 ¥10,000；四 4+2 ¥3,000；五 4+1 ¥300；六 3+2 ¥200；七 4+0 ¥100；八 3+1/2+2 ¥15；九 3+0/2+1/1+2/0+2 ¥5。
- **A 时代（2007-05-30 ~ 2019-02-18，6 奖级）**：一~六等奖，固定奖金额多轮调整。该时代固定奖/中奖率结构与现行差异过大，**回测中只做模型预热（前 1,800 期），不计入评估成绩**。

## 5. 数据采集与校验

1. `python scripts/fetch_dlt.py`：全量抓取 30 页 → 解析 → `dlt.draws` / `dlt.prizes` 入库 → 打印期号范围与时代分布。
2. `python scripts/fetch_dlt.py --check`：只比对最新期，不写入。
3. 自动更新：服务运行时 `dlt.refresher.RefreshManager` 每 30 分钟检查第 1 页，有新期则抓取并 `Service.reload()`（重算 9 个模型 + 结算到期留档）。
4. 校验：`tests/test_dlt.py` 的 `TestDatabaseIsolation` 断言期号唯一升序、前区 ∈ [1,35] 且 5 个不重复、后区 ∈ [1,12] 且 2 个不重复、时代边界（19018/19019/26013/26014）正确、MySQL 当前库为 `dlt` 且不含双色球表。