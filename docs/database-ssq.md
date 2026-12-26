# `ssq` 数据库表结构说明

「概率实验室」福彩双色球板块的全部持久化数据。业务代码通过 `probability_lab/ssq/db.py` 读写，同一套接口支持两种后端：

| 后端 | 库/文件 | 说明 |
|---|---|---|
| **MySQL（当前默认）** | `127.0.0.1:3306/ssq`（root，空密码） | 配置在 `config/db.json`；驱动 `pymysql` |
| SQLite（备用/回退） | `data/ssq.db` | 旧库保留作备份，`SSQ_DB_BACKEND=sqlite` 可切回 |

- 建表 DDL：`probability_lab/ssq/schema.py`（`SCHEMA`=SQLite，`MYSQL_DDL`=MySQL）
- 中文注释：`probability_lab/ssq/schema.py` 的 `COMMENT_MAP`，用 `python3 scripts/apply_db_comments.py` 同步到 MySQL（`SHOW FULL COLUMNS FROM draws` 可见）
- 当前数据量（2026-12-22）：`draws` 2104 期（2013001–2026146）、`prizes` 14728 行、`backtest_cache` 3 行、`meta` 5 行、`prediction_log` 0 行（交互测试完成后已清空，`AUTO_INCREMENT` 重置为 1）

## 表关系

```
draws (每期 1 行，主键 code)
  └──< prizes (每期 1~7 行，主键 code+type，外键→draws.code 级联删除)

prediction_log   独立留档：target_issue 指向“等待开奖的未来期号”，开奖后由 draws.code 匹配结算
backtest_cache   独立缓存：回测报告 JSON（按 cache_key 唯一）
meta             独立键值表：抓取/自动刷新状态等元信息
```

## 1. `draws` — 开奖记录

每期双色球开奖一行，数据源为中国福彩网官方接口。写入入口：`db.upsert_draws()`（爬虫 `crawler.apply_updates()` 调用）。

| 字段 | MySQL 类型 | SQLite 类型 | 约束 / 默认 | 说明 |
|---|---|---|---|---|
| `code` | `varchar(16)` | `TEXT` | **主键** | 期号，7 位 = 年份(4) + 当年序号(3)，如 `2026146`；字符串排序即时间顺序 |
| `issue_year` | `int` | `INTEGER` | NOT NULL | 年份，如 `2026`（= code 前 4 位） |
| `seq` | `int` | `INTEGER` | NOT NULL | 年内期数序号，如 `146`（= code 后 3 位） |
| `draw_date` | `varchar(16)` | `TEXT` | NOT NULL | 开奖日期 `YYYY-MM-DD`，如 `2026-12-20` |
| `week` | `varchar(16)` | `TEXT` | 可空 | 开奖星期（官网括号内的中文），如 `日` |
| `reds` | `varchar(32)` | `TEXT` | NOT NULL | 6 个红球，两位数字、逗号分隔、升序，如 `02,11,13,15,25,31` |
| `blue` | `int` | `INTEGER` | NOT NULL | 蓝球号码 `1~16` |
| `sales` | `bigint` | `INTEGER` | 可空 | 当期销售额（元），如 `409698840` |
| `poolmoney` | `bigint` | `INTEGER` | 可空 | 开奖后奖池资金（元）；`≥ 15 亿` 时下期触发“特别规定”（福运奖） |
| `content` | `longtext` | `TEXT` | 可空 | 官网开奖公告正文（如一等奖中出地区） |
| `source` | `varchar(64)` | `TEXT` | 默认 `'cwl.gov.cn'` | 数据来源标识（写入时不显式赋值，取默认值） |
| `raw_json` | `longtext` | `TEXT` | 可空 | 官网接口返回的该期原始 JSON，供审计/离线重建 |
| `fetched_at` | `varchar(40)` | `TEXT` | 可空 | 最近一次抓取入库时间，ISO 8601 带时区，如 `2026-12-21T20:57:38+08:00` |

索引：`idx_draws_date(draw_date)`；`idx_draws_year(issue_year, seq)`。

## 2. `prizes` — 奖级明细（每期每个奖级一行）

随 `draws` 一起从官网 `prizegrades` 解析写入（`db.upsert_draws()` 先删该期旧明细再插入）。每期通常 6 行（一~六等奖），触发/包含福运奖时还有 `type=7` 行。

| 字段 | MySQL 类型 | SQLite 类型 | 约束 / 默认 | 说明 |
|---|---|---|---|---|
| `code` | `varchar(16)` | `TEXT` | **联合主键**，外键→`draws.code` `ON DELETE CASCADE` | 期号 |
| `type` | `int` | `INTEGER` | **联合主键**，NOT NULL | 奖级：`1~6` = 一~六等奖，`7` = 特别规定“福运奖”（3 红 0 蓝，固定 ¥5） |
| `num` | `int` | `INTEGER` | 可空 | 该奖级中奖注数；官网未公布时为 NULL（如未触发的福运奖） |
| `money` | `bigint` | `INTEGER` | 可空 | 该奖级单注奖金（元），由官网 `typemoney` 取开头数字部分；一等奖/二等奖为浮动奖 |
| `money_raw` | `varchar(64)` | `TEXT` | 可空 | 奖金原文（如 `10000000`，或带括号说明的文本，如 `10000000元(含...)`） |

## 3. `prediction_log` — 预测留档

记录模型/方案对**下一期**的预测与投注单，开奖后自动结算。**一行 = 一条记录**，一条记录可包含 10 / 50 / 100 … 注完整预测数据（`tickets_json`）。

**写入方式（仅手动保存）**：用户在「智能选号」选择算法、生成投注方案后点击投注单上的「保存本期预测」，前端 `POST /api/predictions`（携带当前展示的完整投注单 `tickets`）→ `Service.save_prediction()` 把该算法 × 预算 × 特别规定的投注单写入一条记录。系统不再自动为 9 个模型留档；`source` 列保留用于兼容历史 `auto` 记录（如仍有旧数据），新写入的记录均为 `manual`。重复保存同一唯一键会覆盖原记录（注数随之更新）并重置结算状态。

**自动结算**：`Service._evaluate_saved()` 在启动/刷新重载时以及每次查询/导出/查看明细前执行；对 `evaluated=0` 且 `target_issue` 已在 `draws` 中的记录逐注 `game.evaluate_ticket()`，一等奖/二等奖用当期 `prizes` 实际单注奖金（缺失时回退历史均值）、固定奖用规则固定金额；写入 `evaluated=1` 与 `result_json`。

业务唯一键 **`(target_issue, model, budget, special)`**（索引 `idx_pred_issue_model_budget_special`）：同一目标期、同一模型、同一预算，标准规则与特别规定可分别留档。

| 字段 | MySQL 类型 | SQLite 类型 | 约束 / 默认 | 说明 |
|---|---|---|---|---|
| `id` | `int` | `INTEGER` | **主键**，自增 | 记录 ID |
| `target_issue` | `varchar(16)` | `TEXT` | NOT NULL | 被预测的期号（保存时为下一期，如 `2026147`） |
| `model` | `varchar(32)` | `TEXT` | NOT NULL | 模型 key：`uniform/hot/omission/markov/bayes/rhythm/positional/logistic/ensemble` |
| `reds` | `varchar(64)` | `TEXT` | NOT NULL | 模型 Top6 红球（两位、逗号分隔、升序），如 `02,07,11,18,25,31` |
| `blues` | `varchar(32)` | `TEXT` | NOT NULL | 模型 Top1 蓝球（字符串数字），如 `14` |
| `budget` | `int` | `INTEGER` | NOT NULL | 投注预算（元，2 的倍数，2~2000） |
| `special` | `tinyint` | `INTEGER` | 默认 `0` | 是否按特别规定（含福运奖）演算：`1` 是 / `0` 否 |
| `tickets_json` | `longtext` | `TEXT` | NOT NULL | 生成的完整投注单 JSON 数组：`[{"reds":[2,7,11,18,25,31],"blue":14}, …]`（`reds` 为 6 个整数、`blue` 为 1 个整数） |
| `created_at` | `varchar(40)` | `TEXT` | NOT NULL | 创建/最近覆盖时间，ISO 8601 带时区 |
| `source` | `varchar(16)` | `TEXT` | 默认 `'manual'` | 记录来源：`manual` = 用户保存的方案（当前唯一写入来源）；`auto` = 历史全模型自动留档（已停用，仅兼容旧数据） |
| `evaluated` | `tinyint` | `INTEGER` | 默认 `0` | 是否已按开奖结算：`1` 已结算 / `0` 待结算 |
| `result_json` | `longtext` | `TEXT` | 可空 | 结算结果 JSON（中奖注数、各奖级、奖金与回报等），未结算为 NULL |

唯一索引：`idx_pred_issue_model_budget_special(target_issue, model, budget, special)`（前缀 `target_issue` 同时服务按期号查询）；旧索引 `idx_pred_issue_model_budget` 已在启动迁移中自动删除。

`result_json` 结算结果字段：`draw{code,date,reds,blue}`、`cost`（2 元 × 注数）、`total_payout`、`profit`、`roi`、`winning_tickets`、`best_tier`、`best_tier_name`、`tier_counts{"奖级": 注数}`。

### 页面与接口

交互流程：**智能选号 > 选择算法 > 生成投注方案（投注单） > 保存本期预测 > 预测留档**。每次点击「生成投注方案」或「换一组号码」都会取新的随机种子，按**当前所选算法**的概率分布重新生成一组新号码（页面显示所用算法与本次生成组号 `#seed`）；保存时把当前展示的投注单原样写入留档。

- 页面：「智能选号」页投注单上的「保存本期预测」按钮写入当前方案；「最近预测留档」卡片可点击查看明细。「预测留档」页（`web/js/ssq/archive.js`）按目标期号 / 模型 / 结算状态 / 来源筛选，顶部 KPI 汇总（记录数、已结算投入、已结算奖金、累计盈亏与回报率）；表格一行一条记录（含 10/50/100 注），**点击任意一行**（或键盘回车）打开明细弹窗，展示这条记录的全部投注单（每注序号、6 红 + 1 蓝、金额 ¥2、奖级、奖金、是否中奖）与结算汇总；弹窗内可导出**本记录明细 CSV** 或**删除记录**；表格每行「操作」列有**删除**按钮（删除前弹出确认框展示期号/模型/注数，取消不删），页面右上角可导出**当前筛选的记录 CSV**。
- `GET /api/predictions?issue=&model=&evaluated=0|1&source=auto|manual&id=` → `{"items":[…], "summary":{total,settled,pending,cost,payout,profit,roi,winning_records,winning_tickets,tier_counts}}`（返回全部匹配记录，按期号倒序、同期限 id 倒序；查询前自动结算到期记录）。
- `GET /api/predictions/detail?id=记录ID` → 单条记录完整明细：`id,target_issue,model,model_name,budget,special,source,tickets_count,created_at,pick_reds,pick_blue,evaluated,result,won_tickets,won_payout,tickets[]`；`tickets[]` 每注含 `no,reds,blue,cost,tier,tier_name,prize,won,pending`。ID 非法 400，记录不存在 404。
- `GET /api/predictions/export?issue=&model=&evaluated=&source=&id=` → 记录级 CSV 附件（UTF-8 BOM + CRLF），24 列：记录ID、目标期号、模型key、模型名称、来源、预算(元)、注数、特别规定、预测红球、预测蓝球、留档时间、状态、开奖期号、开奖日期、开奖红球、开奖蓝球、中奖注数、最高奖级、奖金合计(元)、成本(元)、盈亏(元)、回报率(%)、奖级分布、投注明细。**一条记录一行**。
- `GET /api/predictions/tickets.csv?id=记录ID` → 明细级 CSV 附件（UTF-8 BOM + CRLF），15 列：记录ID、目标期号、算法模型、投注序号、红球1~6、蓝球、金额(元)、奖级、奖金(元)、是否中奖。**一条记录展开为 N 行（每注一行）**。
- `POST /api/predictions {model, budget, special, tickets?}` → 保存/覆盖一条手动留档。`tickets` 为当前方案投注单数组（每注 `{reds:[6 个 01–33 整数], blue:1–16}`），服务端校验注数 = 预算/2 且号码合法后**原样保存**；不传时按 `model/budget/special` 重新生成默认组合。返回 `record{id,target_issue,model_key,budget,special,source,tickets_count}`、`items`、`summary`。
- `DELETE /api/predictions?id=记录ID`（同时支持 `DELETE /api/predictions/{记录ID}`）→ 按 ID 删除该条留档记录（仅删 `prediction_log` 该行，其全部投注单与结算结果一并移除），返回 `{"ok": true, "id": 记录ID, "deleted": true}`；ID 非法 400，记录不存在 404。

## 4. `backtest_cache` — 回测结果缓存

回测很耗时，结果序列化后整包存这里，接口命中缓存直接返回；`refresh=1` 时重算并覆盖。

| 字段 | MySQL 类型 | SQLite 类型 | 约束 / 默认 | 说明 |
|---|---|---|---|---|
| `cache_key` | `varchar(128)` | `TEXT` | **主键** | 缓存键，见下方命名规则 |
| `payload` | `longtext` | `TEXT` | NOT NULL | 完整回测报告 JSON（与 `reports/*.json` 同构） |
| `updated_at` | `varchar(40)` | `TEXT` | NOT NULL | 写入时间，ISO 8601 带时区 |

**缓存键命名**

| 键 | 对应接口 / 内容 | 顶层字段（主要） |
|---|---|---|
| `backtest_v1` | `GET /api/backtest`：每期 1 注（2 元）滚动回测，9 模型 | `generated_at` `source` `eval_start` `eval_end` `eval_count`(1804) `warmup_draws`(300) `total_draws` `special` `avg_first` `avg_second` `baselines` `models[]` `weight_history` `final_weights` `elapsed_sec` |
| `backtest_portfolio_v1:{budget}:{special}` | `GET /api/backtest_portfolio?budget=…&special=…`：每期多注组合回测（如 `:100:0` = 预算 100 元/50 注/标准规则） | `generated_at` `kind` `source` `budget` `tickets_per_draw` `special` `seed` `eval_start` `eval_end` `eval_count` `warmup_draws` `avg_first` `avg_second` `theory{}` `models[]` `elapsed_sec` |

`models[]` 每项：单注版含 `key/name/family/color/n/red_avg_hits/red_z/blue_hit_rate/blue_z/any_prize_rate/tier_counts/payout_total/roi/ll_red/ll_blue/cum_roi_series…`；多注版另含 `tickets_per_draw/draw_hit_rate/avg_winning_tickets/payout_p10/payout_median/payout_p90/payout_max/profit_draw_rate/tier_draws…`。

## 5. `meta` — 系统元信息（键值）

| 字段 | MySQL 类型 | SQLite 类型 | 约束 / 默认 | 说明 |
|---|---|---|---|---|
| `name` | `varchar(64)` | `TEXT` | **主键** | 元信息键，见下表 |
| `value` | `text` | `TEXT` | 可空 | 文本值 |

| `name` | 含义 | 示例值 |
|---|---|---|
| `last_full_fetch` | 首次全量抓取完成时间 | `2026-12-21T19:22:44+08:00` |
| `last_update_fetch` | 最近一次检测到新开奖并写入的时间 | `2026-12-21T20:57:38+08:00` |
| `last_check_at` | 最近一次官网增量检查时间（是否有新期都会更新） | `2026-12-22T10:14:22+08:00` |
| `last_check_result` | 最近一次检查结果描述 | `已是最新` / `新增 1 期：2026146` / `检查失败：…` |
| `last_check_reason` | 最近一次检查的触发来源 | `startup`（启动自检）/ `scheduled`（定时）/ `manual`（页面「检查更新」/接口） |

## 后端差异与注意事项

- **SQL 写法以 SQLite 风格为准**：`?` 占位符、`ON CONFLICT(...) DO UPDATE SET x=excluded.x`；`db.MySQLConnection` 自动改写为 `%s` 与 `ON DUPLICATE KEY UPDATE`，业务层无需区分后端。
- **MySQL 事务**：连接 `autocommit=True`，读操作各自成事务（总能读到外部已提交的新数据）；`with conn:` 内显式 `BEGIN`，正常提交、异常回滚，与 `sqlite3` 的 `with conn:` 语义一致。连接被服务端断开（错误码 2006/2013）时自动重连并重试一次。
- **类型差异**：MySQL 用 `BIGINT` 存金额/销售额/奖池、`LONGTEXT` 存大 JSON；SQLite 统一为 `INTEGER`/`TEXT`。
- **SQLite 旧库迁移**：`db.init_db()` 会把旧列名 `meta.key`→`name`、`backtest_cache.key`→`cache_key` 并补 `prediction_log.special` 列；MySQL 无此历史包袱。
- **数据重建**：`python3 scripts/fetch_ssq.py --rebuild-db` 用 `data/raw/` 原始 JSON 重建；`scripts/migrate_to_mysql.py` 可把 SQLite 全量幂等迁到 MySQL 并校验行数+内容摘要。

## 常用查询

```sql
-- 最新一期与下一期参考（next_draw 由代码推算）
SELECT code, draw_date, week, reds, blue, sales, poolmoney FROM draws ORDER BY code DESC LIMIT 5;

-- 年度期数
SELECT issue_year, COUNT(*) AS n FROM draws GROUP BY issue_year ORDER BY issue_year;

-- 某期各奖级
SELECT type, num, money, money_raw FROM prizes WHERE code = '2026146' ORDER BY type;

-- 最近一次官网检查 / 更新
SELECT name, value FROM meta WHERE name LIKE 'last_%' ORDER BY name;

-- 查看已缓存回测
SELECT cache_key, LENGTH(payload) AS bytes, updated_at FROM backtest_cache;

-- 待结算的预测
SELECT id, target_issue, model, budget, created_at FROM prediction_log WHERE evaluated = 0 ORDER BY id DESC;

-- 清理全部回测缓存（下次访问自动重算）
DELETE FROM backtest_cache;
```
