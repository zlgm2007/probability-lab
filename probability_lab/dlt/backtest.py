"""大乐透滚动（walk-forward）单注回测：每期用历史数据打分，取前区 Top5 + 后区 Top2 组成 1 注，再揭示当期开奖。

结算按当期真实规则时代（A/B/C）映射奖级，并按当期官方单注奖金派奖：
- 一、二等奖（及旧时代相应浮动奖）取 prizes 表当期 money；
- 固定奖取 prizes 表当期 money（现行规则奖池 ≥ 8 亿时三~七等奖会自动是 6666/380/200/18/7）。
统计口径统一折算为现行 7 个奖级（便于跨时代对比），中奖条件集合在各时代完全相同（1,429,197 种 / 21,425,712）。
"""
from __future__ import annotations

import json
import math
import random
import time

from . import db, game
from .models import (
    ALL_KEYS,
    ENSEMBLE_KEY,
    MODEL_META,
    build_base_models,
    build_ensemble,
    rank_numbers,
)

from ..paths import REPORT_DIR

REPORT_PATH = REPORT_DIR / "dlt_backtest.json"

# 前区 Top5 命中数的理论分布（超几何分布 N=35, K=5, n=5）
FRONT_MEAN = 5 * 5 / 35                                    # 0.714286
FRONT_VAR = 5 * (5 / 35) * (30 / 35) * (30 / 34)
FRONT_SIGMA = math.sqrt(FRONT_VAR)
# 后区 Top2 命中数（0~2）的理论均值 N=12, K=2, n=2
BACK_MEAN = 2 * 2 / 12                                     # 0.333333
BACK_VAR = 2 * (2 / 12) * (10 / 12) * (10 / 11)
BACK_SIGMA = math.sqrt(BACK_VAR)
LL_UNIFORM_FRONT = 5 * math.log(35 / 5)                    # 9.72955
LL_UNIFORM_BACK = 2 * math.log(12 / 2)                     # 3.58352


def _two_sided_p(z: float) -> float:
    return math.erfc(abs(z) / math.sqrt(2.0))


def _new_acc() -> dict[str, Any]:
    return {
        "n": 0,
        "front_hits_sum": 0,
        "front_hits_sq": 0,
        "back_hits_sum": 0,
        "back_hits_sq": 0,
        "any_prize": 0,
        "tier_counts": {str(t): 0 for t in range(1, 8)},
        "payout_total": 0.0,
        "ll_front": 0.0,
        "ll_back": 0.0,
        "cum_net": 0.0,
        "cum_roi_series": [],
    }


def tier_payout(tier: int, code: str, prize_map: dict[str, Any], era: str = game.ERA_C,
                poolmoney: float | None = None, avg_first: float = 0.0, avg_second: float = 0.0) -> float:
    """单注基本投注（非追加）命中某奖级的奖金（元），按当期官方奖金，缺失时按规则兜底。"""
    if not tier:
        return 0.0
    money = None
    pm = prize_map.get(code) or {}
    # 旧时代/新时代奖级序号不同：调用方传入的 tier 必须与该期 era 对应
    entry = pm.get(tier) or {}
    money = entry.get("money")
    if entry.get("label") and entry.get("label") != game.TIER_NAMES.get(tier):
        money = None  # 防御：奖级名与序号不一致（跨时代误用）
    if money and money > 0:
        return float(money)
    if tier == 1:
        return float(avg_first or game.DEFAULT_AVG_FIRST)
    if tier == 2:
        return float(avg_second or game.DEFAULT_AVG_SECOND)
    fixed = game.fixed_prize_map(poolmoney, era)
    return float(fixed.get(tier, 0))


def _account(acc: dict[str, Any], code: str, probs, actual_fronts, actual_backs, prize_map, era, poolmoney,
             avg_first, avg_second, random_pick: random.Random | None = None):
    pf, pb = probs
    if random_pick is not None:
        # 均匀随机基线：每期真随机抽 5+2（避免概率并列时固定取最小号造成偏差）
        top_fronts = sorted(random_pick.sample(range(1, game.FRONT_N + 1), game.PICK_FRONT))
        top_backs = sorted(random_pick.sample(range(1, game.BACK_N + 1), game.PICK_BACK))
    else:
        top_fronts = rank_numbers(pf)[:game.PICK_FRONT]
        top_backs = rank_numbers(pb)[:game.PICK_BACK]
    f, b = game.evaluate_condition(top_fronts, top_backs, actual_fronts, actual_backs)
    era_tier = game.tier_for_condition(f, b, era)
    tier_c = game.tier_for_condition(f, b, game.ERA_C)
    payout = tier_payout(era_tier, code, prize_map, era, poolmoney, avg_first, avg_second) if era_tier else 0.0
    if era_tier:
        acc["tier_counts"][str(tier_c)] += 1
        acc["any_prize"] += 1
    acc["n"] += 1
    acc["front_hits_sum"] += f
    acc["front_hits_sq"] += f * f
    acc["back_hits_sum"] += b
    acc["back_hits_sq"] += b * b
    acc["payout_total"] += payout
    acc["cum_net"] += payout - game.TICKET_PRICE
    for x in actual_fronts:
        acc["ll_front"] += -math.log(max(pf[x - 1], 1e-12))
    for x in actual_backs:
        acc["ll_back"] += -math.log(max(pb[x - 1], 1e-12))


def _summarize(key: str, acc: dict[str, Any]) -> dict[str, Any]:
    n = max(1, acc["n"])
    front_avg = acc["front_hits_sum"] / n
    front_se = FRONT_SIGMA / math.sqrt(n)
    front_z = (front_avg - FRONT_MEAN) / front_se
    back_avg = acc["back_hits_sum"] / n
    back_se = BACK_SIGMA / math.sqrt(n)
    back_z = (back_avg - BACK_MEAN) / back_se
    sample_var_f = max(0.0, acc["front_hits_sq"] / n - front_avg * front_avg)
    cost = game.TICKET_PRICE * n
    meta = MODEL_META[key]
    return {
        "key": key,
        "name": meta["name"],
        "family": meta["family"],
        "color": meta["color"],
        "n": acc["n"],
        "front_avg_hits": front_avg,
        "front_sample_sd": math.sqrt(sample_var_f),
        "front_z": front_z,
        "front_p": _two_sided_p(front_z),
        "back_avg_hits": back_avg,
        "back_z": back_z,
        "back_p": _two_sided_p(back_z),
        "any_prize_rate": acc["any_prize"] / n,
        "tier_counts": acc["tier_counts"],
        "payout_total": acc["payout_total"],
        "roi": (acc["payout_total"] - cost) / cost,
        "return_per_ticket": acc["payout_total"] / n,
        "ll_front": acc["ll_front"] / n,
        "ll_back": acc["ll_back"] / n,
        "ll_front_uniform": LL_UNIFORM_FRONT,
        "ll_back_uniform": LL_UNIFORM_BACK,
        "cum_roi_series": acc["cum_roi_series"],
    }


def historical_avg_prizes(prizes_map: dict[str, dict[int, dict[str, Any]]], recent: int = 300) -> tuple[float, float]:
    """近 recent 期一、二等奖基本投注单注奖金的均值（用于期望估算与缺失兜底）。"""
    codes = sorted(prizes_map.keys())[-recent:]
    s1 = n1 = s2 = n2 = 0
    for code in codes:
        pm = prizes_map.get(code) or {}
        e1 = pm.get(1) or {}
        e2 = pm.get(2) or {}
        if e1.get("label") == "一等奖" and e1.get("money") and e1["money"] > 0:
            s1 += e1["money"]
            n1 += 1
        if e2.get("label") == "二等奖" and e2.get("money") and e2["money"] > 0:
            s2 += e2["money"]
            n2 += 1
    return (s1 / n1 if n1 else game.DEFAULT_AVG_FIRST), (s2 / n2 if n2 else game.DEFAULT_AVG_SECOND)


def latest_fixed_map(draws: list[dict[str, Any]], prizes_map: dict[str, dict[int, dict[str, Any]]]) -> dict[int, int]:
    """最新一期的现行规则固定奖表（三~七等奖）；缺失时按最新奖池估算。"""
    latest = draws[-1]
    pm = prizes_map.get(latest["code"]) or {}
    out: dict[int, int] = {}
    for t in (3, 4, 5, 6, 7):
        m = (pm.get(t) or {}).get("money")
        if m and m > 0:
            out[t] = int(m)
    if len(out) == 5:
        return out
    return game.fixed_prize_map(latest.get("poolmoney"), game.ERA_C)


def default_start_index(draws: list[dict[str, Any]]) -> int:
    """默认评估起点：第一个非 A 时代（9 奖级规则，19019 期起）的期号索引。

    2007-2019-02 的 A 时代（6 奖级）固定奖结构与现行差异极大（旧规则固定奖金额高、奖级少），
    纳入评估会让回报率被旧规则扭曲；因此仅作为预热数据，不参与评估。
    """
    for i, d in enumerate(draws):
        if (d.get("rules_era") or game.ERA_C) != game.ERA_A:
            return max(50, i)
    return max(50, min(300, len(draws) - 100))


def run_backtest(
    draws: list[dict[str, Any]] | None = None,
    prizes_map: dict[str, dict[int, dict[str, Any]]] | None = None,
    start_index: int | None = None,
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
        raise RuntimeError("没有大乐透开奖数据，请先运行 scripts/fetch_dlt.py")
    if start_index is None:
        start_index = default_start_index(draws)
    start_index = max(50, min(int(start_index), len(draws) - 100))
    if avg_first is None or avg_second is None:
        a1, a2 = historical_avg_prizes(prizes_map)
        avg_first = avg_first or a1
        avg_second = avg_second or a2

    standalone = build_base_models()
    ensemble = build_ensemble()
    accs: dict[str, dict[str, Any]] = {k: _new_acc() for k in ALL_KEYS}
    weight_history: list[dict[str, Any]] = []
    eval_count = 0
    uniform_rng = random.Random(20261226)

    for i, d in enumerate(draws):
        fronts, backs, code = d["fronts"], d["backs"], d["code"]
        era = d.get("rules_era") or game.ERA_C
        if i >= start_index:
            eval_count += 1
            for k, m in standalone.items():
                rp = uniform_rng if k == "uniform" else None
                _account(accs[k], code, m.probs(), fronts, backs, prizes_map, era, d.get("poolmoney"), avg_first, avg_second, rp)
            _account(accs[ENSEMBLE_KEY], code, ensemble.probs(), fronts, backs, prizes_map, era, d.get("poolmoney"), avg_first, avg_second)
        for m in standalone.values():
            m.update(fronts, backs)
        ensemble.update(fronts, backs, issue=code, record=False)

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

    models = [_summarize(k, accs[k]) for k in ALL_KEYS]
    return {
        "generated_at": db.now_iso(),
        "game": "dlt",
        "source": "中国体彩网大乐透开奖数据 + walk-forward 滚动回测",
        "eval_start": draws[start_index]["code"],
        "eval_end": draws[-1]["code"],
        "eval_count": eval_count,
        "warmup_draws": start_index,
        "total_draws": len(draws),
        "avg_first": round(avg_first, 1),
        "avg_second": round(avg_second, 1),
        "baselines": {
            "front_mean": FRONT_MEAN,
            "front_sigma": FRONT_SIGMA,
            "back_mean": BACK_MEAN,
            "back_sigma": BACK_SIGMA,
            "ll_front_uniform": LL_UNIFORM_FRONT,
            "ll_back_uniform": LL_UNIFORM_BACK,
            "any_prize_rate": game.WINNING_WAYS_C / game.TOTAL_COMBOS,
        },
        "models": models,
        "weight_history": weight_history,
        "final_weights": {k: ensemble.weights[k] for k in ensemble.keys},
        "elapsed_sec": round(time.time() - t0, 2),
    }


def main() -> None:
    result = run_backtest()
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    conn = db.connect()
    db.init_db(conn)
    db.set_cache(conn, "dlt_backtest_v1", result)
    print(f"回测完成：{result['eval_start']} ~ {result['eval_end']}，共 {result['eval_count']} 期，耗时 {result['elapsed_sec']}s")
    print(f"{'模型':<14}{'前区均中':>8}{'前z':>7}{'后区均中':>8}{'后z':>7}{'中奖率':>8}{'回报率':>9}{'frontLL':>9}")
    for m in result["models"]:
        print(
            f"{m['name']:<14}{m['front_avg_hits']:>8.3f}{m['front_z']:>7.2f}{m['back_avg_hits']:>8.3f}{m['back_z']:>7.2f}"
            f"{m['any_prize_rate']:>8.2%}{m['roi']:>9.2%}{m['ll_front']:>9.3f}"
        )
    print("最终集成权重:", {k: round(v, 3) for k, v in result["final_weights"].items()})


if __name__ == "__main__":
    main()