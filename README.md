# 概率实验室

本地运行的彩票数据与概率分析工具，覆盖 **福彩·双色球** 与 **体彩·大乐透** 两个独立板块，每个板块包含总览、智能选号、加注模拟、走势分析、算法回测、预测留档、规则玩法七个功能页。

> 仅用于数据统计与概率学习，不构成任何投注建议。

![概率实验室](docs/assets/screenshots/dlt_overview.png)

## 快速开始

环境要求：Python 3.10+；前端无需构建。

```bash
# 1. 安装依赖（仅数据抓取与 MySQL 存储需要）
python3 -m pip install -r requirements.txt

# 2. 复制配置（模板默认 SQLite，零配置直接可用）
cp config/db.example.json config/db.json

# 3. 首次初始化开奖数据（自动建库建表，需联网）
python3 scripts/fetch_ssq.py
python3 scripts/fetch_dlt.py

# 4. 启动 / 停止（后台常驻，默认 127.0.0.1:8765）
./bin/start.sh
./bin/stop.sh
```

启动后访问：

| 板块 | 地址 |
| --- | --- |
| 福彩 · 双色球 | http://127.0.0.1:8765/ |
| 体彩 · 大乐透 | http://127.0.0.1:8765/dlt.html |

也可以前台启动：`python3 server.py --port 8765`；指定端口用 `SSQ_PORT=9000 ./bin/start.sh`。使用 MySQL 时，把 `config/db.json` 的 `backend` 与 `dlt.backend` 改为 `"mysql"` 并填写 `mysql` 连接信息。

## 文档

| 文档 | 内容 |
| --- | --- |
| [docs/user-guide.md](docs/user-guide.md) | 系统说明：功能用法、界面截图、数据初始化、测试 |
| [docs/architecture.md](docs/architecture.md) | 总体技术方案与模块划分 |
| [docs/database-ssq.md](docs/database-ssq.md) | 双色球数据字典 |
| [docs/database-dlt.md](docs/database-dlt.md) | 大乐透数据字典 |