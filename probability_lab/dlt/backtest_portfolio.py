"""大乐透按预算（每期多注组合）的 walk-forward 回测：每期 1 注（¥2）→ 每期 N 注（如 ¥100 = 50 注）。

- 每期用当期模型概率构造 N 注互不相同的“均衡覆盖”组合（与智能选号页同一个 generate_portfolio）；
- 后区对子按模型分排序轮转：N ≥ 66 时覆盖全部 66 个后区对子，每期保底中 floor(N/66) 注七等奖（¥5/注）；
- 结算按每期真实规则时代映射奖级，奖金取当期官方基本投注单注奖金；
- 9 个模型各自在独立进程滚动运行（前 start_index 期只更新不评估）。
"""
from __future__ import annotations

import math
import multiprocessing
import os
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

from . import db, game
from .backtest import default_start_index, historical_avg_prizes, latest_fixed_map, tier_payout
from .models import ALL_KEYS, ENSEMBLE_KEY, MODEL_META, build_base_models, build_ensemble
from .portfolio import generate_portfolio

from ..paths import REPORT_DIR
SERIES_SAMPLE_EVERY = 25
DEFAULT_SEED = 20261226


def _quantile(sorted_vals: list[float], q: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = (len(sorted_vals) - 1) * q
    lo = int(math.floor(idx))
    hi = min(len(sorted_vals) - 1, lo + 1)
    frac = idx - lo
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


def _new_acc() -> dict[str, Any]:
    return {
        "n_draws": 0, "n_tickets": 0, "win_tickets": 0, "any_win_draws": 0, "profit_draws": 0,
        "breakeven_draws": 0,
        "tier_counts": {str(t): 0 for t in range(1, 8)},
        "tier_draws": {str(t): 0 for t in range(1, 8)},
        "best_tier_draws": {str(t): 0 for t in range(1, 8)},
        "payout_total": 0.0, "payouts": [], "cum_net": 0.0, "cum_roi_series": [],
    }


def _account_draw(acc: dict[str, Any], budget: int, tickets, draw, pm, avg_first, avg_second, code):
    era = draw.get("rules_era") or game.ERA_C
    poolmoney = draw.get("poolmoney")
    tiers_in_draw: set[int] = set()
    draw_payout = 0.0
    draw_wins = 0
    for t in tickets:
        f, b = game.evaluate_condition(t["fronts"], t["backs"], draw["fronts"], draw["backs"])
        era_tier = game.tier_for_condition(f, b, era)
        if not era_tier:
            continue
        tier_c = game.tier_for_condition(f, b, game.ERA_C)
        draw_wins += 1
        tiers_in_draw.add(tier_c)
        acc["tier_counts"][str(tier_c)] += 1
        draw_payout += tier_payout(era_tier, code, pm, era, poolmoney, avg_first, avg_second)
    acc["n_draws"] += 1
    acc["n_tickets"] += len(tickets)
    acc["win_tickets"] += draw_wins
    acc["payout_total"] += draw_payout
    acc["payouts"].append(draw_payout)
    acc["cum_net"] += draw_payout - budget
    if draw_wins:
        acc["any_win_draws"] += 1
        acc["best_tier_draws"][str(min(tiers_in_draw))] += 1
        for t in tiers_in_draw:
            acc["tier_draws"][str(t)] += 1
    if draw_payout > budget + 1e-9:
        acc["profit_draws"] += 1
    elif abs(draw_payout - budget) <= 1e-9:
        acc["breakeven_draws"] += 1
    if acc["n_draws"] % SERIES_SAMPLE_EVERY == 0:
        acc["cum_roi_series"].append({"k": acc["n_draws"], "issue": code, "v": acc["cum_net"] / (budget * acc["n_draws"])})


def _summarize(key: str, acc: dict[str, Any], budget: int) -> dict[str, Any]:
    n = max(1, acc["n_draws"])
    cost_total = budget * acc["n_draws"]
    payouts_sorted = sorted(acc["payouts"])
    meta = MODEL_META[key]
    return {
        "key": key, "name": meta["name"], "family": meta["family"], "color": meta["color"],
        "n_draws": acc["n_draws"], "tickets_per_draw": budget // game.TICKET_PRICE, "cost_total": cost_total,
        "draw_hit_rate": acc["any_win_draws"] / n, "any_win_draws": acc["any_win_draws"],
        "avg_winning_tickets": acc["win_tickets"] / n, "winning_tickets_total": acc["win_tickets"],
        "ticket_win_rate": acc["win_tickets"] / max(1, acc["n_tickets"]),
        "tier_counts": acc["tier_counts"], "tier_draws": acc["tier_draws"], "best_tier_draws": acc["best_tier_draws"],
        "payout_total": acc["payout_total"],
        "roi": (acc["payout_total"] - cost_total) / cost_total if cost_total else 0.0,
        "avg_payout_per_draw": acc["payout_total"] / n, "net_per_draw": acc["payout_total"] / n - budget,
        "profit_draws": acc["profit_draws"], "profit_draw_rate": acc["profit_draws"] / n,
        "breakeven_draws": acc["breakeven_draws"],
        "payout_min": payouts_sorted[0] if payouts_sorted else 0.0,
        "payout_median": _quantile(payouts_sorted, 0.5), "payout_p10": _quantile(payouts_sorted, 0.1),
        "payout_p90": _quantile(payouts_sorted, 0.9), "payout_max": payouts_sorted[-1] if payouts_sorted else 0.0,
        "cum_roi_series": acc["cum_roi_series"],
    }


def _worker(task: dict[str, Any]) -> dict[str, Any]:
    key = task["key"]
    draws = task["draws"]
    prizes_map = task["prizes_map"]
    start_index = task["start_index"]
    budget = task["budget"]
    seed = task["seed"]
    avg_first = task["avg_first"]
    avg_second = task["avg_second"]
    n_tickets = budget // game.TICKET_PRICE

    model: Any = build_ensemble() if key == ENSEMBLE_KEY else build_base_models()[key]
    for d in draws[:start_index]:
        model.update(d["fronts"], d["backs"])

    acc = _new_acc()
    for i in range(start_index, len(draws)):
        d = draws[i]
        pf, pb = model.probs()
        port = generate_portfolio(n_tickets, pf, pb, seed=seed)
        _account_draw(acc, budget, port["tickets"], d, prizes_map.get(d["code"], {}), avg_first, avg_second, d["code"])
        model.update(d["fronts"], d["backs"])
    return _summarize(key, acc, budget)


def _theory(budget: int, avg_first: float, avg_second: float, fixed_map: dict[int, int]) -> dict[str, Any]:
    n = budget // game.TICKET_PRICE
    ways = game.WINNING_WAYS_C
    p_any_ticket = ways / game.TOTAL_COMBOS
    ev = game.ev_per_ticket(avg_first, avg_second, fixed_map, append=False)
    return {
        "tickets_per_draw": n,
        "any_prize_per_ticket": p_any_ticket,
        "any_prize_per_draw_independent": 1.0 - (1.0 - p_any_ticket) ** n,
        "expected_winning_tickets_per_draw": n * p_any_ticket,
        "expected_tier_counts_per_draw": {str(t): n * game.TIER_WAYS_C[t] / game.TOTAL_COMBOS for t in range(1, 8)},
        "ev_per_ticket": ev,
        "expected_payout_per_draw": n * ev,
        "expected_roi": (n * ev - budget) / budget,
        "guaranteed_min_payout": 5 * (n // 66) if n >= 66 else 0,
        "guaranteed_note": (
            f"后区对子全覆盖：每期至少 {n // 66} 注后区 2 码全中（七等奖 ¥5/注），保底奖金 ¥{5 * (n // 66)}；每期成本 ¥{budget}，保底净亏 ¥{budget - 5 * (n // 66)}"
            if n >= 66
            else f"每期 {n} 注只覆盖 {min(n, 66)}/66 个后区对子，不保证每期都中奖；覆盖全部 66 个后区对子需 66 注 / ¥132"
        ),
    }


def run_portfolio_backtest(
    draws: list[dict[str, Any]] | None = None,
    prizes_map: dict[str, dict[int, dict[str, Any]]] | None = None,
    budget: int = 100,
    start_index: int | None = None,
    seed: int = DEFAULT_SEED,
    avg_first: float | None = None,
    avg_second: float | None = None,
    workers: int | None = None,
) -> dict[str, Any]:
    t0 = time.time()
    budget = int(budget)
    if budget < game.TICKET_PRICE or budget % game.TICKET_PRICE != 0:
        raise ValueError("预算必须是 ≥2 的偶数（单注 2 元，非追加）")
    if budget // 2 > 200:
        raise ValueError("组合回测单期上限 200 注（¥400），更大预算请用智能选号 / 加注模拟")
    if draws is None or prizes_map is None:
        conn = db.connect()
        draws = db.get_draws(conn)
        prizes_map = db.get_prizes_map(conn)
    if not draws:
        raise RuntimeError("没有大乐透开奖数据，请先运行 scripts/fetch_dlt.py")
    if start_index is None:
        start_index = default_start_index(draws)
    start_index = max(50, min(int(start_index), len(draws) - 100))
    if avg_first is None or avg_second is None:
        a1, a2 = historical_avg_prizes(prizes_map)
        avg_first = avg_first or a1
        avg_second = avg_second or a2
    fixed_map = latest_fixed_map(draws, prizes_map)

    tasks = [
        {"key": k, "draws": draws, "prizes_map": prizes_map, "start_index": start_index, "budget": budget,
         "seed": seed, "avg_first": avg_first, "avg_second": avg_second}
        for k in ALL_KEYS
    ]
    n_workers = workers or min(len(tasks), max(1, (os.cpu_count() or 4)))
    ctx = multiprocessing.get_context("spawn")
    with ProcessPoolExecutor(max_workers=n_workers, mp_context=ctx) as ex:
        models = list(ex.map(_worker, tasks))

    eval_count = len(draws) - start_index
    return {
        "generated_at": db.now_iso(),
        "game": "dlt",
        "kind": "portfolio",
        "source": "中国体彩网大乐透开奖数据 + walk-forward 滚动回测（每期多注均衡覆盖组合）",
        "budget": budget,
        "tickets_per_draw": budget // game.TICKET_PRICE,
        "seed": seed,
        "eval_start": draws[start_index]["code"],
        "eval_end": draws[-1]["code"],
        "eval_count": eval_count,
        "warmup_draws": start_index,
        "total_draws": len(draws),
        "avg_first": round(avg_first, 1),
        "avg_second": round(avg_second, 1),
        "fixed_map": {str(k): v for k, v in fixed_map.items()},
        "theory": _theory(budget, avg_first, avg_second, fixed_map),
        "models": models,
        "elapsed_sec": round(time.time() - t0, 2),
    }


def report_path(budget: int) -> Path:
    return REPORT_DIR / f"dlt_backtest_portfolio_{int(budget)}.json"


def main() -> None:
    import argparse
    import json

    parser = argparse.ArgumentParser(description="大乐透每期 N 注组合的 walk-forward 回测")
    parser.add_argument("--budget", type=int, default=100, help="每期预算（元），默认 100")
    parser.add_argument("--workers", type=int, default=None)
    args = parser.parse_args()

    result = run_portfolio_backtest(budget=args.budget, workers=args.workers)
    path = report_path(args.budget)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    conn = db.connect()
    db.init_db(conn)
    db.set_cache(conn, f"dlt_backtest_portfolio_v1:{args.budget}", result)

    th = result["theory"]
    print(f"组合回测完成：每期 {result['tickets_per_draw']} 注 / ¥{result['budget']}，{result['eval_start']} ~ {result['eval_end']}，"
          f"共 {result['eval_count']} 期，耗时 {result['elapsed_sec']}s")
    print(f"理论：每期中奖注数期望 {th['expected_winning_tickets_per_draw']:.2f} · 期望返还 ¥{th['expected_payout_per_draw']:.2f} · "
          f"期望回报率 {th['expected_roi']:.1%} · {th['guaranteed_note']}")
    for m in result["models"]:
        print(f"{m['name']:<14}{m['draw_hit_rate']:>9.1%}{m['avg_winning_tickets']:>9.2f}{m['ticket_win_rate']:>9.2%}"
              f"{m['avg_payout_per_draw']:>11.2f}{m['net_per_draw']:>9.2f}{m['roi']:>9.1%}{m['profit_draw_rate']:>9.2%}")


if __name__ == "__main__":
    main()