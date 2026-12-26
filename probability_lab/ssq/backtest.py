"""滚动（walk-forward）回测：逐期预测下一期，再揭示当期开奖，严格不使用未来数据。"""
from __future__ import annotations

import json
import math
import time

from . import db, game
from .models import (
    ALL_KEYS,
    BASE_KEYS,
    ENSEMBLE_KEY,
    MODEL_META,
    AdaptiveEnsemble,
    build_base_models,
    build_ensemble,
    rank_numbers,
)

from ..paths import REPORT_DIR

REPORT_PATH = REPORT_DIR / "backtest.json"

# 红球 Top6 命中数的理论分布（超几何分布 N=33, K=6, n=6）
RED_MEAN = 6 * 6 / 33
RED_VAR = 6 * (6 / 33) * (27 / 33) * (27 / 32)
RED_SIGMA = math.sqrt(RED_VAR)
BLUE_RATE = 1 / 16
LL_UNIFORM_RED = 6 * math.log(33 / 6)
LL_UNIFORM_BLUE = math.log(16)


def _two_sided_p(z: float) -> float:
    return math.erfc(abs(z) / math.sqrt(2.0))


def _new_acc() -> dict[str, Any]:
    return {
        "n": 0,
        "red_hits_sum": 0,
        "red_hits_sq": 0,
        "blue_hits": 0,
        "any_prize": 0,
        "tier_counts": {str(t): 0 for t in range(1, 8)},
        "payout_total": 0.0,
        "ll_red": 0.0,
        "ll_blue": 0.0,
        "cum_net": 0.0,
        "cum_roi_series": [],
    }


def _account(acc: dict[str, Any], code: str, reds, blue, probs, actual_reds, actual_blue, prize_map, avg_first, avg_second, special):
    pr, pb = probs
    top_reds = rank_numbers(pr)[:6]
    top_blue = rank_numbers(pb)[0]
    hits = len(set(top_reds) & set(actual_reds))
    bhit = 1 if top_blue == actual_blue else 0
    tier = game.evaluate_ticket(top_reds, top_blue, actual_reds, actual_blue, special)
    payout = 0.0
    if tier:
        if tier == 1:
            stored = (prize_map.get(code, {}).get(1) or {}).get("money") or 0
            payout = stored if stored > 0 else avg_first
        elif tier == 2:
            stored = (prize_map.get(code, {}).get(2) or {}).get("money") or 0
            payout = stored if stored > 0 else avg_second
        elif tier in game.FIXED_PRIZE:
            payout = float(game.FIXED_PRIZE[tier])
        acc["tier_counts"][str(tier)] += 1
        acc["any_prize"] += 1
    acc["n"] += 1
    acc["red_hits_sum"] += hits
    acc["red_hits_sq"] += hits * hits
    acc["blue_hits"] += bhit
    acc["payout_total"] += payout
    acc["cum_net"] += payout - game.TICKET_PRICE
    for r in actual_reds:
        acc["ll_red"] += -math.log(max(pr[r - 1], 1e-12))
    acc["ll_blue"] += -math.log(max(pb[actual_blue - 1], 1e-12))


def _summarize(key: str, acc: dict[str, Any], avg_first: float, avg_second: float) -> dict[str, Any]:
    n = max(1, acc["n"])
    red_avg = acc["red_hits_sum"] / n
    red_se = RED_SIGMA / math.sqrt(n)
    red_z = (red_avg - RED_MEAN) / red_se
    blue_rate = acc["blue_hits"] / n
    blue_se = math.sqrt(BLUE_RATE * (1 - BLUE_RATE) / n)
    blue_z = (blue_rate - BLUE_RATE) / blue_se
    sample_var = max(0.0, acc["red_hits_sq"] / n - red_avg * red_avg)
    cost = game.TICKET_PRICE * n
    meta = MODEL_META[key]
    return {
        "key": key,
        "name": meta["name"],
        "family": meta["family"],
        "color": meta["color"],
        "n": acc["n"],
        "red_avg_hits": red_avg,
        "red_sample_sd": math.sqrt(sample_var),
        "red_z": red_z,
        "red_p": _two_sided_p(red_z),
        "blue_hit_rate": blue_rate,
        "blue_z": blue_z,
        "blue_p": _two_sided_p(blue_z),
        "any_prize_rate": acc["any_prize"] / n,
        "tier_counts": acc["tier_counts"],
        "payout_total": acc["payout_total"],
        "roi": (acc["payout_total"] - cost) / cost,
        "return_per_ticket": acc["payout_total"] / n,
        "ll_red": acc["ll_red"] / n,
        "ll_blue": acc["ll_blue"] / n,
        "ll_red_uniform": LL_UNIFORM_RED,
        "ll_blue_uniform": LL_UNIFORM_BLUE,
        "cum_roi_series": acc["cum_roi_series"],
    }


def run_backtest(
    draws: list[dict[str, Any]] | None = None,
    prizes_map: dict[str, dict[int, dict[str, Any]]] | None = None,
    start_index: int = 300,
    special: bool = False,
    avg_first: float | None = None,
    avg_second: float | None = None,
    sample_every: int = 25,
    weight_every: int = 20,
) -> dict[str, Any]:
    t0 = time.time()
    if draws is None or prizes_map is None:
        conn = db.connect()
        draws = db.get_draws(conn)
        prizes_map = db.get_prizes_map(conn)
    if not draws:
        raise RuntimeError("没有开奖数据，请先运行 scripts/fetch_ssq.py")
    start_index = max(50, min(start_index, len(draws) - 100))
    if avg_first is None or avg_second is None:
        a1, a2 = historical_avg_prizes(prizes_map)
        avg_first = avg_first or a1
        avg_second = avg_second or a2

    # 独立评估的 8 个基础模型 + 独立维护的集成模型（使用另一套基础模型实例）
    standalone = build_base_models()
    ensemble = build_ensemble()
    accs: dict[str, dict[str, Any]] = {k: _new_acc() for k in ALL_KEYS}
    weight_history: list[dict[str, Any]] = []
    eval_count = 0

    for i, d in enumerate(draws):
        reds, blue, code = d["reds"], d["blue"], d["code"]
        if i >= start_index:
            eval_count += 1
            for k, m in standalone.items():
                _account(accs[k], code, reds, blue, m.probs(), reds, blue, prizes_map, avg_first, avg_second, special)
            _account(accs[ENSEMBLE_KEY], code, reds, blue, ensemble.probs(), reds, blue, prizes_map, avg_first, avg_second, special)
        for m in standalone.values():
            m.update(reds, blue)
        ensemble.update(reds, blue, issue=code, record=False)

        if i >= start_index:
            if eval_count % sample_every == 0 or i == len(draws) - 1:
                for k in ALL_KEYS:
                    a = accs[k]
                    a["cum_roi_series"].append(
                        {"k": eval_count, "issue": code, "v": a["cum_net"] / (game.TICKET_PRICE * eval_count)}
                    )
            if eval_count % weight_every == 0 or i == len(draws) - 1:
                weight_history.append(
                    {"issue": code, "k": eval_count, "weights": {k: round(v, 5) for k, v in ensemble.weights.items()}}
                )

    models = [_summarize(k, accs[k], avg_first, avg_second) for k in ALL_KEYS]
    result = {
        "generated_at": db.now_iso(),
        "source": "中国福彩网开奖数据 + walk-forward 滚动回测",
        "eval_start": draws[start_index]["code"],
        "eval_end": draws[-1]["code"],
        "eval_count": eval_count,
        "warmup_draws": start_index,
        "total_draws": len(draws),
        "special": special,
        "avg_first": avg_first,
        "avg_second": avg_second,
        "baselines": {
            "red_mean": RED_MEAN,
            "red_sigma": RED_SIGMA,
            "blue_rate": BLUE_RATE,
            "ll_red_uniform": LL_UNIFORM_RED,
            "ll_blue_uniform": LL_UNIFORM_BLUE,
        },
        "models": models,
        "weight_history": weight_history,
        "final_weights": {k: ensemble.weights[k] for k in ensemble.keys},
        "elapsed_sec": round(time.time() - t0, 2),
    }
    return result


def historical_avg_prizes(prizes_map: dict[str, dict[int, dict[str, Any]]]) -> tuple[float, float]:
    s1 = n1 = 0
    s2 = n2 = 0
    for pm in prizes_map.values():
        m1 = (pm.get(1) or {}).get("money")
        if m1 and m1 > 0:
            s1 += m1
            n1 += 1
        m2 = (pm.get(2) or {}).get("money")
        if m2 and m2 > 0:
            s2 += m2
            n2 += 1
    return (s1 / n1 if n1 else 7_686_557.0), (s2 / n2 if n2 else 197_892.0)


def main() -> None:
    result = run_backtest()
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    conn = db.connect()
    db.init_db(conn)
    db.set_cache(conn, "backtest_v1", result)
    print(f"回测完成：{result['eval_start']} ~ {result['eval_end']}，共 {result['eval_count']} 期，耗时 {result['elapsed_sec']}s")
    print(f"{'模型':<14}{'红均中':>7}{'红z':>7}{'蓝命中':>8}{'蓝z':>7}{'中奖率':>8}{'回报率':>9}{'redLL':>8}")
    for m in result["models"]:
        print(
            f"{m['name']:<14}{m['red_avg_hits']:>7.3f}{m['red_z']:>7.2f}{m['blue_hit_rate']:>8.2%}{m['blue_z']:>7.2f}"
            f"{m['any_prize_rate']:>8.2%}{m['roi']:>9.2%}{m['ll_red']:>8.3f}"
        )
    print("最终集成权重:", {k: round(v, 3) for k, v in result["final_weights"].items()})


if __name__ == "__main__":
    main()
