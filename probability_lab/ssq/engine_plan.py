"""Service 方案类方法：预算校验、投注方案生成与蒙特卡洛、洞察文案、加注曲线。"""
from __future__ import annotations

from typing import Any

from . import game
from .engine_common import CURVE_BUDGETS, DEFAULT_SEED, MAX_BUDGET, ServiceError
from .models import ALL_KEYS, ENSEMBLE_KEY
from .portfolio import generate_portfolio


class PlanMixin:
    # ------------------------------------------------------------------ 方案与加注曲线
    @staticmethod
    def _validate_budget(budget: Any) -> int:
        try:
            b = int(budget)
        except (TypeError, ValueError):
            raise ServiceError("预算必须是数字")
        if b != budget and not (isinstance(budget, str) and budget.strip().isdigit()):
            number = float(budget)
            if not number.is_integer():
                raise ServiceError("预算必须为整数元")
        if b < 2:
            raise ServiceError("预算至少 2 元（1 注）")
        if b > MAX_BUDGET:
            raise ServiceError(f"单次方案演示上限为 {MAX_BUDGET} 元，更大金额可按相同规则分批")
        if b % 2 != 0:
            raise ServiceError("单注 2 元，预算必须为 2 的倍数")
        return b

    def plan(
        self,
        model_key: str = ENSEMBLE_KEY,
        budget: Any = 100,
        special: bool = False,
        seed: int = DEFAULT_SEED,
        n_sim: int | None = None,
    ) -> dict[str, Any]:
        budget_i = self._validate_budget(budget)
        if model_key not in ALL_KEYS:
            raise ServiceError(f"未知模型: {model_key}")
        special = bool(special)
        n_tickets = budget_i // 2
        pr, pb = self.get_probs(model_key)
        vary_first = seed != DEFAULT_SEED
        pf = generate_portfolio(n_tickets, pr, pb, seed=seed, vary_first=vary_first)
        tickets = pf["tickets"]
        stats = pf["stats"]
        if n_sim is None:
            n_sim = 16000 if n_tickets <= 120 else (10000 if n_tickets <= 500 else 6000)
        n_sim = max(1000, min(int(n_sim), 60000))
        sim = game.simulate_portfolio(
            tickets, n_sim=n_sim, special=special, avg_first=self.avg_first, avg_second=self.avg_second, seed=seed
        )
        cost = budget_i
        ev_ticket = game.ev_per_ticket(self.avg_first, self.avg_second, special)
        expected_return = n_tickets * ev_ticket
        return_rate = expected_return / cost
        all_blues = stats["all_blues_covered"]
        blue_counts = [stats["blue_counts"][str(b)] for b in range(1, 17)]
        min_blue_count = min(blue_counts) if all_blues else 0
        guaranteed_min = 5 * min_blue_count if all_blues else 0
        if all_blues:
            p_any = 1.0
        elif n_tickets == 1:
            p_any = (game.WINNING_WAYS_SPECIAL if special else game.WINNING_WAYS_STD) / game.TOTAL_COMBOS
        else:
            p_any = sim["p_any"]
        p_any_mc = sim["p_any"]
        p_first = game.first_prize_prob(n_tickets)
        p_second = game.second_prize_prob(n_tickets)
        p_third = min(1.0, n_tickets * game.TIER_WAYS[3] / game.TOTAL_COMBOS)
        model = self.model_payload(model_key)
        enriched = [{"no": i + 1, "reds": t["reds"], "blue": t["blue"]} for i, t in enumerate(tickets)]
        insights = self._build_insights(
            budget_i, n_tickets, stats, guaranteed_min, min_blue_count, p_any, p_any_mc, sim, ev_ticket,
            expected_return, return_rate, special, n_sim, p_first, p_second,
        )
        return {
            "model_key": model_key,
            "model": model,
            "budget": budget_i,
            "tickets_count": n_tickets,
            "special": special,
            "next_draw": self.next_draw,
            "avg_first": self.avg_first,
            "avg_second": self.avg_second,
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
                "guaranteed_all_blues": all_blues,
                "guaranteed_min_prize": guaranteed_min,
                "min_blue_count": min_blue_count,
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
        self, budget, n, stats, guaranteed_min, min_blue_count, p_any, p_any_mc, sim, ev_ticket,
        expected_return, return_rate, special, n_sim, p_first, p_second,
    ) -> list[dict[str, str]]:
        out = []
        out.append(
            {
                "kind": "coverage",
                "title": f"{budget} 元 = {n} 注互不相同的单式票",
                "text": (
                    f"红球覆盖 {stats['red_coverage']}/33 个（{stats['pairs_covered']}/528 个红球对子），"
                    f"蓝球覆盖 {stats['blue_coverage']}/16 个。"
                ),
            }
        )
        if stats["all_blues_covered"]:
            out.append(
                {
                    "kind": "guarantee",
                    "title": f"全蓝覆盖：必中至少 ¥{guaranteed_min}",
                    "text": (
                        f"16 个蓝球全部覆盖（最少的蓝球也买了 {min_blue_count} 注）。无论开奖号码是什么，"
                        f"至少有一注命中蓝球，获得六等奖 ¥5；但投入 ¥{budget}，保底仍净亏 ¥{budget - guaranteed_min}。"
                    ),
                }
            )
        else:
            out.append(
                {
                    "kind": "chance",
                    "title": f"至少中一个奖的概率约 {p_any:.1%}",
                    "text": (
                        f"蓝球只覆盖 {stats['blue_coverage']}/16；{n} 注互不相同的单式票至少中一个奖的概率约 {p_any:.2%}"
                        + (f"（蒙特卡洛 {n_sim} 次模拟估算）。" if n > 1 else "（单注精确值）。")
                        + ("覆盖全部 16 个蓝球需要 16 注 / 32 元，届时中奖概率为 100%。" if stats["blue_coverage"] < 16 else "")
                    ),
                }
            )
        net = expected_return - budget
        net_text = f"-¥{abs(net):.2f}" if net < 0 else f"+¥{net:.2f}"
        out.append(
            {
                "kind": "expected",
                "title": f"期望返还 ¥{expected_return:.2f}，期望净收益 {net_text}",
                "text": (
                    f"按 2013 年以来一、二等奖实际单注均值估算，每注期望返还 ¥{ev_ticket:.3f}，"
                    f"期望返还率 {return_rate:.1%}。投入越多，期望亏损等比例放大。"
                ),
            }
        )
        out.append(
            {
                "kind": "profit",
                "title": f"模拟盈利概率 {sim['p_profit']:.2%}，回本概率 {sim['p_breakeven']:.2%}",
                "text": (
                    f"模拟 {n_sim} 次开奖，奖金超过成本（¥{budget}）的比例为 {sim['p_profit']:.2%}；"
                    f"头奖概率约 1/{int(round(1 / p_first)) if p_first > 0 else '—'}，二等奖概率约 1/{int(round(1 / p_second)) if p_second > 0 else '—'}。"
                ),
            }
        )
        out.append(
            {
                "kind": "honest",
                "title": "理性提示",
                "text": (
                    "选号模型只改变号码组合的分布与覆盖均衡度，不能改变独立随机摇奖的每注概率；"
                    "只有“多买互不相同的注数”能线性提高命中概率，但同时等比例增加成本，长期期望仍为负。"
                    + ("当前按特别规定（含福运奖）演算。" if special else "")
                ),
            }
        )
        return out

    def stake_curve(self, model_key: str = ENSEMBLE_KEY, special: bool = False) -> dict[str, Any]:
        if model_key not in ALL_KEYS:
            raise ServiceError(f"未知模型: {model_key}")
        special = bool(special)
        key = (model_key, special)
        if key in self._curve_cache:
            return self._curve_cache[key]
        pr, pb = self.get_probs(model_key)
        ev_ticket = game.ev_per_ticket(self.avg_first, self.avg_second, special)
        points = []
        for b in CURVE_BUDGETS:
            n = b // 2
            pf = generate_portfolio(n, pr, pb, seed=DEFAULT_SEED)
            tickets = pf["tickets"]
            all_blues = bool(pf["stats"]["all_blues_covered"])
            sim = game.simulate_portfolio(
                tickets, n_sim=8000, special=special, avg_first=self.avg_first, avg_second=self.avg_second,
                seed=DEFAULT_SEED,
            )
            if all_blues:
                p_any = 1.0
            elif n == 1:
                p_any = (game.WINNING_WAYS_SPECIAL if special else game.WINNING_WAYS_STD) / game.TOTAL_COMBOS
            else:
                p_any = sim["p_any"]
            points.append(
                {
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
                    "guaranteed": all_blues,
                    "sim_mean_payout": sim["mean_payout"],
                }
            )
        result = {
            "model_key": model_key,
            "special": special,
            "ev_per_ticket": ev_ticket,
            "return_rate": ev_ticket / 2,
            "points": points,
            "max_budget": MAX_BUDGET,
            "n_sim": 8000,
        }
        self._curve_cache[key] = result
        return result
