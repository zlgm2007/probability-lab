# 概率实验室 · 多游戏扩展研发方案（体彩超级大乐透）

> 版本：v1.0 · 2026-12-26
> 范围：在既有「双色球 概率实验室」基础上，整体更名为「概率实验室」，拆分为 **福彩 · 双色球** 与 **体彩 · 大乐透** 两个独立板块；大乐透参照双色球能力完整实现，数据层完全隔离。

---

## 一、现状分析

改造前项目（单彩种版本，仅双色球）：

| 层 | 现状 |
| --- | --- |
| 后端服务 | `server.py` 单文件 `ThreadingHTTPServer`（端口 8765），仅提供双色球 `/api/*`；`bin/start.sh` / `bin/stop.sh` 启停，`logs/server.pid` |
| 双色球业务 | `probability_lab/ssq/`：`game` 规则、`schema`/`db`（MySQL `ssq` 库，SQLite 兜底）、`crawler`+`refresher` 自动抓取、`models`（9 个模型）、`portfolio`、`backtest`、`backtest_portfolio`、`engine*`（Service 层 mixin） |
| 前端 | `web/index.html` + `web/js/ssq/{core,main,overview,planner,curve,trends,backtest,archive,rules}.js` + `web/css/styles.css`，ECharts 本地 vendor，7 个标签页 |
| 数据文档 | `docs/database-ssq.md`；回测报告 `reports/*.json` |

**关键约束**：
1. 双色球前端 JS 大量硬编码 33/16、6+1、15 亿特别规定等业务常量；
2. 原 `config/db.json` 只有单一 `ssq` 数据源配置；
3. 双色球已稳定运行，**不能因扩展而回归**。

## 二、总体设计

### 2.1 设计原则

1. **数据隔离优先**：大乐透独立包 `probability_lab/dlt/`、独立 MySQL 库 `dlt`、独立留档表、独立回测缓存 key（`dlt_backtest_v1` / `dlt_backtest_portfolio_v1:{budget}`）、独立原始数据目录 `data/raw/dlt/`；`probability_lab/dlt/db.py` 检测到 database 名为 `ssq` 时直接拒绝连接。
2. **接口隔离**：双色球接口保持 `/api/*` 不变；大乐透全部挂在 `/api/dlt/*`。
3. **前端分页面而非同页改造**：新建 `web/dlt.html` + `web/js/dlt/*.js`，复用同一套 `styles.css` 与 ECharts；双色球页面仅改标题、品牌与加彩种切换菜单，风险最小。
4. **规则诚实**：所有概率、期望、回测结论按真实规则计算，明确告知"模型不改变摇奖概率"。

### 2.2 目录结构（新增部分；最新目录布局见 [user-guide.md](user-guide.md) 附录）

```
probability_lab/dlt/
  __init__.py
  game.py               规则数学：总组合数/奖级映射（A/B/C 三时代）/EV/模拟/下一期推算
  schema.py             SQLite SCHEMA + MySQL DDL + 字段注释映射
  db.py                 连接/建表/读写（复用 ssq.db 的方言适配与行工厂，配置读 config/db.json 的 dlt 段）
  crawler.py            体彩官网接口抓取（gameNo=85，分页 100 条/页）+ 增量更新
  refresher.py          自动刷新线程（1800s 间隔，独立线程名 dlt-refresh）
  models.py             9 个模型：uniform/hot/omission/markov/bayes/rhythm/positional/logistic/ensemble
  portfolio.py          组合优化：按模型概率加权采样 + 覆盖贪心（号码/对子/三组合）+ 后区对子轮转全覆盖
  backtest.py           单注滚动回测（9 模型 × 1 注）
  backtest_portfolio.py 每期 N 注组合回测（N ∈ 2..200）
  engine.py             Service（组合三个 mixin，管理模型拟合/概率输出）
  engine_common.py      常量、异常（路径统一来自 probability_lab/paths.py）
  engine_plan.py        智能选号方案、预算校验、蒙特卡洛、洞察文案、加注曲线
  engine_stats.py       总览、走势、规则要点
  engine_record.py      单注/组合回测缓存、预测留档 CRUD、事后结算（成本/奖金/盈亏/回报率）
scripts/fetch_dlt.py    全量抓取入库脚本（支持 --check）
web/dlt.html            大乐透页面（7 个标签页，与双色球一一对应）
web/js/dlt/{core,overview,planner,curve,trends,backtest,archive,rules,main}.js
tests/test_dlt.py       单元测试（规则/模型/组合/隔离/回测/留档/HTTP，39 项）
tests/e2e/e2e_dlt.cjs       Playwright E2E（大乐透全流程 + 双色球回归，42 项断言）
reports/dlt_backtest*.json
docs/database-dlt.md    大乐透数据字典
```

### 2.3 数据层设计

- MySQL `dlt` 库 5 张表：`draws`（2,965 期）、`prizes`（21,017 行）、`prediction_log`、`backtest_cache`、`meta`。
- 配置：`config/db.json` 新增 `dlt` 段（`backend: mysql`，`database: dlt`；SQLite 兜底路径 `data/dlt.db`），支持 `DLT_*` 环境变量覆盖。
- 规则时代按开奖日期划分为 A（6 奖级，2007-05-30 ~ 2019-02-18）/ B（9 奖级，2019-02-20 ~ 2026-01-31）/ C（现行 7 奖级，2026-02-02 起、奖池 8 亿分档）。
- 详见 `docs/database-dlt.md`。

### 2.4 业务与算法

| 模块 | 大乐透实现要点 |
| --- | --- |
| 总览 | 最新开奖（5 红 + 2 蓝）、奖池/8 亿档位提示、上期官方奖级明细、近 7 期、前区/后区频率对比（理论 14.29% / 16.67%）、遗漏 TOP、单注任意奖概率 6.67%、单注期望返还、66 注 / ¥132 后区对子全覆盖保底 |
| 智能选号 | 9 模型卡片 + 当前首选；预算校验（基本 2 元倍数、追加 3 元倍数，上限 2000）；「生成投注方案 / 换一组号码 / 换模型」都会取新随机种子重抽；"全部投注"一次用 9 个模型各生成一组并自动留档；投注单展开 / CSV 导出 / 保存本期预测；模型概率分布图（前区 35 + 后区 12）、方案诊断、覆盖进度条、自适应权重条 |
| 加注模拟 | 14 档预算曲线（基本 2~2000 元档位；追加 3~1800 元档位）：至少中一奖概率、盈利概率、期望返还/亏损；132 元（追加 198 元）后区对子全覆盖节点；关键预算表支持"按此预算选号"直达智能选号 |
| 走势分析 | 30/50/100/300/500/全历史窗口：前区/后区出现率、前区和值走势与分布（理论均值 90）、奇数/大号个数（理论 2.57）、三区比（01-12/13-24/25-35）、AC 值、连号率、遗漏地图（35+12 格，当前遗漏/窗口最大遗漏） |
| 算法回测 | 单注：每期 1 注 × 9 模型 × 1,165 期（19019~26147，预热 1,800 期），前区 Top5 / 后区 Top2 均中、z 值、p 值、log-loss 与均匀基线（9.730 / 3.584）、任意奖命中率、回报率、累计回报曲线、自适应权重演化；组合：每期 50 注(¥100) / 100 注(¥200)，每期用当期模型概率生成均衡覆盖票逐注结算，成绩单含每期中奖注数、至少中 1 注比例、盈利期占比、最大单期奖金、奖级构成堆叠图 |
| 预测留档 | 一条记录 = 一个方案（N 注）；筛选（期号/模型/结算状态/投注方式/来源）；KPI（记录数、累计投入、累计盈亏、累计回报率）；奖级分布标签；详情弹窗逐注展示命中数、奖级、奖金；按期盈亏汇总；CSV 导出（筛选结果总表 + 单记录投注明细，UTF-8 BOM + CRLF）；删除二次确认；开奖入库后自动结算 |
| 规则玩法 | 奖级表四档切换（现行·奖池<8 亿 / 现行·奖池≥8 亿 / 历史 9 奖级 / 历史 6 奖级）；基本规则速览卡；复式计算器（前区 5–18、后区 2–12）；胆拖计算器（前区胆 1–4、后区胆 0–1）；6 张玩法卡片；规则要点（投注方式/奖级设置/奖级沿革/概率与期望）；18+ 理性提醒 |

### 2.5 接口清单（`/api/dlt/*`）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/dlt/overview` | 总览（最新开奖、统计、概率、奖级表、频率/遗漏、刷新状态） |
| GET | `/api/dlt/models` | 9 个模型元信息 + 当前概率输出 |
| GET/POST | `/api/dlt/plan` | 生成方案（`model`、`budget`、`appended`、`seed`） |
| POST | `/api/dlt/plan_all` | 全部 9 模型各生成一组方案并保存留档 |
| GET | `/api/dlt/curve?model=&appended=` | 加注模拟 14 档曲线 |
| GET | `/api/dlt/trends?window=` | 走势分析 |
| GET | `/api/dlt/backtest` | 单注滚动回测（缓存） |
| GET | `/api/dlt/backtest_portfolio?budget=` | 每期 N 注组合回测（缓存；budget 为 2 的倍数、4~400） |
| GET | `/api/dlt/rules` | 规则要点与四张奖级表 |
| GET/POST/DELETE | `/api/dlt/predictions` | 留档列表（筛选）/ 保存 / 删除（`?id=` 或 `/predictions/<id>`） |
| GET | `/api/dlt/predictions/detail?id=` | 单条记录全部投注明细与逐注结算 |
| GET | `/api/dlt/predictions/export` | 筛选结果 CSV |
| GET | `/api/dlt/predictions/tickets.csv?id=` | 单条记录投注明细 CSV |
| GET/POST | `/api/dlt/refresh`、`/api/dlt/refresh/status` | 立即检查官网新开奖 / 状态 |

### 2.6 前端结构

- 顶栏：`品牌（概率实验室）→ 彩种切换（福彩·双色球 / 体彩·大乐透）→ 7 个业务标签 → 数据状态 → 检查更新`。
- 双色球 `web/index.html`：标题 `福彩 · 双色球 | 概率实验室`，品牌文字"概率实验室"，新增彩种切换菜单（当前激活"福彩 · 双色球"）。
- 大乐透 `web/dlt.html`：标题 `体彩 · 大乐透 | 概率实验室`，蓝色品牌标，彩种切换激活"体彩 · 大乐透"。
- 样式：`web/css/styles.css` 追加 `.game-switch` / `.game-link` / `.brand-mark.sport` 等规则，不改动既有双色球样式。

## 三、研发计划与工作项

| 编号 | 工作项 | 主要产出 | 状态 |
| --- | --- | --- | --- |
| W1 | 需求与现状分析、方案设计 | 本方案文档 | ✅ |
| W2 | 大乐透数据层：规则数学、schema、db、爬虫、采集脚本、全量入库 | `probability_lab/dlt/game.py`、`schema.py`、`db.py`、`crawler.py`、`scripts/fetch_dlt.py`；入库 2,965 期 / 21,017 奖级行 | ✅ |
| W3 | 规则引擎与奖级映射（A/B/C 三时代、8 亿分档、追加 1.8 倍）+ 单测 | `probability_lab/dlt/game.py` + `tests/test_dlt.py::TestGameRules` | ✅ |
| W4 | 9 个选号模型（适配 35/12 双区）与组合优化（对子轮转全覆盖 + 覆盖贪心） | `probability_lab/dlt/models.py`、`probability_lab/dlt/portfolio.py` | ✅ |
| W5 | 回测：单注 walk-forward + 每期 N 注组合回测；修复 A 时代纳入评估导致的 ROI 失真；均匀基线改真随机抽样 | `probability_lab/dlt/backtest.py`、`probability_lab/dlt/backtest_portfolio.py`；`reports/dlt_backtest*.json` 及缓存 | ✅ |
| W6 | Service 层：方案/曲线/总览/走势/规则/留档结算（mixin 组织），修复 `tier_payout` 需传完整 prizes_map 的缺陷 | `probability_lab/dlt/engine*.py` | ✅ |
| W7 | 服务路由：`/api/dlt/*` 接入 `server.py`（独立线程锁/刷新器，失败不影响双色球），启停脚本兼容 | `probability_lab/server.py`（根目录 `server.py` 为启动入口） | ✅ |
| W8 | 前端：标题更名"概率实验室"+ 彩种切换菜单；大乐透 7 页面（总览/智能选号/加注模拟/走势分析/算法回测/预测留档/规则玩法） | `web/index.html`、`web/dlt.html`、`web/js/dlt/*.js`、`web/css/styles.css` | ✅ |
| W9 | 测试：单元 39 项 + 接口/静态页 + 数据隔离 + 前端 E2E 42 项 + 双色球回归 | `tests/test_dlt.py`、`tests/e2e/e2e_dlt.cjs`、`tests/screenshots/` | ✅ |
| W10 | 文档：数据字典、研发方案与测试报告 | `docs/database-dlt.md`、本文件 | ✅ |

**实施顺序**：W1 → W2 → W3/W4 → W5 → W6 → W7 → W8（与 W9 交替）→ W9 → W10。

## 四、测试与验收

### 4.1 自动化测试

| 测试集 | 内容 | 结果 |
| --- | --- | --- |
| `tests/test_dlt.py`（39 项） | 组合数 21,425,712；三时代奖级映射穷举；追加 ×1.8；EV 为负且追加返还率更低；期末跨期推算；66 注全覆盖必中；9 模型概率归一化（前区和 5、后区和 2）；模型确定性；组合注数/唯一性/种子可复现；数据库隔离（库名 dlt、拒接 ssq、无 ssq 表、时代边界）；单注/组合回测报告（ROI 全负、z 在 ±3 内、理论命中率、保证赔付）；预算校验；132 元保底；留档保存/覆盖/明细/CSV/到期结算/删除；已知开奖 26147 一等奖奖金 = 官方 7,709,196 且追加 = ×1.8、0+2 = ¥5；HTTP 接口（GET/POST 校验错误 400、404、CSV、静态页、双色球 /api/overview 与 /api/rules 仍正常） | ✅ 39/39 通过（约 6s） |
| `tests/e2e/e2e_dlt.cjs`（42 项断言，Playwright + Chromium） | 大乐透：标题/品牌/双菜单/7 标签；总览 5 红 2 蓝、4 KPI、频率图（切换后区）；智能选号 9 模型、默认 50 注预览、切"近势热号"+20 元→10 注、追加自动调整预算为 3 的倍数、99 元 33 注、保存留档；加注模拟 10 行表 + 132 元保底；走势 35+12 遗漏格、6 KPI、切 30 期；回测单注 9 行、结论"没有显著跑赢随机"、组合 100 注(¥200) 渲染；留档列表/4 KPI/明细弹窗 33 注/删除确认；规则 7 奖级 8 行、历史 9 奖级 10 行、复式 6+2=¥12、7+3=63 注、胆拖 60 注；全流程 0 JS 报错。双色球：标题/品牌/菜单激活/跳转、6 个页签切换 0 报错 | ✅ 42/42 通过 |

### 4.2 回测结论摘要（评估区间 19019 ~ 26147，1,165 期，预热 1,800 期）

- **单注（每期 1 注 · ¥2）**：9 个模型前区 Top5 均中 0.690~0.746（随机基线 0.714，z −1.12~+1.47），后区 Top2 均中 0.315~0.348（基线 0.333，z −1.24~+0.97），任意奖命中率 6.01%~8.07%（理论 6.67%），回报率 **−63.0%~−83.5%**。无一模型在 Bonferroni 阈值（|z|>2.77）下显著跑赢随机。
- **每期 50 注（¥100）**：至少中 1 注比例 65.2%~83.7%（独立近似 82.2%），盈利期占比 1.3%~3.4%，回报率 **−68.0%~−76.0%**。
- **每期 100 注（¥200）**：至少中 1 注比例 90.7%~98.6%（独立近似 96.8%），盈利期占比 3.1%~3.9%，回报率 **−69.2%~−74.7%**。
- **每期 200 注（¥400，≥66 注覆盖全部后区对子）**：每期中奖比例 100%，盈利期占比 2.7%~5.2%，回报率 **−63.0%~−74.8%**（高回报来自偶发三等奖，不可持续）。
- **修复记录**：① 若将 A 时代（旧 6 奖级）纳入评估，会出现 ROI +100%~+300% 的失真，已将默认评估起点设为 B 时代首期 19019；② 均匀随机基线由"概率并列取最小 5 号"改为每期真随机抽样，z 值回归合理区间。

### 4.3 回归与兼容

- 双色球 `/api/*` 全部接口与 7 个页面保持原样，仅标题、品牌文字与新增彩种菜单变化；E2E 已覆盖双色球页面加载、6 页签切换、跳转大乐透。
- 服务启动日志显示：`双色球已就绪 … 大乐透已就绪：2965 期数据 … 存储 mysql（mysql://root@127.0.0.1:3306/dlt）`；`/dlt` 与 `/dlt/` 均重定向到 `/dlt.html`。
- 运行前提：使用带 `pymysql`/`requests` 的 Python（依赖见根目录 `requirements.txt`）。

## 五、风险提示与后续可选项

1. **规则时代数据**：A 时代（2007–2019）固定奖与追加比例多次调整，本项目以 2014–2019 档位为代表值且仅用于预热回测；B 时代 9 奖级与 C 时代 7 奖级已按官网数据逐一核对。
2. **自动刷新**：官网开奖一般在开奖当晚更新，服务每 30 分钟检查一次；若当日开奖后短时间未出现属正常，可点击「检查更新」手动触发。
3. **留档结算时点**：新开奖入库且 `Service.reload()` 时自动结算到期记录；`target_issue` 尚未开奖的记录保持"待开奖"。
4. **组合回测耗时**：每期 50/100/200 注首次计算约 10s / 30s / 100s，结果写入 `backtest_cache` 与 `reports/`，后续秒开；已预生成 50/100/200 三档缓存。
5. **后续可选**：① 双色球与大乐透共用 `<select>` 统一导航的"跨游戏总览"；② 大乐透派奖活动期（一~九等奖派奖）单独记录；③ 留档支持手动补录"自选号码"与"线下购彩实际金额"。