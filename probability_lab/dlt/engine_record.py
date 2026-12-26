"""大乐透 Service 记录类方法：walk-forward 回测、预测留档与事后结算（含盈亏）。"""
from __future__ import annotations

import csv
import io
import json
from collections import Counter
from typing import Any

from . import db, game
from .backtest import REPORT_PATH, run_backtest, tier_payout
from .backtest_portfolio import report_path, run_portfolio_backtest
from .engine_common import DEFAULT_SEED, ServiceError
from .models import ALL_KEYS, MODEL_META


class RecordMixin:
    # ------------------------------------------------------------------ 回测
    def backtest(self) -> dict[str, Any]:
        if self._backtest is not None:
            return self._backtest
        cached = db.get_cache(self.conn, "dlt_backtest_v1")
        if (
            cached
            and cached.get("total_draws") == len(self.draws)
            and cached.get("eval_end") == self.draws[-1]["code"]
        ):
            self._backtest = cached
            return cached
        result = run_backtest(self.draws, self.prizes_map)
        db.set_cache(self.conn, "dlt_backtest_v1", result)
        REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
        REPORT_PATH.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
        self._backtest = result
        return result

    # ------------------------------------------------------------------ 每期 N 注（按预算）组合回测
    def portfolio_backtest(self, budget: Any = 100, refresh: bool = False) -> dict[str, Any]:
        budget_i = self._validate_budget(budget, False)
        if budget_i < 4:
            raise ServiceError("多注组合回测至少需要 4 元（2 注）；每期 1 注请看单注回测")
        if budget_i // 2 > 200:
            raise ServiceError("组合回测单期上限 200 注（¥400），更大预算请用智能选号 / 加注模拟")
        if not refresh and budget_i in self._portfolio_backtests:
            return self._portfolio_backtests[budget_i]
        cache_key = f"dlt_backtest_portfolio_v1:{budget_i}"
        if not refresh:
            cached = db.get_cache(self.conn, cache_key)
            if (
                cached
                and cached.get("total_draws") == len(self.draws)
                and cached.get("eval_end") == self.draws[-1]["code"]
            ):
                self._portfolio_backtests[budget_i] = cached
                return cached
        result = run_portfolio_backtest(
            self.draws, self.prizes_map, budget=budget_i,
            avg_first=self.avg_first, avg_second=self.avg_second,
        )
        db.set_cache(self.conn, cache_key, result)
        path = report_path(budget_i)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
        self._portfolio_backtests[budget_i] = result
        return result

    # ------------------------------------------------------------------ 预测留档与事后结算
    def _ticket_tier_amount(
        self, ticket: dict[str, Any], draw: dict[str, Any], pm: Any, appended: bool
    ) -> tuple[int, float]:
        """单注结算：返回 (当前 7 奖级序号，0=未中奖；奖金元)。

        按开奖当期所属规则时代映射奖级并按当期官方单注奖金结算；追加投注一、二等奖 ×1.8。
        展示统一折算为现行 7 奖级。pm 参数保留兼容（tier_payout 需要完整 prizes_map，这里统一传 self.prizes_map）。
        """
        f, b = game.evaluate_condition(ticket["fronts"], ticket["backs"], draw["fronts"], draw["backs"])
        era = draw.get("rules_era") or game.ERA_C
        era_tier = game.tier_for_condition(f, b, era)
        if not era_tier:
            return 0, 0.0
        tier_c = game.tier_for_condition(f, b, game.ERA_C)
        amount = tier_payout(era_tier, draw["code"], self.prizes_map, era, draw.get("poolmoney"), self.avg_first, self.avg_second)
        if appended:
            amount = game.append_prize(amount, era_tier)
        return tier_c, float(amount)

    def _evaluate_saved(self) -> None:
        """到期结算：target_issue 已开奖的未结算留档逐注判定奖级并写入 result_json（含成本/盈亏/回报率）。"""
        rows = self.conn.execute(
            "SELECT * FROM prediction_log WHERE evaluated=0 AND target_issue IN (SELECT code FROM draws)"
        ).fetchall()
        for r in rows:
            d = self.draw_by_code[r["target_issue"]]
            tickets = json.loads(r["tickets_json"])
            appended = bool(r["appended"])
            pm = self.prizes_map.get(d["code"], {})
            unit = game.ticket_cost(appended)
            total = 0.0
            best = 0
            winners = 0
            tier_counts: Counter = Counter()
            for t in tickets:
                tier, amt = self._ticket_tier_amount(t, d, pm, appended)
                if not tier:
                    continue
                winners += 1
                tier_counts[tier] += 1
                total += amt
                if best == 0 or tier < best:
                    best = tier
            cost = unit * len(tickets)
            result = {
                "draw": {
                    "code": d["code"], "date": d["date"], "fronts": d["fronts"], "backs": d["backs"],
                    "rules_era": d.get("rules_era"),
                },
                "appended": appended,
                "unit_cost": unit,
                "cost": cost,
                "total_payout": round(total, 2),
                "profit": round(total - cost, 2),
                "roi": (total - cost) / cost if cost else 0,
                "winning_tickets": winners,
                "best_tier": best,
                "best_tier_name": game.TIER_NAMES.get(best, "未中奖") if best else "未中奖",
                "tier_counts": {str(k): v for k, v in sorted(tier_counts.items())},
            }
            with self.conn:
                self.conn.execute(
                    "UPDATE prediction_log SET evaluated=1, result_json=? WHERE id=?",
                    (json.dumps(result, ensure_ascii=False), r["id"]),
                )

    @staticmethod
    def _validate_ticket_list(tickets: Any, expect: int) -> list[dict[str, Any]]:
        if not isinstance(tickets, list) or len(tickets) != expect:
            raise ServiceError(f"投注单注数不匹配：期望 {expect} 注，收到 {len(tickets) if isinstance(tickets, list) else 0} 注")
        out: list[dict[str, Any]] = []
        for i, t in enumerate(tickets):
            if not isinstance(t, dict):
                raise ServiceError(f"第 {i + 1} 注格式不正确")
            fronts_raw = t.get("fronts")
            backs_raw = t.get("backs")
            if not isinstance(fronts_raw, list) or len(fronts_raw) != game.PICK_FRONT:
                raise ServiceError(f"第 {i + 1} 注前区必须为 5 个号码")
            if not isinstance(backs_raw, list) or len(backs_raw) != game.PICK_BACK:
                raise ServiceError(f"第 {i + 1} 注后区必须为 2 个号码")
            try:
                fronts = sorted(int(x) for x in fronts_raw)
                backs = sorted(int(x) for x in backs_raw)
            except (TypeError, ValueError):
                raise ServiceError(f"第 {i + 1} 注号码必须为整数")
            if len(set(fronts)) != game.PICK_FRONT or any(x < 1 or x > game.FRONT_N for x in fronts):
                raise ServiceError(f"第 {i + 1} 注前区必须在 01–35 中且不重复")
            if len(set(backs)) != game.PICK_BACK or any(x < 1 or x > game.BACK_N for x in backs):
                raise ServiceError(f"第 {i + 1} 注后区必须在 01–12 中且不重复")
            out.append({"fronts": fronts, "backs": backs})
        return out

    def save_prediction(
        self, model_key: str, budget: Any, appended: bool = False, tickets: Any = None,
        preset_plan: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """保存「智能选号」当前方案的完整投注单到预测留档（一个方案 = 一条记录，含 N 注预测）。"""
        appended = bool(appended)
        plan = preset_plan if preset_plan is not None else self.plan(model_key, budget, appended)
        if model_key not in ALL_KEYS:
            raise ServiceError(f"未知模型: {model_key}")
        target = self.next_draw["code"]
        expect = len(plan["tickets"])
        if tickets is not None:
            ticket_list = self._validate_ticket_list(tickets, expect)
        else:
            ticket_list = [{"fronts": t["fronts"], "backs": t["backs"]} for t in plan["tickets"]]
        pick = plan["model"]["pick"]
        tickets_json = json.dumps(ticket_list, ensure_ascii=False)
        created = db.now_iso()
        app_i = 1 if appended else 0
        with self.conn:
            self.conn.execute(
                """
                INSERT INTO prediction_log(target_issue, model, fronts, backs, budget, appended,
                                           tickets_json, created_at, source, evaluated, result_json)
                VALUES(?,?,?,?,?,?,?,?,?,0,NULL)
                ON CONFLICT(target_issue, model, budget, appended) DO UPDATE SET
                    fronts=excluded.fronts, backs=excluded.backs, tickets_json=excluded.tickets_json,
                    created_at=excluded.created_at, source=excluded.source,
                    evaluated=0, result_json=NULL
                """,
                (
                    target, model_key,
                    ",".join(f"{x:02d}" for x in pick["fronts"]),
                    ",".join(f"{x:02d}" for x in pick["backs"]),
                    plan["budget"], app_i, tickets_json, created, "manual",
                ),
            )
        row = self.conn.execute(
            "SELECT id FROM prediction_log WHERE target_issue=? AND model=? AND budget=? AND appended=?",
            (target, model_key, plan["budget"], app_i),
        ).fetchone()
        return {
            "id": row["id"], "target_issue": target, "model_key": model_key,
            "budget": plan["budget"], "appended": appended, "source": "manual",
            "tickets_count": len(ticket_list),
        }

    def plan_all(self, budget: Any = 100, appended: bool = False, seed: int = DEFAULT_SEED) -> dict[str, Any]:
        """批量投注：全部模型按同一预算各生成一组方案，并逐条保存到预测留档。"""
        appended = bool(appended)
        budget_i = self._validate_budget(budget, appended)
        plans: list[dict[str, Any]] = []
        saved: list[dict[str, Any]] = []
        for key in ALL_KEYS:
            plan = self.plan(key, budget_i, appended, seed=seed)
            tickets = [{"fronts": t["fronts"], "backs": t["backs"]} for t in plan["tickets"]]
            record = self.save_prediction(key, budget_i, appended, tickets=tickets, preset_plan=plan)
            saved.append({"model_key": key, "model_name": plan["model"]["name"], **record})
            plans.append(plan)
        payload = self.predictions_payload()
        return {
            "ok": True,
            "budget": budget_i,
            "appended": appended,
            "seed": seed,
            "next_draw": self.next_draw,
            "models_count": len(ALL_KEYS),
            "plans": plans,
            "saved": saved,
            "items": payload["items"],
            "summary": payload["summary"],
        }

    def delete_prediction(self, pid: Any) -> dict[str, Any]:
        try:
            pid_i = int(pid)
        except (TypeError, ValueError):
            raise ServiceError("预测记录 ID 不合法")
        existing = self.conn.execute("SELECT id FROM prediction_log WHERE id=?", (pid_i,)).fetchone()
        if existing is None:
            raise ServiceError("预测记录不存在")
        with self.conn:
            self.conn.execute("DELETE FROM prediction_log WHERE id=?", (pid_i,))
        return {"ok": True, "id": pid_i, "deleted": True}

    @staticmethod
    def _prediction_filters(issue: Any = None, model: Any = None, evaluated: Any = None, source: Any = None, pid: Any = None, appended: Any = None):
        clauses: list[str] = []
        params: list[Any] = []
        if pid is not None:
            clauses.append("id=?")
            params.append(int(pid))
        if issue:
            clauses.append("target_issue=?")
            params.append(str(issue).strip())
        if model:
            clauses.append("model=?")
            params.append(str(model).strip())
        if evaluated is not None:
            clauses.append("evaluated=?")
            params.append(1 if evaluated else 0)
        if source:
            clauses.append("source=?")
            params.append(str(source).strip())
        if appended is not None:
            clauses.append("appended=?")
            params.append(1 if appended else 0)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        return where, params

    def _prediction_rows(self, issue: Any = None, model: Any = None, evaluated: Any = None, source: Any = None, pid: Any = None, appended: Any = None):
        self._evaluate_saved()
        where, params = self._prediction_filters(issue=issue, model=model, evaluated=evaluated, source=source, pid=pid, appended=appended)
        return self.conn.execute(
            f"SELECT * FROM prediction_log{where} ORDER BY target_issue DESC, id DESC", params
        ).fetchall()

    @staticmethod
    def _split_nums(s: str) -> list[int]:
        return [int(x) for x in str(s).split(",") if str(x).strip() != ""]

    def list_predictions(self, issue: Any = None, model: Any = None, evaluated: Any = None, source: Any = None, pid: Any = None, appended: Any = None) -> list[dict[str, Any]]:
        out = []
        for r in self._prediction_rows(issue=issue, model=model, evaluated=evaluated, source=source, pid=pid, appended=appended):
            tickets = json.loads(r["tickets_json"])
            out.append({
                "id": r["id"],
                "target_issue": r["target_issue"],
                "model": r["model"],
                "model_name": MODEL_META.get(r["model"], {}).get("name", r["model"]),
                "budget": r["budget"],
                "appended": bool(r["appended"]),
                "source": r["source"] or "manual",
                "tickets_count": len(tickets),
                "pick_fronts": self._split_nums(r["fronts"]),
                "pick_backs": self._split_nums(r["backs"]),
                "created_at": r["created_at"],
                "evaluated": bool(r["evaluated"]),
                "result": json.loads(r["result_json"]) if r["result_json"] else None,
            })
        return out

    def predictions_payload(self, issue: Any = None, model: Any = None, evaluated: Any = None, source: Any = None, pid: Any = None, appended: Any = None) -> dict[str, Any]:
        items = self.list_predictions(issue=issue, model=model, evaluated=evaluated, source=source, pid=pid, appended=appended)
        settled = [it for it in items if it["evaluated"] and it["result"]]
        cost = payout = 0.0
        winning_tickets = 0
        win_records = 0
        tier_counts: Counter = Counter()
        by_issue: dict[str, dict[str, float]] = {}
        for it in settled:
            res = it["result"]
            c = float(res.get("cost") or 0)
            p = float(res.get("total_payout") or 0)
            cost += c
            payout += p
            wt = int(res.get("winning_tickets") or 0)
            winning_tickets += wt
            if wt > 0:
                win_records += 1
            for k, v in (res.get("tier_counts") or {}).items():
                tier_counts[int(k)] += int(v)
            code = (res.get("draw") or {}).get("code") or it["target_issue"]
            agg = by_issue.setdefault(code, {"issue": code, "cost": 0.0, "payout": 0.0})
            agg["cost"] += c
            agg["payout"] += p
        profit = payout - cost
        issue_rows = []
        for code in sorted(by_issue, reverse=True):
            a = by_issue[code]
            issue_rows.append({
                "issue": code, "cost": round(a["cost"], 2), "payout": round(a["payout"], 2),
                "profit": round(a["payout"] - a["cost"], 2),
                "roi": (a["payout"] - a["cost"]) / a["cost"] if a["cost"] else 0.0,
            })
        summary = {
            "total": len(items), "settled": len(settled), "pending": len(items) - len(settled),
            "cost": round(cost, 2), "payout": round(payout, 2), "profit": round(profit, 2),
            "roi": (profit / cost) if cost else 0.0,
            "winning_records": win_records, "winning_tickets": winning_tickets,
            "tier_counts": {str(k): v for k, v in sorted(tier_counts.items())},
            "by_issue": issue_rows,
        }
        return {"items": items, "summary": summary}

    def prediction_detail(self, pid: Any) -> dict[str, Any]:
        """查看单条留档记录的全部预测数据（N 注投注单 + 逐注结算结果）。"""
        try:
            pid_i = int(pid)
        except (TypeError, ValueError):
            raise ServiceError("预测记录 ID 不合法")
        self._evaluate_saved()
        r = self.conn.execute("SELECT * FROM prediction_log WHERE id=?", (pid_i,)).fetchone()
        if r is None:
            raise ServiceError("预测记录不存在")
        tickets = json.loads(r["tickets_json"])
        d = self.draw_by_code.get(r["target_issue"])
        pm = self.prizes_map.get(r["target_issue"], {})
        appended = bool(r["appended"])
        unit = game.ticket_cost(appended)
        tickets_out: list[dict[str, Any]] = []
        for i, t in enumerate(tickets):
            fronts = sorted(int(x) for x in t["fronts"])
            backs = sorted(int(x) for x in t["backs"])
            item: dict[str, Any] = {
                "no": i + 1, "fronts": fronts, "backs": backs, "cost": unit,
                "tier": 0, "tier_name": "待开奖", "prize": 0.0, "won": False, "pending": True,
                "front_hits": None, "back_hits": None,
            }
            if d is not None:
                tier, amt = self._ticket_tier_amount({"fronts": fronts, "backs": backs}, d, pm, appended)
                f_hits, b_hits = game.evaluate_condition(fronts, backs, d["fronts"], d["backs"])
                item.update({
                    "tier": tier,
                    "tier_name": game.TIER_NAMES.get(tier, "未中奖") if tier else "未中奖",
                    "prize": round(amt, 2), "won": bool(tier), "pending": False,
                    "front_hits": f_hits, "back_hits": b_hits,
                })
            tickets_out.append(item)
        res = json.loads(r["result_json"]) if r["result_json"] else None
        return {
            "id": r["id"], "target_issue": r["target_issue"], "model": r["model"],
            "model_name": MODEL_META.get(r["model"], {}).get("name", r["model"]),
            "budget": r["budget"], "appended": appended, "unit_cost": unit,
            "source": r["source"] or "manual",
            "tickets_count": len(tickets), "created_at": r["created_at"],
            "pick_fronts": self._split_nums(r["fronts"]), "pick_backs": self._split_nums(r["backs"]),
            "evaluated": bool(r["evaluated"]), "result": res, "tickets": tickets_out,
            "won_tickets": sum(1 for t in tickets_out if t["won"]),
            "won_payout": round(sum(t["prize"] for t in tickets_out), 2),
        }

    def predictions_csv(self, issue: Any = None, model: Any = None, evaluated: Any = None, source: Any = None, pid: Any = None, appended: Any = None) -> str:
        """导出当前筛选条件的全部留档记录（一条记录一行，含投注明细与盈亏；UTF-8 BOM + CRLF）。"""
        rows = self._prediction_rows(issue=issue, model=model, evaluated=evaluated, source=source, pid=pid, appended=appended)
        buf = io.StringIO(newline="")
        writer = csv.writer(buf, lineterminator="\r\n")
        writer.writerow([
            "记录ID", "目标期号", "模型key", "模型名称", "来源", "预算(元)", "注数", "追加投注",
            "预测前区", "预测后区", "留档时间", "状态", "开奖期号", "开奖日期", "开奖前区", "开奖后区",
            "中奖注数", "最高奖级", "奖金合计(元)", "成本(元)", "盈亏(元)", "回报率(%)", "奖级分布", "投注明细",
        ])
        for r in rows:
            tickets = json.loads(r["tickets_json"])
            res = json.loads(r["result_json"]) if r["result_json"] else None
            draw = (res or {}).get("draw") or {}
            tier_text = ""
            if res:
                tier_items = sorted((res.get("tier_counts") or {}).items(), key=lambda kv: int(kv[0]))
                tier_text = "; ".join(f"{game.TIER_NAMES.get(int(k), k)}:{v}" for k, v in tier_items)
            detail = " | ".join(
                f"{','.join(f'{int(x):02d}' for x in t['fronts'])}+{','.join(f'{int(x):02d}' for x in t['backs'])}"
                for t in tickets
            )
            writer.writerow([
                r["id"], r["target_issue"], r["model"],
                MODEL_META.get(r["model"], {}).get("name", r["model"]),
                "手动方案" if (r["source"] or "manual") != "auto" else "全模型自动",
                r["budget"], len(tickets), "是" if r["appended"] else "否",
                r["fronts"], r["backs"], r["created_at"],
                "已结算" if r["evaluated"] and res else "待开奖",
                draw.get("code", ""), draw.get("date", ""),
                ",".join(f"{int(x):02d}" for x in draw.get("fronts", [])),
                ",".join(f"{int(x):02d}" for x in draw.get("backs", [])),
                res.get("winning_tickets", "") if res else "",
                res.get("best_tier_name", "") if res else "",
                round(float(res.get("total_payout") or 0), 2) if res else "",
                round(float(res.get("cost") or 0), 2) if res else "",
                round(float(res.get("profit") or 0), 2) if res else "",
                round(float(res.get("roi") or 0) * 100, 2) if res else "",
                tier_text, detail,
            ])
        return "\ufeff" + buf.getvalue()

    def prediction_tickets_csv(self, pid: Any) -> str:
        """导出单条留档记录的全部投注预测明细（一条记录展开为 N 行，每注一行）。"""
        detail = self.prediction_detail(pid)
        buf = io.StringIO(newline="")
        writer = csv.writer(buf, lineterminator="\r\n")
        writer.writerow([
            "记录ID", "目标期号", "算法模型", "投注序号", "前区1", "前区2", "前区3",
            "前区4", "前区5", "后区1", "后区2", "金额(元)", "前区命中", "后区命中", "奖级", "奖金(元)", "是否中奖",
        ])
        for t in detail["tickets"]:
            fronts = t["fronts"]
            backs = t["backs"]
            writer.writerow([
                detail["id"], detail["target_issue"], detail["model_name"], t["no"],
                *[f"{int(x):02d}" for x in fronts], *[f"{int(x):02d}" for x in backs],
                detail["unit_cost"],
                (t["front_hits"] if not t["pending"] else ""),
                (t["back_hits"] if not t["pending"] else ""),
                t["tier_name"], (round(t["prize"], 2) if not t["pending"] else ""),
                ("是" if t["won"] else "否") if not t["pending"] else "",
            ])
        return "\ufeff" + buf.getvalue()