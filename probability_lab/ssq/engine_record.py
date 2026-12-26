"""Service 记录类方法：walk-forward 回测、预测留档与事后结算。"""
from __future__ import annotations

import csv
import io
import json
from collections import Counter
from typing import Any

from . import db, game
from .backtest import REPORT_PATH, run_backtest
from .backtest_portfolio import report_path, run_portfolio_backtest
from .engine_common import DEFAULT_SEED, ServiceError
from .models import ALL_KEYS, MODEL_META


class RecordMixin:
    # ------------------------------------------------------------------ 回测
    def backtest(self) -> dict[str, Any]:
        if self._backtest is not None:
            return self._backtest
        cached = db.get_cache(self.conn, "backtest_v1")
        if (
            cached
            and cached.get("total_draws") == len(self.draws)
            and cached.get("eval_end") == self.draws[-1]["code"]
        ):
            self._backtest = cached
            return cached
        result = run_backtest(self.draws, self.prizes_map, start_index=300, special=False)
        db.set_cache(self.conn, "backtest_v1", result)
        REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
        REPORT_PATH.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
        self._backtest = result
        return result

    # ------------------------------------------------------------------ 每期 N 注（按预算）组合回测
    def portfolio_backtest(self, budget: Any = 100, special: bool = False, refresh: bool = False) -> dict[str, Any]:
        budget_i = self._validate_budget(budget)
        if budget_i < 4:
            raise ServiceError("多注组合回测至少需要 4 元（2 注）；每期 1 注请看单注回测")
        special = bool(special)
        key = (budget_i, special)
        if not refresh and key in self._portfolio_backtests:
            return self._portfolio_backtests[key]
        cache_key = f"backtest_portfolio_v1:{budget_i}:{int(special)}"
        if not refresh:
            cached = db.get_cache(self.conn, cache_key)
            if (
                cached
                and cached.get("total_draws") == len(self.draws)
                and cached.get("eval_end") == self.draws[-1]["code"]
            ):
                self._portfolio_backtests[key] = cached
                return cached
        result = run_portfolio_backtest(
            self.draws, self.prizes_map, budget=budget_i, special=special,
            start_index=300, avg_first=self.avg_first, avg_second=self.avg_second,
        )
        db.set_cache(self.conn, cache_key, result)
        path = report_path(budget_i, special)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
        self._portfolio_backtests[key] = result
        return result

    # ------------------------------------------------------------------ 预测留档与事后结算
    def _ticket_tier_amount(self, ticket: dict[str, Any], draw: dict[str, Any], pm: dict[int, dict[str, Any]], special: bool) -> tuple[int, float]:
        """单注结算：返回 (奖级 0=未中奖, 奖金元)。浮动奖取当期实际单注奖金，缺失时回退历史均值。"""
        tier = game.evaluate_ticket(ticket["reds"], ticket["blue"], draw["reds"], draw["blue"], special)
        if not tier:
            return 0, 0.0
        if tier == 1:
            money = (pm.get(1) or {}).get("money") or 0
            return 1, float(money if money > 0 else self.avg_first)
        if tier == 2:
            money = (pm.get(2) or {}).get("money") or 0
            return 2, float(money if money > 0 else self.avg_second)
        return tier, float(game.FIXED_PRIZE[tier])

    def _evaluate_saved(self) -> None:
        """到期结算：target_issue 已开奖的未结算留档逐注判定奖级并写入 result_json。"""
        rows = self.conn.execute(
            "SELECT * FROM prediction_log WHERE evaluated=0 AND target_issue IN (SELECT code FROM draws)"
        ).fetchall()
        for r in rows:
            d = self.draw_by_code[r["target_issue"]]
            tickets = json.loads(r["tickets_json"])
            special = bool(r["special"])
            pm = self.prizes_map.get(d["code"], {})
            total = 0.0
            best = 0
            winners = 0
            tier_counts: Counter = Counter()
            for t in tickets:
                tier, amt = self._ticket_tier_amount(t, d, pm, special)
                if not tier:
                    continue
                winners += 1
                tier_counts[tier] += 1
                total += amt
                if best == 0 or tier < best:
                    best = tier
            cost = 2 * len(tickets)
            result = {
                "draw": {"code": d["code"], "date": d["date"], "reds": d["reds"], "blue": d["blue"]},
                "cost": cost,
                "total_payout": total,
                "profit": total - cost,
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

    def save_prediction(
        self, model_key: str, budget: Any, special: bool = False, tickets: Any = None,
        preset_plan: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """保存「智能选号」当前方案的完整投注单到预测留档（一个方案 = 一条记录，含 N 注预测）。

        前端会回传当前展示的投注单 tickets（确保留档内容与页面所见完全一致）；
        未传时按 model/budget/special 重新生成默认组合。
        """
        plan = preset_plan if preset_plan is not None else self.plan(model_key, budget, special)
        target = self.next_draw["code"]
        expect = len(plan["tickets"])
        if tickets is not None:
            if not isinstance(tickets, list) or len(tickets) != expect:
                raise ServiceError(f"投注单注数不匹配：期望 {expect} 注，收到 {len(tickets) if isinstance(tickets, list) else 0} 注")
            ticket_list: list[dict[str, Any]] = []
            for i, t in enumerate(tickets):
                if not isinstance(t, dict):
                    raise ServiceError(f"第 {i + 1} 注格式不正确")
                reds_raw = t.get("reds")
                if not isinstance(reds_raw, list) or len(reds_raw) != 6:
                    raise ServiceError(f"第 {i + 1} 注红球必须为 6 个")
                try:
                    reds = sorted(int(x) for x in reds_raw)
                    blue = int(t.get("blue"))
                except (TypeError, ValueError):
                    raise ServiceError(f"第 {i + 1} 注号码必须为整数")
                if len(set(reds)) != 6 or any(x < 1 or x > 33 for x in reds):
                    raise ServiceError(f"第 {i + 1} 注红球必须在 01–33 中且不重复")
                if blue < 1 or blue > 16:
                    raise ServiceError(f"第 {i + 1} 注蓝球必须在 01–16 中")
                ticket_list.append({"reds": reds, "blue": blue})
        else:
            ticket_list = [{"reds": t["reds"], "blue": t["blue"]} for t in plan["tickets"]]
        pick = plan["model"]["pick"]
        tickets_json = json.dumps(ticket_list, ensure_ascii=False)
        created = db.now_iso()
        with self.conn:
            self.conn.execute(
                """
                INSERT INTO prediction_log(target_issue, model, reds, blues, budget, special,
                                           tickets_json, created_at, source, evaluated, result_json)
                VALUES(?,?,?,?,?,?,?,?,?,0,NULL)
                ON CONFLICT(target_issue, model, budget, special) DO UPDATE SET
                    reds=excluded.reds, blues=excluded.blues, tickets_json=excluded.tickets_json,
                    created_at=excluded.created_at, source=excluded.source,
                    evaluated=0, result_json=NULL
                """,
                (
                    target, model_key, ",".join(f"{x:02d}" for x in pick["reds"]), str(pick["blue"]),
                    plan["budget"], 1 if special else 0, tickets_json,
                    created, "manual",
                ),
            )
        row = self.conn.execute(
            "SELECT id FROM prediction_log WHERE target_issue=? AND model=? AND budget=? AND special=?",
            (target, model_key, plan["budget"], 1 if special else 0),
        ).fetchone()
        return {
            "id": row["id"], "target_issue": target, "model_key": model_key,
            "budget": plan["budget"], "special": bool(special), "source": "manual",
            "tickets_count": len(ticket_list),
        }

    def plan_all(self, budget: Any = 100, special: bool = False, seed: int = DEFAULT_SEED) -> dict[str, Any]:
        """批量投注：全部模型按同一预算、同一组号各生成一组方案，并逐条保存到预测留档。

        - 每个模型独立生成互不相同的投注单（同一 seed 仅用于组号追溯）；
        - 每个模型对应一条留档记录（target_issue, model, budget, special 相同则覆盖旧记录）。
        """
        budget_i = self._validate_budget(budget)
        special = bool(special)
        plans: list[dict[str, Any]] = []
        saved: list[dict[str, Any]] = []
        for key in ALL_KEYS:
            plan = self.plan(key, budget_i, special, seed=seed)
            tickets = [{"reds": t["reds"], "blue": t["blue"]} for t in plan["tickets"]]
            record = self.save_prediction(key, budget_i, special, tickets=tickets, preset_plan=plan)
            saved.append({"model_key": key, "model_name": plan["model"]["name"], **record})
            plans.append(plan)
        payload = self.predictions_payload()
        return {
            "ok": True,
            "budget": budget_i,
            "special": special,
            "seed": seed,
            "next_draw": self.next_draw,
            "models_count": len(ALL_KEYS),
            "plans": plans,
            "saved": saved,
            "items": payload["items"],
            "summary": payload["summary"],
        }

    def delete_prediction(self, pid: Any) -> dict[str, Any]:
        """按记录 ID 删除一条预测留档（连同其全部投注单与结算结果）。"""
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
    def _prediction_filters(issue: Any = None, model: Any = None, evaluated: Any = None, source: Any = None, pid: Any = None):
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
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        return where, params

    def _prediction_rows(self, issue: Any = None, model: Any = None, evaluated: Any = None, source: Any = None, pid: Any = None):
        self._evaluate_saved()
        where, params = self._prediction_filters(issue=issue, model=model, evaluated=evaluated, source=source, pid=pid)
        return self.conn.execute(
            f"SELECT * FROM prediction_log{where} ORDER BY target_issue DESC, id DESC", params
        ).fetchall()

    def list_predictions(self, issue: Any = None, model: Any = None, evaluated: Any = None, source: Any = None, pid: Any = None) -> list[dict[str, Any]]:
        out = []
        for r in self._prediction_rows(issue=issue, model=model, evaluated=evaluated, source=source, pid=pid):
            tickets = json.loads(r["tickets_json"])
            out.append(
                {
                    "id": r["id"],
                    "target_issue": r["target_issue"],
                    "model": r["model"],
                    "model_name": MODEL_META.get(r["model"], {}).get("name", r["model"]),
                    "budget": r["budget"],
                    "special": bool(r["special"]),
                    "source": r["source"] or "manual",
                    "tickets_count": len(tickets),
                    "pick_reds": [int(x) for x in r["reds"].split(",")],
                    "pick_blue": int(r["blues"]),
                    "created_at": r["created_at"],
                    "evaluated": bool(r["evaluated"]),
                    "result": json.loads(r["result_json"]) if r["result_json"] else None,
                }
            )
        return out

    def predictions_payload(self, issue: Any = None, model: Any = None, evaluated: Any = None, source: Any = None, pid: Any = None) -> dict[str, Any]:
        items = self.list_predictions(issue=issue, model=model, evaluated=evaluated, source=source, pid=pid)
        settled = [it for it in items if it["evaluated"] and it["result"]]
        cost = payout = 0.0
        winning_tickets = 0
        win_records = 0
        tier_counts: Counter = Counter()
        for it in settled:
            res = it["result"]
            cost += float(res.get("cost") or 0)
            payout += float(res.get("total_payout") or 0)
            wt = int(res.get("winning_tickets") or 0)
            winning_tickets += wt
            if wt > 0:
                win_records += 1
            for k, v in (res.get("tier_counts") or {}).items():
                tier_counts[int(k)] += int(v)
        profit = payout - cost
        summary = {
            "total": len(items), "settled": len(settled), "pending": len(items) - len(settled),
            "cost": round(cost, 2), "payout": round(payout, 2), "profit": round(profit, 2),
            "roi": (profit / cost) if cost else 0.0,
            "winning_records": win_records, "winning_tickets": winning_tickets,
            "tier_counts": {str(k): v for k, v in sorted(tier_counts.items())},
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
        special = bool(r["special"])
        tickets_out: list[dict[str, Any]] = []
        for i, t in enumerate(tickets):
            reds = [int(x) for x in t["reds"]]
            blue = int(t["blue"])
            item: dict[str, Any] = {
                "no": i + 1, "reds": reds, "blue": blue, "cost": 2,
                "tier": 0, "tier_name": "待开奖", "prize": 0.0, "won": False, "pending": True,
            }
            if d is not None:
                tier, amt = self._ticket_tier_amount({"reds": reds, "blue": blue}, d, pm, special)
                item.update(
                    {
                        "tier": tier,
                        "tier_name": game.TIER_NAMES.get(tier, "未中奖") if tier else "未中奖",
                        "prize": round(amt, 2), "won": bool(tier), "pending": False,
                    }
                )
            tickets_out.append(item)
        res = json.loads(r["result_json"]) if r["result_json"] else None
        return {
            "id": r["id"], "target_issue": r["target_issue"], "model": r["model"],
            "model_name": MODEL_META.get(r["model"], {}).get("name", r["model"]),
            "budget": r["budget"], "special": special, "source": r["source"] or "manual",
            "tickets_count": len(tickets), "created_at": r["created_at"],
            "pick_reds": [int(x) for x in r["reds"].split(",")], "pick_blue": int(r["blues"]),
            "evaluated": bool(r["evaluated"]), "result": res, "tickets": tickets_out,
            "won_tickets": sum(1 for t in tickets_out if t["won"]),
            "won_payout": round(sum(t["prize"] for t in tickets_out), 2),
        }

    def predictions_csv(self, issue: Any = None, model: Any = None, evaluated: Any = None, source: Any = None, pid: Any = None) -> str:
        """导出当前筛选条件的全部留档记录（一条记录一行，含投注明细；UTF-8 BOM + CRLF）。"""
        rows = self._prediction_rows(issue=issue, model=model, evaluated=evaluated, source=source, pid=pid)
        buf = io.StringIO(newline="")
        writer = csv.writer(buf, lineterminator="\r\n")
        writer.writerow([
            "记录ID", "目标期号", "模型key", "模型名称", "来源", "预算(元)", "注数", "特别规定",
            "预测红球", "预测蓝球", "留档时间", "状态", "开奖期号", "开奖日期", "开奖红球", "开奖蓝球",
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
                f"{','.join(f'{int(x):02d}' for x in t['reds'])}+{int(t['blue']):02d}" for t in tickets
            )
            writer.writerow([
                r["id"], r["target_issue"], r["model"],
                MODEL_META.get(r["model"], {}).get("name", r["model"]),
                "手动方案" if (r["source"] or "manual") != "auto" else "全模型自动",
                r["budget"], len(tickets), "是" if r["special"] else "否",
                r["reds"], r["blues"], r["created_at"],
                "已结算" if r["evaluated"] and res else "待开奖",
                draw.get("code", ""), draw.get("date", ""),
                ",".join(f"{int(x):02d}" for x in draw.get("reds", [])),
                f"{int(draw['blue']):02d}" if draw.get("blue") else "",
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
            "记录ID", "目标期号", "算法模型", "投注序号", "红球1", "红球2", "红球3",
            "红球4", "红球5", "红球6", "蓝球", "金额(元)", "奖级", "奖金(元)", "是否中奖",
        ])
        for t in detail["tickets"]:
            reds = t["reds"]
            writer.writerow([
                detail["id"], detail["target_issue"], detail["model_name"], t["no"],
                *[f"{int(x):02d}" for x in reds], f"{int(t['blue']):02d}", 2,
                t["tier_name"], (round(t["prize"], 2) if not t["pending"] else ""),
                ("是" if t["won"] else "否") if not t["pending"] else "",
            ])
        return "\ufeff" + buf.getvalue()
