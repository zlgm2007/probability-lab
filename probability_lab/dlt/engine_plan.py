"""大乐透 Service 方案类方法：预算校验、投注方案生成与蒙特卡洛、洞察文案、加注曲线。

预算规则：
- 非追加：单注 2 元，预算须为 2 的倍数；
- 追加：单注 3 元（基本 2 元 + 追加 1 元），预算须为 3 的倍数；仅一、二等奖追加奖金 = 基本奖金 × 80%。
"""
from __future__ import annotations

from typing import Any

from . import game
from .engine_common import (
    CURVE_BUDGETS_APPEND,
    CURVE_BUDGETS_STD,
    DEFAULT_SEED,
    MAX_BUDGET,
    ServiceError,
)
from .models import ALL_KEYS, ENSEMBLE_KEY
from .portfolio import BACK_PAIRS_TOTAL, generate_portfolio


class PlanMixin:
    # ------------------------------------------------------------------ 预算校验
    @staticmethod
    def _validate_budget(budget: Any, appended: bool = False) -> int:
        unit = game.ticket_cost(bool(appended))
        try:
            b = int(budget)
        except (TypeError, ValueError):
            raise ServiceError("预算必须是数字")
        if b != budget and not (isinstance(budget, str) and budget.strip().isdigit()):
            number = float(budget)
            if not number.is_integer():
                raise ServiceError("预算必须为整数元")
        if b < unit:
            raise ServiceError(f"预算至少 {unit} 元（1 注）")
        if b > MAX_BUDGET:
            raise ServiceError(f"单次方案演示上限为 {MAX_BUDGET} 元，更大金额可按相同规则分批")
        if b % unit != 0:
            if appended:
                raise ServiceError("追加投注单注 3 元，预算必须为 3 的倍数（如 30、99、198）")
            raise ServiceError("单注 2 元，预算必须为 2 的倍数")
        return b

    # ------------------------------------------------------------------ 方案
    def plan(
        self,
        model_key: str = ENSEMBLE_KEY,
        budget: Any = 100,
        appended: bool = False,
        seed: int = DEFAULT_SEED,
        n_sim: int | None = None,
    ) -> dict[str, Any]:
        appended = bool(appended)
        unit = game.ticket_cost(appended)
        budget_i = self._validate_budget(budget, appended)
        if model_key not in ALL_KEYS:
            raise ServiceError(f"未知模型: {model_key}")
        n_tickets = budget_i // unit
        pf_probs, pb_probs = self.get_probs(model_key)
        vary_first = seed != DEFAULT_SEED
        pf = generate_portfolio(n_tickets, pf_probs, pb_probs, seed=seed, vary_first=vary_first)
        tickets = pf["tickets"]
        stats = pf["stats"]
        if n_sim is None:
            n_sim = 16000 if n_tickets <= 120 else (10000 if n_tickets <= 500 else 6000)
        n_sim = max(1000, min(int(n_sim), 60000))
        sim = game.simulate_portfolio(
            tickets, n_sim=n_sim, append=appended, avg_first=self.avg_first, avg_second=self.avg_second,
            fixed_map=self.fixed_map, seed=seed,
        )
        cost = budget_i
        ev_ticket = game.ev_per_ticket(self.avg_first, self.avg_second, self.fixed_map, append=appended)
        expected_return = n_tickets * ev_ticket
        return_rate = expected_return / cost
        all_pairs = stats["all_back_pairs_covered"]
        min_pair_count = n_tickets // BACK_PAIRS_TOTAL if n_tickets >= BACK_PAIRS_TOTAL else 0
        guaranteed_min = 5 * min_pair_count if all_pairs else 0
        if all_pairs:
            p_any = 1.0
        elif n_tickets == 1:
            p_any = game.WINNING_WAYS_C / game.TOTAL_COMBOS
        else:
            p_any = sim["p_any"]
        p_any_mc = sim["p_any"]
        p_first = game.first_prize_prob(n_tickets)
        p_second = game.second_prize_prob(n_tickets)
        p_third = game.third_prize_prob(n_tickets)
        model = self.model_payload(model_key)
        enriched = [{"no": i + 1, "fronts": t["fronts"], "backs": t["backs"]} for i, t in enumerate(tickets)]
        insights = self._build_insights(
            budget_i, n_tickets, stats, guaranteed_min, min_pair_count, p_any, p_any_mc, sim, ev_ticket,
            expected_return, return_rate, appended, n_sim, p_first, p_second,
        )
        return {
            "game": "dlt",
            "model_key": model_key,
            "model": model,
            "budget": budget_i,
            "tickets_count": n_tickets,
            "appended": appended,
            "unit_cost": unit,
            "next_draw": self.next_draw,
            "avg_first": self.avg_first,
            "avg_second": self.avg_second,
            "fixed_map": {str(k): v for k, v in self.fixed_map.items()},
            "ev_per_ticket": ev_ticket,
            "metrics": {
                "cost": cost,
                "expected_return": expected_return,
                "expected_profit": expected_return - cost,
                "expected_loss": cost - expected_return,
                "return_rate": return_rate,
                "p_any": p_any,
                "p_any_mc": p_any_mc,
                "p_profit": sim["p_profit"],
                "p_breakeven": sim["p_breakeven"],
                "p_first": p_first,
                "p_second": p_second,
                "p_third_approx": p_third,
                "guaranteed_all_back_pairs": all_pairs,
                "guaranteed_min_prize": guaranteed_min,
                "min_back_pair_count": min_pair_count,
                "n_sim": n_sim,
                "median_payout": sim["median_payout"],
                "p90_payout": sim["p90_payout"],
                "p99_payout": sim["p99_payout"],
                "max_payout": sim["max_payout"],
                "sim_mean_payout": sim["mean_payout"],
                "tier_any_prob": sim["tier_any_prob"],
                "tier_ticket_prob": sim["tier_ticket_prob"],
            },
            "portfolio": stats,
            "tickets": enriched,
            "insights": insights,
            "seed": seed,
        }

    def _build_insights(
        self, budget, n, stats, guaranteed_min, min_pair_count, p_any, p_any_mc, sim, ev_ticket,
        expected_return, return_rate, appended, n_sim, p_first, p_second,
    ) -> list[dict[str, str]]:
        out = []
        out.append({
            "kind": "coverage",
            "title": f"{budget} 元 = {n} 注互不相同的单式票{('（追加投注）' if appended else '')}",
            "text": (
                f"前区覆盖 {stats['front_coverage']}/35 个（{stats['pairs_covered']}/{stats['pairs_total']} 个前区对子），"
                f"后区覆盖 {stats['back_coverage']}/12 个号码、{stats['back_pairs_covered']}/{stats['back_pairs_total']} 个后区对子。"
            ),
        })
        if stats["all_back_pairs_covered"]:
            out.append({
                "kind": "guarantee",
                "title": f"后区对子全覆盖：必中至少 ¥{guaranteed_min}",
                "text": (
                    f"12 选 2 共 66 个后区对子已全部覆盖（每个对子至少买了 {min_pair_count} 注）。无论开奖后区是哪两个号码，"
                    f"必有 {min_pair_count} 注后区 2 码全中（至少七等奖 ¥5/注，追加投注对七等奖无加成）；"
                    f"但投入 ¥{budget}，保底仍净亏 ¥{budget - guaranteed_min}。"
                ),
            })
        else:
            out.append({
                "kind": "chance",
                "title": f"至少中一个奖的概率约 {p_any:.1%}",
                "text": (
                    f"后区只覆盖 {stats['back_pairs_covered']}/66 个对子；{n} 注互不相同的单式票至少中一个奖的概率约 {p_any:.2%}"
                    + (f"（蒙特卡洛 {n_sim} 次模拟估算）。" if n > 1 else "（单注精确值）。")
                    + ("覆盖全部 66 个后区对子需要 66 注 / 132 元（追加 198 元），届时中奖概率为 100%（保底七等奖 ¥5）。"
                       if stats["back_pairs_covered"] < 66 else "")
                ),
            })
        net = expected_return - budget
        net_text = f"-¥{abs(net):.2f}" if net < 0 else f"+¥{net:.2f}"
        out.append({
            "kind": "expected",
            "title": f"期望返还 ¥{expected_return:.2f}，期望净收益 {net_text}",
            "text": (
                f"按近 300 期一、二等奖实际单注均值与当前固定奖表估算，每注期望返还 ¥{ev_ticket:.3f}，"
                f"期望返还率 {return_rate:.1%}。投入越多，期望亏损等比例放大。"
            ),
        })
        out.append({
            "kind": "profit",
            "title": f"模拟盈利概率 {sim['p_profit']:.2%}，回本概率 {sim['p_breakeven']:.2%}",
            "text": (
                f"模拟 {n_sim} 次开奖，奖金超过成本（¥{budget}）的比例为 {sim['p_profit']:.2%}；"
                f"头奖概率约 1/{int(round(1 / p_first)) if p_first > 0 else '—'}，二等奖概率约 1/{int(round(1 / p_second)) if p_second > 0 else '—'}。"
            ),
        })
        out.append({
            "kind": "honest",
            "title": "理性提示",
            "text": (
                "选号模型只改变号码组合的分布与覆盖均衡度，不能改变独立随机摇奖的每注概率；"
                "只有“多买互不相同的注数”能线性提高命中概率，但同时等比例增加成本，长期期望仍为负。"
                + ("当前为追加投注：每注 3 元，仅一、二等奖奖金 ×1.8，三~七等奖固定奖不变。" if appended else "")
            ),
        })
        return out

    # ------------------------------------------------------------------ 加注模拟曲线
    def stake_curve(self, model_key: str = ENSEMBLE_KEY, appended: bool = False) -> dict[str, Any]:
        if model_key not in ALL_KEYS:
            raise ServiceError(f"未知模型: {model_key}")
        appended = bool(appended)
        key = (model_key, appended)
        if key in self._curve_cache:
            return self._curve_cache[key]
        unit = game.ticket_cost(appended)
        budgets = CURVE_BUDGETS_APPEND if appended else CURVE_BUDGETS_STD
        pf_probs, pb_probs = self.get_probs(model_key)
        ev_ticket = game.ev_per_ticket(self.avg_first, self.avg_second, self.fixed_map, append=appended)
        points = []
        for b in budgets:
            n = b // unit
            pf = generate_portfolio(n, pf_probs, pb_probs, seed=DEFAULT_SEED)
            tickets = pf["tickets"]
            all_pairs = bool(pf["stats"]["all_back_pairs_covered"])
            sim = game.simulate_portfolio(
                tickets, n_sim=8000, append=appended, avg_first=self.avg_first, avg_second=self.avg_second,
                fixed_map=self.fixed_map, seed=DEFAULT_SEED,
            )
            if all_pairs:
                p_any = 1.0
            elif n == 1:
                p_any = game.WINNING_WAYS_C / game.TOTAL_COMBOS
            else:
                p_any = sim["p_any"]
            points.append({
                "budget": b,
                "tickets": n,
                "expected_return": n * ev_ticket,
                "expected_loss": b - n * ev_ticket,
                "return_rate": (n * ev_ticket) / b,
                "p_any": p_any,
                "p_any_mc": sim["p_any"],
                "p_profit": sim["p_profit"],
                "p_breakeven": sim["p_breakeven"],
                "p_first": game.first_prize_prob(n),
                "guaranteed": all_pairs,
                "guaranteed_min": 5 * (n // BACK_PAIRS_TOTAL) if all_pairs else 0,
                "sim_mean_payout": sim["mean_payout"],
            })
        result = {
            "game": "dlt",
            "model_key": model_key,
            "appended": appended,
            "unit_cost": unit,
            "ev_per_ticket": ev_ticket,
            "return_rate": ev_ticket / unit,
            "points": points,
            "max_budget": MAX_BUDGET,
            "n_sim": 8000,
            "guarantee_budget": 198 if appended else 132,
            "guarantee_tickets": BACK_PAIRS_TOTAL,
        }
        self._curve_cache[key] = result
        return result