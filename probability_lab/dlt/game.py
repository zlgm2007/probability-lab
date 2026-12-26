"""超级大乐透规则数学：组合数、奖级概率、历史规则时代、追加投注、期望回报与蒙特卡洛模拟。

规则口径（以中国体彩网官方开奖数据为准，数据源 https://www.lottery.gov.cn/kj/kjlb.html?dlt）：
- 前区 1~35 选 5，后区 1~12 选 2；单注 2 元，可追加投注（每注多付 1 元，一、二等奖追加奖金为基本奖金的 80%）。
- 现行规则（2026-02-02 第 26014 期起）：7 个奖级（一、二等奖浮动，三~七等奖固定）。
    奖池 < 8 亿元：三 5000 / 四 300 / 五 150 / 六 15 / 七 5
    奖池 ≥ 8 亿元：三 6666 / 四 380 / 五 200 / 六 18  / 七 7
- 2019-02-20 第 19019 期 ~ 2026-01-31 第 26013 期：9 个奖级（三 10000 / 四 3000 / 五 300 / 六 200 / 七 100 / 八 15 / 九 5）。
- 2007-05-30 第 07001 期 ~ 2019-02-18 第 19018 期：6 个奖级（三~六等奖固定或浮动，按当期官方公布）。
"""
from __future__ import annotations

import math
import random
from datetime import datetime, timedelta
from math import comb
from typing import Any, Iterable

FRONT_N = 35
BACK_N = 12
PICK_FRONT = 5
PICK_BACK = 2
TICKET_PRICE = 2
APPEND_PRICE = 3            # 追加投注单注 3 元
APPEND_RATE = 0.8           # 一、二等奖追加奖金 = 基本奖金 × 80%
POOL_HIGH_THRESHOLD = 800_000_000   # 奖池 ≥ 8 亿元触发高固定奖
TOTAL_COMBOS = comb(FRONT_N, PICK_FRONT) * comb(BACK_N, PICK_BACK)   # 21,425,712

# 开奖日：周一(0) / 周三(2) / 周六(5)
DRAW_WEEKDAYS = (0, 2, 5)
WEEK_NAMES = {0: "一", 1: "二", 2: "三", 3: "四", 4: "五", 5: "六", 6: "日"}

# 规则时代
ERA_A = "A"   # 2007-05-30 ~ 2019-02-18：6 个奖级
ERA_B = "B"   # 2019-02-20 ~ 2026-01-31：9 个奖级
ERA_C = "C"   # 2026-02-02 起：7 个奖级（现行）
ERA_SINCE = {
    ERA_A: ("07001", "19018"),
    ERA_B: ("19019", "26013"),
    ERA_C: ("26014", "99999"),
}
TIER_COUNT = {ERA_A: 6, ERA_B: 9, ERA_C: 7}

# 每个时代：命中条件 (前区命中数, 后区命中数) -> 奖级
CONDITION_TIERS: dict[str, dict[tuple[int, int], int]] = {
    ERA_A: {
        (5, 2): 1, (5, 1): 2,
        (5, 0): 3, (4, 2): 3,
        (4, 1): 4, (3, 2): 4,
        (4, 0): 5, (3, 1): 5, (2, 2): 5,
        (3, 0): 6, (2, 1): 6, (1, 2): 6, (0, 2): 6,
    },
    ERA_B: {
        (5, 2): 1, (5, 1): 2, (5, 0): 3, (4, 2): 4, (4, 1): 5, (3, 2): 6,
        (4, 0): 7, (3, 1): 8, (2, 2): 8,
        (3, 0): 9, (2, 1): 9, (1, 2): 9, (0, 2): 9,
    },
    ERA_C: {
        (5, 2): 1, (5, 1): 2,
        (5, 0): 3, (4, 2): 3,
        (4, 1): 4,
        (4, 0): 5, (3, 2): 5,
        (3, 1): 6, (2, 2): 6,
        (3, 0): 7, (2, 1): 7, (1, 2): 7, (0, 2): 7,
    },
}

# 固定奖（元）：现行规则按奖池分两档
FIXED_STD_C = {3: 5000, 4: 300, 5: 150, 6: 15, 7: 5}
FIXED_HIGH_C = {3: 6666, 4: 380, 5: 200, 6: 18, 7: 7}
FIXED_B = {3: 10000, 4: 3000, 5: 300, 6: 200, 7: 100, 8: 15, 9: 5}
FIXED_A_FALLBACK = {3: 6000, 4: 3000, 5: 600, 6: 100}

TIER_NAMES = {1: "一等奖", 2: "二等奖", 3: "三等奖", 4: "四等奖", 5: "五等奖", 6: "六等奖", 7: "七等奖", 8: "八等奖", 9: "九等奖"}
TIER_NAMES_C = {t: TIER_NAMES[t] for t in range(1, 8)}
TIER_NAMES_B = {t: TIER_NAMES[t] for t in range(1, 10)}
TIER_NAMES_A = {t: TIER_NAMES[t] for t in range(1, 7)}


def tier_name(tier: int, era: str = ERA_C) -> str:
    return TIER_NAMES.get(tier, "未中奖")


# 各条件组合数：ways(f, b) = C(5,f)·C(30,5-f)·C(2,b)·C(10,2-b)
def condition_ways(f: int, b: int) -> int:
    if f < 0 or f > PICK_FRONT or b < 0 or b > PICK_BACK:
        return 0
    return comb(PICK_FRONT, f) * comb(FRONT_N - PICK_FRONT, PICK_FRONT - f) * comb(PICK_BACK, b) * comb(BACK_N - PICK_BACK, PICK_BACK - b)


CONDITION_WAYS = {(f, b): condition_ways(f, b) for f in range(PICK_FRONT + 1) for b in range(PICK_BACK + 1)}


def _ways_by_tier(era: str) -> dict[int, int]:
    out: dict[int, int] = {}
    for cond, tier in CONDITION_TIERS[era].items():
        out[tier] = out.get(tier, 0) + CONDITION_WAYS[cond]
    return dict(sorted(out.items()))


TIER_WAYS = {era: _ways_by_tier(era) for era in (ERA_A, ERA_B, ERA_C)}
TIER_WAYS_C = TIER_WAYS[ERA_C]                   # {1:1, 2:20, 3:195, 4:3000, 5:11100, 6:127600, 7:1287281}
WINNING_WAYS_C = sum(TIER_WAYS_C.values())       # 1,429,197
WINNING_WAYS_B = sum(TIER_WAYS[ERA_B].values())  # 1,430,716
WINNING_WAYS_A = sum(TIER_WAYS[ERA_A].values())

TIER_CONDITION_C = {
    1: "前区 5 + 后区 2",
    2: "前区 5 + 后区 1",
    3: "前区 5 + 后区 0 / 前区 4 + 后区 2",
    4: "前区 4 + 后区 1",
    5: "前区 4 + 后区 0 / 前区 3 + 后区 2",
    6: "前区 3 + 后区 1 / 前区 2 + 后区 2",
    7: "前区 3 + 后区 0 / 前区 2 + 后区 1 / 前区 1 + 后区 2 / 前区 0 + 后区 2",
}


def fixed_prize_map(poolmoney: float | None = None, era: str = ERA_C) -> dict[int, int]:
    """返回指定规则时代的固定奖级奖金表（元）。现行规则按奖池 8 亿分档。"""
    if era == ERA_C:
        return dict(FIXED_HIGH_C if (poolmoney or 0) >= POOL_HIGH_THRESHOLD else FIXED_STD_C)
    if era == ERA_B:
        return dict(FIXED_B)
    return dict(FIXED_A_FALLBACK)


def tier_table(era: str = ERA_C, poolmoney: float | None = None) -> list[dict[str, Any]]:
    """奖级表（供规则页展示）；era=C 为现行 7 个奖级 + 合计行。"""
    fixed = fixed_prize_map(poolmoney, era)
    is_high = era == ERA_C and (poolmoney or 0) >= POOL_HIGH_THRESHOLD
    rows: list[dict[str, Any]] = []
    for tier, ways in TIER_WAYS[era].items():
        cond = TIER_CONDITION_C.get(tier) if era == ERA_C else " / ".join(
            f"{f}+{b}" for (f, b), t in CONDITION_TIERS[era].items() if t == tier
        )
        if era == ERA_C:
            if tier == 1:
                prize_text = "浮动奖金（单注最高 1000 万元）"
            elif tier == 2:
                prize_text = "浮动奖金"
            else:
                low = FIXED_STD_C[tier]
                high = FIXED_HIGH_C[tier]
                prize_text = f"固定 {low:,} 元" + (f"（奖池 ≥ 8 亿时 {high:,} 元）" if low != high else "")
        else:
            prize_text = "浮动奖金" if tier <= 2 else f"固定 {fixed.get(tier, 0):,} 元"
        rows.append({
            "tier": tier,
            "name": TIER_NAMES[tier],
            "condition": cond,
            "ways": ways,
            "prob": ways / TOTAL_COMBOS,
            "one_in": TOTAL_COMBOS / ways,
            "prize_text": prize_text,
            "fixed": fixed.get(tier),
        })
    ways_all = sum(TIER_WAYS[era].values())
    rows.append({
        "tier": 0,
        "name": "合计中奖",
        "condition": "任意奖级",
        "ways": ways_all,
        "prob": ways_all / TOTAL_COMBOS,
        "one_in": TOTAL_COMBOS / ways_all,
        "prize_text": "—",
        "fixed": None,
        "high_pool": is_high,
    })
    return rows


def evaluate_condition(fronts: Iterable[int], backs: Iterable[int], draw_fronts: Iterable[int], draw_backs: Iterable[int]) -> tuple[int, int]:
    f = len(set(int(x) for x in fronts) & set(int(x) for x in draw_fronts))
    b = len(set(int(x) for x in backs) & set(int(x) for x in draw_backs))
    return f, b


def tier_for_condition(f: int, b: int, era: str = ERA_C) -> int:
    return CONDITION_TIERS.get(era, CONDITION_TIERS[ERA_C]).get((f, b), 0)


def evaluate_ticket(fronts: Iterable[int], backs: Iterable[int], draw_fronts: Iterable[int], draw_backs: Iterable[int], era: str = ERA_C) -> int:
    """返回奖级（按指定规则时代）；0 表示未中奖。"""
    f, b = evaluate_condition(fronts, backs, draw_fronts, draw_backs)
    return tier_for_condition(f, b, era)


def append_multiplier(tier: int) -> float:
    """追加投注对该奖级的奖金系数：仅一、二等奖 ×1.8，其余不变。"""
    return 1.0 + APPEND_RATE if tier in (1, 2) else 1.0


def ticket_cost(append: bool = False) -> int:
    return APPEND_PRICE if append else TICKET_PRICE


def append_prize(base_prize: float, tier: int) -> float:
    """追加投注后单注奖金（基本奖金 + 追加奖金）。"""
    return round(float(base_prize) * append_multiplier(tier), 2)


# --------------------------------------------------------------------------- 概率工具
def any_prize_prob_independent(n: int, era: str = ERA_C) -> float:
    if n <= 0:
        return 0.0
    p = sum(TIER_WAYS[era].values()) / TOTAL_COMBOS
    return 1.0 - (1.0 - p) ** n


def any_prize_prob_distinct(n: int, era: str = ERA_C) -> float:
    """N 注互不相同的单式票至少中一个奖的概率：1 - C(T-W, N)/C(T, N)。"""
    w = sum(TIER_WAYS[era].values())
    if n <= 0:
        return 0.0
    n = min(n, TOTAL_COMBOS - w)
    log_p = math.fsum(math.log((TOTAL_COMBOS - w - i) / (TOTAL_COMBOS - i)) for i in range(n))
    return 1.0 - math.exp(log_p)


def first_prize_prob(n: int) -> float:
    return min(1.0, n / TOTAL_COMBOS)


def second_prize_prob(n: int) -> float:
    return min(1.0, n * TIER_WAYS_C[2] / TOTAL_COMBOS)


def third_prize_prob(n: int) -> float:
    return min(1.0, n * TIER_WAYS_C[3] / TOTAL_COMBOS)


# 历史均值兜底（元）——实际由 dlt.engine_stats 按数据库近 N 期计算
DEFAULT_AVG_FIRST = 8_000_000.0
DEFAULT_AVG_SECOND = 150_000.0


def ev_per_ticket(avg_first: float, avg_second: float, fixed_map: dict[int, int] | None = None, append: bool = False) -> float:
    """单注期望返还（元）。fixed_map 为现行 7 奖级固定奖表（缺失时用标准档）。

    append=True 时：成本 3 元，且一、二等奖奖金 ×1.8（追加奖金 = 基本奖金 × 80%）。
    """
    fx = dict(FIXED_STD_C)
    if fixed_map:
        fx.update({int(k): int(v) for k, v in fixed_map.items() if int(k) in FIXED_STD_C})
    floating = (avg_first * TIER_WAYS_C[1] + avg_second * TIER_WAYS_C[2]) / TOTAL_COMBOS
    fixed = sum(fx[t] * TIER_WAYS_C[t] for t in (3, 4, 5, 6, 7)) / TOTAL_COMBOS
    base = floating + fixed
    if append:
        return base + APPEND_RATE * floating
    return base


def expected_winning_tickets_per_draw(n: int, era: str = ERA_C) -> float:
    return n * sum(TIER_WAYS[era].values()) / TOTAL_COMBOS


def next_draw_info(latest_code: str, latest_date: str) -> dict[str, Any]:
    """根据最新一期推算下一期期号与开奖日期（周一、周三、周六）。"""
    d = datetime.strptime(latest_date, "%Y-%m-%d")
    nxt = d + timedelta(days=1)
    while nxt.weekday() not in DRAW_WEEKDAYS:
        nxt += timedelta(days=1)
    year = 2000 + int(latest_code[:2])
    seq = int(latest_code[2:])
    if nxt.year > year:
        code = f"{nxt.year % 100:02d}001"
    else:
        code = f"{year % 100:02d}{seq + 1:03d}"
    return {
        "code": code,
        "date": nxt.strftime("%Y-%m-%d"),
        "week": WEEK_NAMES[nxt.weekday()],
        "weekday": nxt.weekday(),
    }


def simulate_portfolio(
    tickets: list[dict[str, Any]],
    n_sim: int = 5000,
    append: bool = False,
    avg_first: float = DEFAULT_AVG_FIRST,
    avg_second: float = DEFAULT_AVG_SECOND,
    fixed_map: dict[int, int] | None = None,
    seed: int = 20261226,
) -> dict[str, Any]:
    """对一组单式票做蒙特卡洛模拟（开奖号码等概率随机），按现行 7 奖级结算。

    tickets: [{"fronts": [..5], "backs": [..2]}, ...]
    """
    n = len(tickets)
    if n == 0:
        return {}
    unit = ticket_cost(append)
    cost = n * unit
    fx = dict(FIXED_STD_C)
    if fixed_map:
        fx.update({int(k): int(v) for k, v in fixed_map.items()})
    amounts = {1: avg_first * (1.8 if append else 1.0), 2: avg_second * (1.8 if append else 1.0), **{t: float(fx[t]) for t in fx}}
    masks = []
    for t in tickets:
        fm = 0
        for x in t["fronts"]:
            fm |= 1 << (int(x) - 1)
        bm = 0
        for x in t["backs"]:
            bm |= 1 << (int(x) - 1)
        masks.append((fm, bm))

    rng = random.Random(seed)
    payouts: list[float] = []
    win_tier_counts = [0] * 8          # 至少有一注命中某奖级的模拟次数
    ticket_tier_counts = [0] * 8       # 全部模拟中命中各奖级的注次数
    any_win = profit = breakeven = 0
    for _ in range(n_sim):
        dm = 0
        for x in rng.sample(range(FRONT_N), PICK_FRONT):
            dm |= 1 << x
        bm = 0
        for x in rng.sample(range(BACK_N), PICK_BACK):
            bm |= 1 << x
        payout = 0.0
        best = 8
        for fm, bk in masks:
            f = (fm & dm).bit_count()
            b = (bk & bm).bit_count()
            tier = tier_for_condition(f, b, ERA_C)
            if tier:
                payout += amounts[tier]
                ticket_tier_counts[tier] += 1
                if tier < best:
                    best = tier
        payouts.append(payout)
        if best <= 7:
            win_tier_counts[best] += 1
        if payout > 0:
            any_win += 1
        if payout > cost:
            profit += 1
        if payout >= cost:
            breakeven += 1

    payouts.sort()
    mean_payout = sum(payouts) / n_sim
    return {
        "n_sim": n_sim,
        "cost": cost,
        "unit": unit,
        "append": append,
        "p_any": any_win / n_sim,
        "p_profit": profit / n_sim,
        "p_breakeven": breakeven / n_sim,
        "mean_payout": mean_payout,
        "median_payout": payouts[n_sim // 2],
        "p90_payout": payouts[int(n_sim * 0.9)],
        "p99_payout": payouts[int(n_sim * 0.99)],
        "max_payout": payouts[-1],
        "tier_any_prob": {str(t): win_tier_counts[t] / n_sim for t in range(1, 8)},
        "tier_ticket_prob": {str(t): ticket_tier_counts[t] / (n_sim * n) for t in range(1, 8)},
    }


if __name__ == "__main__":
    for e in (ERA_A, ERA_B, ERA_C):
        print("era", e, TIER_WAYS[e], "sum", sum(TIER_WAYS[e].values()))
    print("TOTAL", TOTAL_COMBOS, "win rate", WINNING_WAYS_C / TOTAL_COMBOS)
    for t in tier_table(ERA_C, 0):
        print(t["name"], t["ways"], f"{t['prob']:.6%}", f"1/{t['one_in']:.1f}")
    print("EV/ticket", ev_per_ticket(DEFAULT_AVG_FIRST, DEFAULT_AVG_SECOND, FIXED_STD_C, False))
    print("EV/ticket append", ev_per_ticket(DEFAULT_AVG_FIRST, DEFAULT_AVG_SECOND, FIXED_STD_C, True), "price 3")
    print("next", next_draw_info("26147", "2026-12-23"))
    for n in (1, 66, 100):
        print(n, "any distinct", round(any_prize_prob_distinct(n), 6))