# 概率实验室

一个本地运行的彩票数据与概率分析工具，覆盖 **福彩·双色球** 与 **体彩·大乐透** 两个独立板块。两个彩种使用各自独立的数据存储（MySQL 库 `ssq` / `dlt`，或各自的 SQLite 文件），互不混淆；每个板块提供 **总览、智能选号、加注模拟、走势分析、算法回测、预测留档、规则玩法** 七个功能页。

> 仅用于数据统计与概率学习，不构成任何投注建议。

---

## 界面截图

### 福彩 · 双色球（`/`）

![双色球总览](docs/assets/screenshots/ssq_overview.png)

*总览：最新开奖号码、数据状态、下期开奖倒计时、近期开奖列表与核心概率指标。*

![双色球智能选号](docs/assets/screenshots/ssq_planner.png)

*智能选号：选择选号模型、输入预算，生成号码覆盖方案与投注组合。*

### 体彩 · 大乐透（`/dlt.html`）

![大乐透总览](docs/assets/screenshots/dlt_overview.png)

*总览：与双色球同构，展示大乐透最新开奖（前区 5 + 后区 2）、数据状态、下期开奖与统计指标。*

![大乐透智能选号 - 模型](docs/assets/screenshots/dlt_planner.png)

*智能选号（模型选择）：8 个策略模型（均匀随机、近势热号、遗漏回补、马尔可夫转移、贝叶斯收缩、定位分布、周期节奏、在线逻辑回归）+「自适应 Hedge 集成」，卡片展示当前首选号码。*

![大乐透智能选号 - 方案](docs/assets/screenshots/dlt_plan.png)

*智能选号（方案）：按预算生成互不相同的均衡覆盖组合，给出中奖概率、期望返还与净收益等蒙特卡洛估算。*

![大乐透智能选号 - 投注单](docs/assets/screenshots/dlt_tickets.png)

*智能选号（投注单）：逐注列出号码，可保存本期预测留档。*

![大乐透加注模拟](docs/assets/screenshots/dlt_curve.png)

*加注模拟：不同预算/注数下的覆盖与回报曲线，以及预算明细表。*

![大乐透走势分析](docs/assets/screenshots/dlt_trends.png)

*走势分析：前区/后区号码遗漏图（红球/蓝球）。*

![大乐透走势统计图](docs/assets/screenshots/dlt_trends_2.png)

*走势分析：和值、奇偶、大小等形态走势图。*

![大乐透算法回测](docs/assets/screenshots/dlt_backtest.png)

*算法回测：各模型在历史开奖上的命中率、回报率对比与单注/多注组合回测结论。*

![大乐透算法回测明细](docs/assets/screenshots/dlt_backtest_table.png)

*算法回测：逐模型回测明细表。*

![大乐透预测留档](docs/assets/screenshots/dlt_archive.png)

*预测留档：记录每次选号方案（模型、注数、成本），开奖后自动结算中奖与盈亏，可按期号/模型/状态筛选并导出 CSV。*

![大乐透规则玩法](docs/assets/screenshots/dlt_rules.png)

*规则玩法：大乐透开奖规则、奖级对照表与选号说明。*

---

## 功能一览

| 功能 | 说明 |
| --- | --- |
| 总览 | 最新开奖、下期开奖时间、数据更新状态、近期开奖、基础统计与概率指标 |
| 智能选号 | 8 个选号模型 + 自适应 Hedge 集成，按预算生成覆盖方案与投注单，可一键「全部投注」或「保存本期预测」 |
| 加注模拟 | 模拟不同预算/注数/追加投注下的覆盖与回报，给出预算明细与对比曲线 |
| 走势分析 | 号码分布、遗漏图（前区红/后区蓝）、和值/奇偶/大小等形态走势 |
| 算法回测 | 各模型历史回测（单注与多注组合），输出命中、回报率与结论，报告存放在 `reports/` |
| 预测留档 | 保存预测方案，开奖后自动结算中奖与盈亏，支持筛选、统计与 CSV 导出；双色球与大乐透分开存储 |
| 规则玩法 | 对应彩种的开奖规则、奖级与奖金说明 |

两个彩种页面通过顶栏的 **彩种切换**（福彩·双色球 / 体彩·大乐透）互相跳转；下方为二级功能导航（总览 … 规则玩法）。

---

## 快速开始

### 环境要求

- Python 3.10+
- Python 依赖：`requests`、`pymysql`（仅数据抓取与 MySQL 存储需要；Web 服务本身只用标准库）
  ```bash
  python3 -m pip install -r requirements.txt
  ```
- 数据库：默认可用 SQLite（零配置，单文件）；也可使用 MySQL 8.x（默认 `127.0.0.1:3306`，账号需有建库权限）
- 运行前端无需构建，静态文件 + 本地 ECharts 由 `server.py` 直接提供
- 仅跑测试时需要 Node.js + Playwright（见「测试」）

> 若系统 `python3` 未安装上述依赖（例如 macOS 自带的 python3），启动前把装有依赖的解释器放到 `PATH` 前面即可。

### 准备配置

本机配置 `config/db.json` 不入库，首次运行先从模板复制一份：

```bash
cp config/db.example.json config/db.json
```

- 模板默认 **SQLite**（零配置，直接可用）；
- 要用 MySQL：把 `backend` 与 `dlt.backend` 改为 `"mysql"`，并填写 `mysql` 连接信息（见下文「涉及项目与数据库初始化」）。

### 启动 / 停止服务

```bash
# 启动（后台常驻，默认 127.0.0.1:8765）
./bin/start.sh

# 指定端口 / 刷新间隔 / 关闭自动刷新
SSQ_PORT=8765 ./bin/start.sh --refresh-interval 1800
./bin/start.sh --no-refresh
./bin/start.sh --refresh-pages 3

# 停止
./bin/stop.sh
```

- `bin/start.sh` 会在后台启动根目录的 `server.py`，日志写入 `logs/server.log`，PID 写入 `logs/server.pid`；如果服务已在运行会直接返回。
- 环境变量：`SSQ_PORT`（端口，默认 `8765`）、`SSQ_HOST`（监听地址，默认 `127.0.0.1`）；其余参数原样传给 `server.py`（如 `--refresh-interval 1800`、`--no-refresh`、`--refresh-pages N`）。
- 也可以前台直接运行：`python3 server.py --port 8765`（等价写法：`python3 -m probability_lab --port 8765`）。
- 根目录 `server.py` 只是启动入口，服务实现位于 `probability_lab/server.py`。

### 访问地址

| 板块 | 地址 |
| --- | --- |
| 福彩 · 双色球 | http://127.0.0.1:8765/ |
| 体彩 · 大乐透 | http://127.0.0.1:8765/dlt.html （`/dlt`、`/dlt/` 会重定向到这里） |

接口：`/api/*` 为双色球，`/api/dlt/*` 为大乐透。

---

## 涉及项目与数据库初始化

### 1. 数据库配置（`config/db.json`）

数据库连接与后端选择集中在 `config/db.json`（本机文件，已被 `.gitignore` 忽略；模板见 `config/db.example.json`），两个彩种各自一段，互相独立：

```json
{
  "backend": "mysql",
  "mysql": { "host": "127.0.0.1", "port": 3306, "user": "root", "password": "", "database": "ssq" },
  "sqlite": { "path": "data/ssq.db" },
  "dlt": {
    "backend": "mysql",
    "mysql": { "database": "dlt" },
    "sqlite": { "path": "data/dlt.db" }
  }
}
```

- `sqlite.path` 可以写相对路径（按项目根目录解析），也可以写绝对路径。
- 双色球数据库：MySQL 库 `ssq`（表 `draws` / `prizes` / `prediction_log` / `backtest_cache` / `meta`），SQLite 兜底 `data/ssq.db`。
- 大乐透数据库：MySQL 库 `dlt`（同构的 5 张表），SQLite 兜底 `data/dlt.db`；`dlt` 段只写库名，连接信息继承自顶层 `mysql`/`sqlite`，且强制只接受库名 `dlt`（拒绝 `ssq`），避免两彩种数据写混。
- 环境变量优先于 `config/db.json`：
  - 双色球：`SSQ_DB_BACKEND=sqlite|mysql`、`SSQ_SQLITE_PATH`、`SSQ_MYSQL_HOST/PORT/USER/PASSWORD/DATABASE`（详见 `docs/database-ssq.md`）。
  - 大乐透：`DLT_DB_BACKEND=sqlite|mysql`、`DLT_SQLITE_PATH`、`DLT_MYSQL_HOST/PORT/USER/PASSWORD/DATABASE`。

### 2. 建库建表（自动）

无需手工执行 DDL：首次启动服务或首次运行抓取脚本时，会按 `config/db.json` 自动完成初始化。

- 双色球：`probability_lab/ssq/db.py` 连接 MySQL 时执行 `CREATE DATABASE IF NOT EXISTS ssq DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci`，并建表。
- 大乐透：`probability_lab/dlt/db.py` 同样自动 `CREATE DATABASE IF NOT EXISTS dlt …` 并建表（表结构定义在 `probability_lab/dlt/schema.py`）。

### 3. 初始化脚本（`scripts/`）

| 脚本 | 作用 | 常用命令 |
| --- | --- | --- |
| `scripts/fetch_ssq.py` | 抓取双色球开奖数据并入库（数据源：中彩网 `cwl.gov.cn`），自带本地缓存 `data/raw/` 与限速 | `python3 scripts/fetch_ssq.py`（全量，自 2013001 期起）<br>`python3 scripts/fetch_ssq.py --update`（增量）<br>`python3 scripts/fetch_ssq.py --rebuild-db`（用本地缓存离线重建库） |
| `scripts/fetch_dlt.py` | 抓取大乐透开奖数据并入库（数据源：体彩官网 `sporttery.cn` 历史开奖接口），约 30 页、慢速限速约 40 秒 | `python3 scripts/fetch_dlt.py`（全量）<br>`python3 scripts/fetch_dlt.py --check`（仅增量检查） |
| `scripts/migrate_to_mysql.py` | 把已有 `data/ssq.db` 中的双色球数据（draws / prizes / prediction_log / meta / backtest_cache）迁移到本地 MySQL，幂等并校验行数 | `python3 scripts/migrate_to_mysql.py --database ssq` |
| `scripts/apply_db_comments.py` | 把 `probability_lab/ssq/schema.py` 中的 `COMMENT_MAP` 同步为 MySQL 表/字段中文 COMMENT | `python3 scripts/apply_db_comments.py`（`--dry-run` 仅预览） |

> 全新环境的一次性初始化顺序：
> 1. `cp config/db.example.json config/db.json`；用 SQLite 可直接进入下一步，用 MySQL 则把 `backend` 与 `dlt.backend` 改为 `"mysql"` 并填好 `mysql` 账号密码（确保 MySQL 已启动）；
> 2. `python3 scripts/fetch_ssq.py`（自动建库建表并写入双色球数据）；
> 3. `python3 scripts/fetch_dlt.py`（自动建 `dlt` 库并写入大乐透数据）；
> 4. `./bin/start.sh`，打开 http://127.0.0.1:8765/ 。
>
> 也可以不改配置文件，直接用环境变量临时切换后端：`SSQ_DB_BACKEND=sqlite DLT_DB_BACKEND=sqlite ./bin/start.sh`。

当前数据规模（2026-12-26 快照）：双色球 2,106 期（最新 2026-12-24）；大乐透 2,965 期（07001 起，最新 2026-12-23），奖级明细 21,017 行。

### 4. 数据更新

- 服务默认每 1800 秒自动检查并刷新一次开奖数据（`--refresh-interval` 可调，`--no-refresh` 关闭）；页面右上角「检查更新」按钮可手动触发。
- 预测留档在开奖数据入库后会自动结算：找到目标期号的开奖结果后计算中奖注数、奖金、盈亏与回报率。

---

## 目录结构

```
probability-lab/
├── README.md                   本文件
├── LICENSE                     开源协议
├── requirements.txt            Python 依赖（requests、PyMySQL）
├── .editorconfig / .gitignore  编辑器约定与忽略规则
├── server.py                   启动入口（等价于 python3 -m probability_lab）
├── bin/
│   ├── start.sh                后台启动服务
│   └── stop.sh                 停止服务
├── config/
│   ├── db.example.json         数据库配置模板（入库）
│   └── db.json                 本机配置（不入库，从模板复制）
├── probability_lab/            Python 包（后端源码）
│   ├── __main__.py             python3 -m probability_lab 入口
│   ├── paths.py                项目路径统一入口（data / reports / logs / web）
│   ├── server.py               Web 服务（静态资源 + /api/* 双色球 + /api/dlt/* 大乐透）
│   ├── ssq/                    双色球业务模块（规则、数据层、模型、组合、回测、统计、留档）
│   │   └── resources/          运行期读取的规则文本 rules.json
│   └── dlt/                    大乐透业务模块（与 ssq 同构，独立库 dlt）
├── web/                        前端静态资源（无需构建）
│   ├── index.html              福彩·双色球页面
│   ├── dlt.html                体彩·大乐透页面
│   ├── css/styles.css          公共样式
│   ├── js/ssq/                 双色球前端脚本（core/overview/planner/curve/trends/backtest/archive/rules/main）
│   ├── js/dlt/                 大乐透前端脚本（同上结构）
│   └── vendor/echarts.min.js   本地 ECharts
├── scripts/                    运维与开发脚本
│   ├── fetch_ssq.py            抓取双色球开奖数据并入库
│   ├── fetch_dlt.py            抓取大乐透开奖数据并入库
│   ├── migrate_to_mysql.py     SQLite → MySQL 迁移
│   ├── apply_db_comments.py    同步 MySQL 表/字段中文注释
│   └── capture_screenshots.cjs 重新生成 README 截图
├── docs/                       技术方案与数据文档
│   ├── architecture.md         总体技术方案
│   ├── database-ssq.md         双色球数据字典
│   ├── database-dlt.md         大乐透数据字典
│   ├── references/             规则原文等参考资料（ssq_rules_source.txt）
│   └── assets/screenshots/     README 引用的界面截图
├── tests/
│   ├── test_dlt.py             大乐透单元测试 + 数据隔离 + HTTP 接口测试
│   ├── e2e/e2e_dlt.cjs         前端 E2E（Playwright）
│   ├── e2e/verify_nav.cjs      导航多视口校验
│   └── screenshots/            测试临时截图（不入库）
├── data/                       运行期数据（不入库，保留 .gitkeep）
│   ├── raw/                    抓取缓存（支持离线重建；大乐透在 raw/dlt/）
│   └── ssq.db / dlt.db         SQLite 库
├── reports/                    算法回测报告（运行期生成，不入库）
└── logs/                       服务日志（server.log / server.pid，不入库）
```

---

## 测试

```bash
# 大乐透单元测试（39 项，约 6 秒）
python3 -m unittest tests.test_dlt -v
# 或自动发现：python3 -m unittest discover -s tests -p "test_*.py" -v

# 前端 E2E（大乐透，42 项断言；需本机有 playwright）
NODE_PATH=~/.npm/_npx/e41f203b7505f1fb/node_modules node tests/e2e/e2e_dlt.cjs

# 导航多视口校验（7 个按钮在各视口均可见、居左对齐）
NODE_PATH=~/.npm/_npx/e41f203b7505f1fb/node_modules node tests/e2e/verify_nav.cjs

# 重新生成本 README 的截图（输出到 docs/assets/screenshots/）
NODE_PATH=~/.npm/_npx/e41f203b7505f1fb/node_modules node scripts/capture_screenshots.cjs
```

E2E 前请先启动服务（默认 `http://127.0.0.1:8765`，可用环境变量 `BASE_URL` 指定其它地址）。单元测试里的回测报告用例依赖 `reports/*.json`（首次访问对应接口时生成），缺失时会自动跳过。

---

## 文档索引（`docs/`）

技术方案、研发计划、数据字典等均放在 `docs/`：

| 文档 | 内容 |
| --- | --- |
| [docs/architecture.md](docs/architecture.md) | 总体技术方案：多彩种架构、`probability_lab/ssq/` 与 `probability_lab/dlt/` 模块划分、接口设计、大乐透研发计划与工作项（W1–W10）、测试与回测报告、风险与对策 |
| [docs/database-dlt.md](docs/database-dlt.md) | 大乐透数据字典：`dlt` 库表结构、字段含义、奖级说明、数据来源与抓取策略 |
| [docs/database-ssq.md](docs/database-ssq.md) | 双色球表结构说明、后端切换方式与数据迁移说明 |
| `docs/assets/screenshots/` | 本文档引用的界面截图 |