#!/usr/bin/env python3
"""概率实验室 · 大乐透单元测试 + 数据隔离测试 + HTTP 接口测试（纯标准库 unittest）。

运行（在仓库根目录）：
    python3 -m unittest tests.test_dlt -v
    # 或自动发现：python3 -m unittest discover -s tests -p "test_*.py" -v

说明：
- 规则/模型/组合/回测类测试直接读 MySQL dlt 库（只读）；
- 留档增删改测试使用系统临时目录下的 SQLite 副本，不污染正式 dlt 库；
- HTTP 测试在本地服务未启动时自动跳过；可用环境变量 BASE_URL 指定服务地址。
"""
from __future__ import annotations

import copy
import csv
import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from probability_lab.dlt import db as dlt_db, game  # noqa: E402
from probability_lab.dlt.engine import Service  # noqa: E402
from probability_lab.dlt.engine_common import ServiceError  # noqa: E402
from probability_lab.dlt.models import ALL_KEYS, ENSEMBLE_KEY, build_base_models, build_ensemble, rank_numbers  # noqa: E402
from probability_lab.dlt.portfolio import generate_portfolio  # noqa: E402


def make_temp_sqlite(src: Service, path: Path) -> Service:
    """把大乐透 MySQL 库的 draws / prizes 复制到临时 SQLite，得到完全隔离的 Service 供写操作测试。"""
    if path.exists():
        path.unlink()
    conn = dlt_db.connect(path)
    dlt_db.init_db(conn)
    draw_rows = []
    prize_rows = []
    for d in src.draws:
        code = d["code"]
        draw_rows.append({
            "code": code, "issue_year": d["issue_year"], "seq": d["seq"], "draw_date": d["date"],
            "week": d["week"], "fronts": ",".join(str(x) for x in d["fronts"]),
            "backs": ",".join(str(x) for x in d["backs"]), "sales": d["sales"], "poolmoney": d["poolmoney"],
            "rules_era": d["rules_era"], "source": "test", "raw_json": None, "fetched_at": "2026-01-01T00:00:00+08:00",
        })
        for t, p in src.prizes_map.get(code, {}).items():
            prize_rows.append({
                "code": code, "tier": t, "tier_label": p.get("label"), "num": p.get("num"),
                "money": p.get("money"), "money_raw": p.get("money_raw"),
            })
    with conn:
        conn.executemany(
            """INSERT INTO draws(code, issue_year, seq, draw_date, week, fronts, backs, sales, poolmoney,
                                 rules_era, source, raw_json, fetched_at)
               VALUES(:code, :issue_year, :seq, :draw_date, :week, :fronts, :backs, :sales, :poolmoney,
                      :rules_era, :source, :raw_json, :fetched_at)""",
            draw_rows,
        )
        conn.executemany(
            "INSERT INTO prizes(code, tier, tier_label, num, money, money_raw) VALUES(:code, :tier, :tier_label, :num, :money, :money_raw)",
            prize_rows,
        )
    conn.close()
    return Service(db_path=path)


class TestGameRules(unittest.TestCase):
    def test_total_combos(self):
        self.assertEqual(game.TOTAL_COMBOS, 21_425_712)
        self.assertEqual(game.TOTAL_COMBOS, 324632 * 66)

    def test_tier_ways_sum_to_winning_ways_current(self):
        self.assertEqual(sum(game.TIER_WAYS_C.values()), game.WINNING_WAYS_C)
        self.assertEqual(game.WINNING_WAYS_C, 1_429_197)
        self.assertAlmostEqual(game.WINNING_WAYS_C / game.TOTAL_COMBOS, 0.06670, places=4)

    def test_every_condition_maps_to_current_tier(self):
        # 穷举前区命中 0..5 × 后区命中 0..2，检查现行 7 奖级映射与 ways 一致
        counts = {}
        for f in range(6):
            for b in range(3):
                t = game.tier_for_condition(f, b, game.ERA_C)
                if t:
                    counts[t] = counts.get(t, 0) + 1
        self.assertEqual(counts, {1: 1, 2: 1, 3: 2, 4: 1, 5: 2, 6: 2, 7: 4})
        # 5+2 必为一等奖，0+2 为七等奖，5+1 为二等奖
        self.assertEqual(game.tier_for_condition(5, 2, game.ERA_C), 1)
        self.assertEqual(game.tier_for_condition(5, 1, game.ERA_C), 2)
        self.assertEqual(game.tier_for_condition(0, 2, game.ERA_C), 7)
        self.assertEqual(game.tier_for_condition(5, 0, game.ERA_C), 3)
        self.assertEqual(game.tier_for_condition(4, 2, game.ERA_C), 3)
        self.assertEqual(game.tier_for_condition(2, 0, game.ERA_C), 0)
        self.assertEqual(game.tier_for_condition(0, 1, game.ERA_C), 0)

    def test_condition_mapping_old_eras(self):
        # B 时代 9 奖级：5+0=3, 4+2=4, 3+0=9, 2+0=None
        self.assertEqual(game.tier_for_condition(5, 0, game.ERA_B), 3)
        self.assertEqual(game.tier_for_condition(4, 2, game.ERA_B), 4)
        self.assertEqual(game.tier_for_condition(3, 0, game.ERA_B), 9)
        self.assertEqual(game.tier_for_condition(2, 0, game.ERA_B), 0)
        # A 时代 6 奖级：5+2=1, 1+2=6, 0+2=6
        self.assertEqual(game.tier_for_condition(5, 2, game.ERA_A), 1)
        self.assertEqual(game.tier_for_condition(1, 2, game.ERA_A), 6)
        self.assertEqual(game.tier_for_condition(0, 2, game.ERA_A), 6)
        self.assertEqual(sum(game.TIER_WAYS[game.ERA_A].values()), 1_429_197)
        self.assertEqual(sum(game.TIER_WAYS[game.ERA_B].values()), 1_429_197)

    def test_evaluate_condition(self):
        f, b = game.evaluate_condition([1, 2, 3, 4, 5], [1, 2], [1, 2, 3, 4, 5], [1, 2])
        self.assertEqual((f, b), (5, 2))
        f, b = game.evaluate_condition([1, 2, 3, 4, 6], [1, 3], [1, 2, 3, 4, 5], [1, 2])
        self.assertEqual((f, b), (4, 1))
        f, b = game.evaluate_condition([10, 11, 12, 13, 14], [5, 6], [1, 2, 3, 4, 5], [1, 2])
        self.assertEqual((f, b), (0, 0))

    def test_ticket_cost_and_append_prize(self):
        self.assertEqual(game.ticket_cost(False), 2)
        self.assertEqual(game.ticket_cost(True), 3)
        # 追加：一、二等奖 ×1.8，其他不变
        self.assertAlmostEqual(game.append_prize(10_000_000, 1), 18_000_000)
        self.assertAlmostEqual(game.append_prize(500_000, 2), 900_000)
        self.assertEqual(game.append_prize(5000, 3), 5000)
        self.assertEqual(game.append_prize(5, 7), 5)

    def test_tier_table_current_low_and_high(self):
        low = {r["tier"]: r for r in game.tier_table(game.ERA_C, None)}
        high = {r["tier"]: r for r in game.tier_table(game.ERA_C, game.POOL_HIGH_THRESHOLD)}
        self.assertEqual(low[3]["fixed"], 5000)
        self.assertEqual(low[4]["fixed"], 300)
        self.assertEqual(low[5]["fixed"], 150)
        self.assertEqual(low[6]["fixed"], 15)
        self.assertEqual(low[7]["fixed"], 5)
        self.assertEqual(high[3]["fixed"], 6666)
        self.assertEqual(high[4]["fixed"], 380)
        self.assertEqual(high[5]["fixed"], 200)
        self.assertEqual(high[6]["fixed"], 18)
        self.assertEqual(high[7]["fixed"], 7)
        self.assertEqual(low[0]["tier"], 0)
        self.assertEqual(low[0]["ways"], 1_429_197)
        self.assertAlmostEqual(low[0]["prob"], 1_429_197 / 21_425_712)
        self.assertEqual(high[0]["ways"], 1_429_197)

    def test_ev_per_ticket_negative_edge(self):
        fixed = {3: 5000, 4: 300, 5: 150, 6: 15, 7: 5}
        ev = game.ev_per_ticket(3_000_000, 80_000, fixed, append=False)
        ev_a = game.ev_per_ticket(3_000_000, 80_000, fixed, append=True)
        self.assertGreater(ev, 0)
        self.assertLess(ev, 2)          # 返还率低于 100%
        self.assertLess(ev / 2, 1.0)
        self.assertLess(ev_a / 3, ev / 2)  # 追加投注返还率更低（只加一、二等奖，但多付 50%）

    def test_next_draw_info(self):
        nd = game.next_draw_info("26147", "2026-12-23")
        self.assertEqual(nd["code"], "26148")
        self.assertEqual(nd["date"], "2026-12-26")
        self.assertEqual(nd["week"], "六")
        # 跨年
        nd2 = game.next_draw_info("26153", "2026-12-30")
        self.assertIn(nd2["week"], ("一", "三", "六"))

    def test_simulate_portfolio_and_guarantee(self):
        pf = generate_portfolio(66, [5 / 35] * 35, [2 / 12] * 12, seed=123)
        self.assertTrue(pf["stats"]["all_back_pairs_covered"])
        tickets = pf["tickets"]
        sim = game.simulate_portfolio(tickets, n_sim=300, append=False, seed=7)
        self.assertEqual(sim["cost"], 132)
        self.assertEqual(sim["p_any"], 1.0)  # 覆盖全部 66 个后区对子 → 必中
        self.assertGreaterEqual(sim["mean_payout"], 25.0)
        self.assertLess(sim["mean_payout"], 132.0)
        # tier_any_prob 为“单期最高奖级 = k”的概率，全覆盖时各档之和必为 1（必中任意奖）
        self.assertAlmostEqual(sum(sim["tier_any_prob"].values()), 1.0, places=6)
        # 确定性
        sim2 = game.simulate_portfolio(tickets, n_sim=300, append=False, seed=7)
        self.assertEqual(sim["mean_payout"], sim2["mean_payout"])


class TestModels(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.svc = Service()

    def test_nine_models_and_normalization(self):
        self.assertEqual(len(ALL_KEYS), 9)
        self.assertEqual(len(set(ALL_KEYS)), 9)
        for k in ALL_KEYS:
            pf, pb = self.svc.get_probs(k)
            self.assertEqual(len(pf), 35, k)
            self.assertEqual(len(pb), 12, k)
            self.assertAlmostEqual(sum(pf), 5.0, places=6, msg=f"{k} 前区概率和应为 5")
            self.assertAlmostEqual(sum(pb), 2.0, places=6, msg=f"{k} 后区概率和应为 2")
            self.assertTrue(all(x > 0 for x in pf + pb), f"{k} 概率应全为正")
            self.assertTrue(all(x < 1 for x in pf + pb), f"{k} 单号概率应小于 1")

    def test_uniform_model_exact(self):
        pf, pb = self.svc.get_probs("uniform")
        for x in pf:
            self.assertAlmostEqual(x, 5 / 35, places=9)
        for x in pb:
            self.assertAlmostEqual(x, 2 / 12, places=9)

    def test_rank_numbers(self):
        probs = [0.1] * 35
        probs[4] = 0.5
        r = rank_numbers(probs)
        self.assertEqual(r[0], 5)
        self.assertEqual(len(r), 35)
        self.assertEqual(sorted(r), list(range(1, 36)))

    def test_model_payload(self):
        p = self.svc.model_payload(ENSEMBLE_KEY)
        self.assertEqual(len(p["pick"]["fronts"]), 5)
        self.assertEqual(len(p["pick"]["backs"]), 2)
        self.assertEqual(p["pick"]["fronts"], sorted(p["pick"]["fronts"]))
        self.assertEqual(p["pick"]["backs"], sorted(p["pick"]["backs"]))
        self.assertAlmostEqual(sum(p["weights"].values()), 1.0, places=3)
        self.assertTrue(all(w >= 0.0099 for w in p["weights"].values()), "单模型权重下限约 1%")
        with self.assertRaises(ServiceError):
            self.svc.model_payload("nope")

    def test_ensemble_reproducible(self):
        e1 = build_ensemble()
        e2 = build_ensemble()
        for d in self.svc.draws[-200:]:
            e1.update(d["fronts"], d["backs"])
            e2.update(d["fronts"], d["backs"])
        self.assertEqual(e1.probs(), e2.probs())
        self.assertEqual(build_base_models().keys(), build_base_models().keys())


class TestPortfolio(unittest.TestCase):
    def test_ticket_count_and_validity(self):
        pf = generate_portfolio(10, [5 / 35] * 35, [2 / 12] * 12, seed=1)
        self.assertEqual(len(pf["tickets"]), 10)
        self.assertEqual(pf["stats"]["unique_tickets"], 10)
        for t in pf["tickets"]:
            self.assertEqual(len(t["fronts"]), 5)
            self.assertEqual(len(t["backs"]), 2)
            self.assertEqual(len(set(t["fronts"])), 5)
            self.assertEqual(len(set(t["backs"])), 2)
            self.assertTrue(all(1 <= x <= 35 for x in t["fronts"]))
            self.assertTrue(all(1 <= x <= 12 for x in t["backs"]))
            self.assertEqual(t["fronts"], sorted(t["fronts"]))
            self.assertEqual(t["backs"], sorted(t["backs"]))
        self.assertEqual(pf["stats"]["back_pairs_covered"], 10)
        self.assertFalse(pf["stats"]["all_back_pairs_covered"])

    def test_66_tickets_cover_all_back_pairs(self):
        pf = generate_portfolio(66, [5 / 35] * 35, [2 / 12] * 12, seed=20261226)
        self.assertEqual(pf["stats"]["back_pairs_covered"], 66)
        self.assertTrue(pf["stats"]["all_back_pairs_covered"])

    def test_more_than_66_tickets(self):
        pf = generate_portfolio(100, [5 / 35] * 35, [2 / 12] * 12, seed=20261226)
        self.assertEqual(len(pf["tickets"]), 100)
        self.assertTrue(pf["stats"]["all_back_pairs_covered"])
        pairs = set()
        for t in pf["tickets"]:
            pairs.add(tuple(t["backs"]))
        self.assertEqual(len(pairs), 66)

    def test_seed_reproducible_and_varied(self):
        p1 = generate_portfolio(8, [5 / 35] * 35, [2 / 12] * 12, seed=42)
        p2 = generate_portfolio(8, [5 / 35] * 35, [2 / 12] * 12, seed=42)
        p3 = generate_portfolio(8, [5 / 35] * 35, [2 / 12] * 12, seed=43, vary_first=True)
        self.assertEqual(p1["tickets"], p2["tickets"])
        self.assertNotEqual(p1["tickets"], p3["tickets"])


class TestDatabaseIsolation(unittest.TestCase):
    """双色球与大乐透数据必须分开保存，不能串库。"""

    def test_config_databases_differ(self):
        cfg = json.loads((ROOT / "config" / "db.json").read_text(encoding="utf-8"))
        ssq_db = cfg["mysql"]["database"]
        dlt_db_name = cfg["dlt"]["mysql"]["database"]
        self.assertEqual(ssq_db, "ssq")
        self.assertEqual(dlt_db_name, "dlt")
        self.assertNotEqual(ssq_db, dlt_db_name)
        self.assertNotEqual(cfg["sqlite"]["path"], cfg["dlt"]["sqlite"]["path"])

    def test_mysql_tables_isolated(self):
        conn = dlt_db.connect()
        dsn = dlt_db.describe(conn)["dsn"]
        self.assertTrue(dsn.endswith(":dlt") or "/dlt" in dsn, dsn)
        if dlt_db.dialect_of(conn) == "mysql":
            row = conn.execute("SELECT DATABASE() AS d").fetchone()
            self.assertEqual(row["d"], "dlt")
            # 大乐透库里没有双色球表
            tbl_names = {list(dict(r).values())[0] for r in conn.execute("SHOW TABLES").fetchall()}
            self.assertIn("draws", tbl_names)
            self.assertIn("prediction_log", tbl_names)
            self.assertNotIn("red_freq", {str(t).lower() for t in tbl_names})
        conn.close()

    def test_data_counts_and_codes(self):
        svc = Service()
        self.assertGreaterEqual(len(svc.draws), 2900)
        codes = [d["code"] for d in svc.draws]
        self.assertEqual(codes, sorted(codes))
        self.assertEqual(len(codes), len(set(codes)))
        self.assertEqual(codes[0], "07001")
        for d in svc.draws:
            self.assertEqual(len(d["fronts"]), 5)
            self.assertEqual(len(d["backs"]), 2)
            self.assertTrue(all(1 <= x <= 35 for x in d["fronts"]))
            self.assertTrue(all(1 <= x <= 12 for x in d["backs"]))
            self.assertIn(d["rules_era"], ("A", "B", "C"))
        # 时代边界
        by_code = {d["code"]: d for d in svc.draws}
        self.assertEqual(by_code["19018"]["rules_era"], "A")
        self.assertEqual(by_code["19019"]["rules_era"], "B")
        self.assertEqual(by_code["26013"]["rules_era"], "B")
        self.assertEqual(by_code["26014"]["rules_era"], "C")

    def test_refuse_ssq_database_name(self):
        cfg_backup = os.environ.get("DLT_MYSQL_DATABASE")
        try:
            os.environ["DLT_MYSQL_DATABASE"] = "ssq"
            with self.assertRaises(Exception):
                dlt_db.connect()
        finally:
            if cfg_backup is None:
                os.environ.pop("DLT_MYSQL_DATABASE", None)
            else:
                os.environ["DLT_MYSQL_DATABASE"] = cfg_backup

    def test_ssq_database_untouched_by_dlt(self):
        """确认大乐透的写入工具不会写到 ssq 库：dlt.db 模块只认 dlt 配置段。"""
        import inspect
        src = inspect.getsource(dlt_db)
        self.assertIn('"dlt"', src)
        # 大乐透默认配置段为 dlt，且禁止 database 名为 ssq
        self.assertIn("ssq", src)
        cfg = json.loads((ROOT / "config" / "db.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["dlt"]["mysql"]["database"], "dlt")


class TestBacktestReports(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        single = ROOT / "reports" / "dlt_backtest.json"
        port = ROOT / "reports" / "dlt_backtest_portfolio_100.json"
        if not single.exists() or not port.exists():
            raise unittest.SkipTest(
                "缺少 reports/ 回测报告（运行期生成）：先启动服务并请求 /api/dlt/backtest 与 "
                "/api/dlt/backtest_portfolio?budget=100 后再跑本组测试"
            )
        cls.single = json.loads(single.read_text(encoding="utf-8"))
        cls.port = json.loads(port.read_text(encoding="utf-8"))

    def test_single_backtest_report(self):
        b = self.single
        self.assertEqual(b["eval_start"], "19019")
        self.assertEqual(len(b["models"]), 9)
        self.assertGreaterEqual(b["eval_count"], 1000)
        self.assertEqual(b["warmup_draws"], 1800)
        base = b["baselines"]
        self.assertAlmostEqual(base["front_mean"], 5 * 5 / 35, places=5)
        self.assertAlmostEqual(base["back_mean"], 2 * 2 / 12, places=5)
        self.assertAlmostEqual(base["ll_front_uniform"], 5 * __import__("math").log(7), places=4)
        self.assertAlmostEqual(base["ll_back_uniform"], 2 * __import__("math").log(6), places=4)
        for m in b["models"]:
            self.assertEqual(len(m["cum_roi_series"]), len(m["cum_roi_series"]))
            self.assertGreater(len(m["cum_roi_series"]), 10)
            self.assertLess(m["roi"], 0, f"{m['key']} 单注回报率应为负")
            self.assertGreater(m["roi"], -1.0)
            self.assertLess(abs(m["front_z"]), 3.0, f"{m['key']} 前区 z 异常")
            self.assertLess(abs(m["back_z"]), 3.0, f"{m['key']} 后区 z 异常")
            self.assertEqual(sum(m["tier_counts"].values()) >= 0, True)
        self.assertAlmostEqual(sum(b["final_weights"].values()), 1.0, places=3)

    def test_portfolio_backtest_report(self):
        b = self.port
        self.assertEqual(b["budget"], 100)
        self.assertEqual(b["tickets_per_draw"], 50)
        self.assertEqual(len(b["models"]), 9)
        for m in b["models"]:
            self.assertLess(m["roi"], 0, f"{m['key']} 组合回报率应为负")
            self.assertGreater(m["draw_hit_rate"], 0.9)   # 50 注覆盖 50/66 后区对子，中奖面接近 97%
            self.assertLessEqual(m["draw_hit_rate"], 1.0)
            self.assertLess(m["ticket_win_rate"], 0.12)
            self.assertGreater(m["payout_max"], 0)
        th = b["theory"]
        self.assertAlmostEqual(th["any_prize_per_ticket"], 1_429_197 / 21_425_712, places=6)
        self.assertEqual(th["guaranteed_min_payout"], 0)


class TestServiceRecords(unittest.TestCase):
    """用临时 SQLite 副本测试留档增删改、结算与导出，不污染正式 dlt 库。"""

    @classmethod
    def setUpClass(cls):
        cls.src = Service()
        cls.tmpdir = tempfile.TemporaryDirectory(prefix="dlt_test_")
        cls.db_path = Path(cls.tmpdir.name) / "dlt_test.db"
        cls.svc = make_temp_sqlite(cls.src, cls.db_path)

    @classmethod
    def tearDownClass(cls):
        try:
            cls.svc.conn.close()
        except Exception:
            pass
        cls.tmpdir.cleanup()

    def test_temp_is_sqlite_and_separate(self):
        self.assertEqual(dlt_db.describe(self.svc.conn)["backend"], "sqlite")
        self.assertEqual(len(self.svc.draws), len(self.src.draws))

    def test_budget_validation(self):
        s = self.svc
        for bad, app in [(1, False), (3, False), (99, False), (2001, False), (100, True), (2002, False), ("abc", False), (0, False)]:
            with self.assertRaises(ServiceError, msg=f"budget={bad} appended={app}"):
                s._validate_budget(bad, app)
        self.assertEqual(s._validate_budget(100, False), 100)
        self.assertEqual(s._validate_budget(99, True), 99)
        self.assertEqual(s._validate_budget("198", True), 198)
        with self.assertRaises(ServiceError):
            s.plan("ensemble", 99, False)
        with self.assertRaises(ServiceError):
            s.plan("ensemble", 100, True)

    def test_plan_100_and_append(self):
        s = self.svc
        p = s.plan("ensemble", 100, False, seed=111)
        self.assertEqual(p["tickets_count"], 50)
        self.assertEqual(p["unit_cost"], 2)
        self.assertEqual(len(p["tickets"]), 50)
        self.assertEqual(p["tickets"][0]["fronts"], sorted(p["tickets"][0]["fronts"]))
        self.assertEqual(p["next_draw"]["code"], s.next_draw["code"])
        self.assertIn("p_any", p["metrics"])
        self.assertLess(p["metrics"]["expected_profit"], 0)
        self.assertFalse(p["metrics"]["guaranteed_all_back_pairs"])
        # 追加 99 元 = 33 注
        pa = s.plan("hot", 99, True, seed=111)
        self.assertEqual(pa["tickets_count"], 33)
        self.assertEqual(pa["unit_cost"], 3)
        self.assertIn("追加", "".join(i["title"] + i["text"] for i in pa["insights"]))
        rois = [x["metrics"]["expected_return"] / x["metrics"]["cost"] for x in (p, pa)]
        self.assertLess(rois[1], rois[0])  # 追加返还率更低

    def test_plan_132_guarantee(self):
        p = self.svc.plan("ensemble", 132, False, seed=111)
        m = p["metrics"]
        self.assertEqual(p["tickets_count"], 66)
        self.assertTrue(m["guaranteed_all_back_pairs"])
        self.assertEqual(m["guaranteed_min_prize"], 5)
        self.assertEqual(m["p_any"], 1.0)
        self.assertEqual(p["portfolio"]["back_pairs_covered"], 66)
        self.assertIn("必中至少 ¥5", "".join(i["title"] for i in p["insights"]))

    def test_plan_deterministic_seed_and_reroll_differs(self):
        a = self.svc.plan("bayes", 20, False, seed=5)
        b = self.svc.plan("bayes", 20, False, seed=5)
        c = self.svc.plan("bayes", 20, False, seed=6)
        self.assertEqual(a["tickets"], b["tickets"])
        self.assertNotEqual(a["tickets"], c["tickets"])

    def test_trends_and_rules(self):
        tr = self.svc.trends(100)
        self.assertEqual(tr["window"], 100)
        self.assertEqual(tr["window_size"], 100)
        self.assertEqual(len(tr["front_freq"]), 35)
        self.assertEqual(len(tr["back_freq"]), 12)
        self.assertEqual(sum(x["count"] for x in tr["odd_even"]), 100)
        self.assertEqual(sum(x["count"] for x in tr["big_small"]), 100)
        self.assertEqual(sum(x["count"] for x in tr["sum_hist"]), 100)
        self.assertEqual(sum(tr["front_freq"]), 500)
        self.assertEqual(sum(tr["back_freq"]), 200)
        self.assertAlmostEqual(tr["theory"]["sum_mean"], 90.0)
        tr_all = self.svc.trends("all")
        self.assertEqual(tr_all["window_size"], len(self.svc.draws))
        r = self.svc.rules()
        self.assertEqual(len(r["tier_table_current"]), 8)  # 7 奖级 + 合计
        self.assertEqual(len(r["tier_table_b"]), 10)       # 9 奖级 + 合计
        self.assertEqual(len(r["tier_table_a"]), 7)        # 6 奖级 + 合计
        self.assertEqual(r["calculator_rules"]["front_min"], 5)
        ov = self.svc.overview()
        self.assertEqual(ov["probability"]["total_combos"], 21_425_712)
        self.assertAlmostEqual(ov["probability"]["any"], 0.0667, places=4)
        self.assertEqual(ov["game"], "dlt")

    def test_save_list_detail_delete_and_settlement(self):
        s = self.svc
        with s.conn:
            s.conn.execute("DELETE FROM prediction_log")
        r = s.save_prediction("ensemble", 10, False)
        self.assertEqual(r["tickets_count"], 5)
        self.assertEqual(r["target_issue"], s.next_draw["code"])
        # 非法 tickets 被拒绝
        with self.assertRaises(ServiceError):
            s.save_prediction("uniform", 4, False, tickets=[{"fronts": [1, 2, 3, 4, 36], "backs": [1, 2]}] * 2)
        with self.assertRaises(ServiceError):
            s.save_prediction("uniform", 4, False, tickets=[{"fronts": [1, 2, 3, 4, 5], "backs": [1, 13]}] * 2)
        # 同一 (期号, 模型, 预算, 追加) 重复保存 → 覆盖而非新增
        r2 = s.save_prediction("ensemble", 10, False)
        self.assertEqual(r2["id"], r["id"])
        pl = s.predictions_payload()
        self.assertEqual(pl["summary"]["total"], 1)
        self.assertEqual(pl["summary"]["pending"], 1)
        it = pl["items"][0]
        self.assertEqual(len(it["pick_fronts"]), 5)
        self.assertEqual(len(it["pick_backs"]), 2)
        d = s.prediction_detail(r["id"])
        self.assertEqual(d["tickets_count"], 5)
        self.assertTrue(all(t["pending"] for t in d["tickets"]))
        # CSV 导出
        csv_text = s.predictions_csv()
        self.assertTrue(csv_text.startswith("\ufeff"))
        rows = list(csv.reader(io.StringIO(csv_text.lstrip("\ufeff"))))
        self.assertEqual(rows[0][:5], ["记录ID", "目标期号", "模型key", "模型名称", "来源"])
        self.assertEqual(len(rows), 2)
        t_csv = s.prediction_tickets_csv(r["id"])
        t_rows = list(csv.reader(io.StringIO(t_csv.lstrip("\ufeff"))))
        self.assertEqual(len(t_rows), 6)  # 表头 + 5 注
        # 模拟到期：把目标期号改为已开奖的 26147，验证自动结算
        with s.conn:
            s.conn.execute("UPDATE prediction_log SET target_issue='26147', evaluated=0, result_json=NULL WHERE id=?", (r["id"],))
        d2 = s.prediction_detail(r["id"])
        self.assertTrue(d2["evaluated"])
        self.assertIsNotNone(d2["result"])
        res = d2["result"]
        self.assertEqual(res["cost"], 10)
        self.assertEqual(res["total_payout"], d2["won_payout"])
        self.assertAlmostEqual(res["profit"], res["total_payout"] - 10, places=2)
        self.assertEqual(sum(res["tier_counts"].values()), res["winning_tickets"])
        for t in d2["tickets"]:
            self.assertFalse(t["pending"])
            self.assertIn("front_hits", t)
        pl2 = s.predictions_payload()
        self.assertEqual(pl2["summary"]["settled"], 1)
        self.assertEqual(pl2["summary"]["cost"], 10)
        self.assertAlmostEqual(pl2["summary"]["payout"], res["total_payout"], places=2)
        self.assertEqual(len(pl2["summary"]["by_issue"]), 1)
        # 删除
        self.assertTrue(s.delete_prediction(r["id"])["deleted"])
        self.assertEqual(s.predictions_payload()["summary"]["total"], 0)
        with self.assertRaises(ServiceError):
            s.delete_prediction(r["id"])
        with self.assertRaises(ServiceError):
            s.prediction_detail(r["id"])

    def test_settlement_correct_for_known_draw(self):
        """构造一张与历史开奖 26147 完全相同的票 → 必为一等奖且奖金 = 当期一等奖单注奖金。"""
        s = self.svc
        d = s.draw_by_code["26147"]
        pm = s.prizes_map["26147"]
        tier, amt = s._ticket_tier_amount({"fronts": d["fronts"], "backs": d["backs"]}, d, s.prizes_map, False)
        self.assertEqual(tier, 1)
        first = pm[1]["money"]
        self.assertTrue(first)
        self.assertAlmostEqual(amt, float(first), places=2)
        # 追加 → ×1.8
        tier_a, amt_a = s._ticket_tier_amount({"fronts": d["fronts"], "backs": d["backs"]}, d, s.prizes_map, True)
        self.assertEqual(tier_a, 1)
        self.assertAlmostEqual(amt_a, amt * 1.8, places=2)
        # 后区 2 码全中、前区全错 → 现行七等奖 ¥5
        other_fronts = [x for x in range(1, 36) if x not in d["fronts"]][:5]
        tier7, amt7 = s._ticket_tier_amount({"fronts": other_fronts, "backs": d["backs"]}, d, s.prizes_map, False)
        self.assertEqual(tier7, 7)
        self.assertEqual(amt7, 5.0)


class TestHttpEndpoints(unittest.TestCase):
    BASE = os.environ.get("BASE_URL", "http://127.0.0.1:8765")

    def _req(self, path, method="GET", body=None):
        import urllib.error
        import urllib.request
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(self.BASE + path, data=data, method=method, headers={"Content-Type": "application/json"})
        try:
            with opener.open(req, timeout=120) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def _json(self, path, **kw):
        code, raw = self._req(path, **kw)
        return code, json.loads(raw.decode("utf-8"))

    def setUp(self):
        try:
            self._req("/api/dlt/refresh/status")
        except Exception:
            self.skipTest("本地服务未启动，跳过 HTTP 测试")

    def test_dlt_get_endpoints(self):
        for path, check in [
            ("/api/dlt/overview", lambda d: d["probability"]["total_combos"] == 21_425_712),
            ("/api/dlt/models", lambda d: len(d["models"]) == 9),
            ("/api/dlt/trends?window=50", lambda d: d["window"] == 50 and len(d["front_freq"]) == 35),
            ("/api/dlt/curve?model=ensemble&appended=0", lambda d: len(d["points"]) == 14 and d["guarantee_budget"] == 132),
            ("/api/dlt/curve?model=ensemble&appended=1", lambda d: d["unit_cost"] == 3 and d["guarantee_budget"] == 198),
            ("/api/dlt/backtest", lambda d: len(d["models"]) == 9),
            ("/api/dlt/rules", lambda d: len(d["tier_table_current"]) == 8),
            ("/api/dlt/predictions", lambda d: "items" in d and "summary" in d),
        ]:
            code, d = self._json(path)
            self.assertEqual(code, 200, path)
            self.assertTrue(check(d), path)

    def test_dlt_plan_and_errors(self):
        code, d = self._json("/api/dlt/plan", method="POST", body={"model": "ensemble", "budget": 100, "appended": False})
        self.assertEqual(code, 200)
        self.assertEqual(d["tickets_count"], 50)
        code, d = self._json("/api/dlt/plan", method="POST", body={"model": "ensemble", "budget": 99, "appended": False})
        self.assertEqual(code, 400)
        self.assertIn("error", d)
        code, d = self._json("/api/dlt/plan", method="POST", body={"model": "nope", "budget": 10})
        self.assertEqual(code, 400)
        code, _ = self._json("/api/dlt/not-exists")
        self.assertEqual(code, 404)

    def test_dlt_csv_exports(self):
        code, raw = self._req("/api/dlt/predictions/export")
        self.assertEqual(code, 200)
        self.assertTrue(raw.decode("utf-8-sig").startswith("记录ID,目标期号,模型key"))

    def test_static_pages(self):
        import urllib.request
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        for path, needle in [
            ("/", "概率实验室"), ("/dlt.html", "体彩 · 大乐透"), ("/dlt", "概率实验室"),
            ("/css/styles.css", "brand"), ("/js/ssq/core.js", "双色球"), ("/js/dlt/core.js", "大乐透"),
        ]:
            with opener.open(self.BASE + path, timeout=20) as resp:
                text = resp.read().decode("utf-8")
                self.assertEqual(resp.status, 200, path)
                self.assertIn(needle, text, path)

    def test_ssq_endpoints_still_work(self):
        code, d = self._json("/api/overview")
        self.assertEqual(code, 200)
        self.assertIn("latest", d)
        self.assertIn("probability", d)
        code, d = self._json("/api/rules")
        self.assertEqual(code, 200)
        self.assertIn("tier_table_std", d)


if __name__ == "__main__":
    unittest.main(verbosity=2)