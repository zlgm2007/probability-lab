"""双色球规则数学：组合数、各奖级概率、期望回报与蒙特卡洛模拟。

规则依据：中国福利彩票官方网站《中国福利彩票双色球游戏规则》
https://www.cwl.gov.cn/c/2026/01/29/417937.shtml
"""
from __future__ import annotations

import math
import random
from datetime import datetime, timedelta
from math import comb
from typing import Any, Iterable

RED_N = 33
BLUE_N = 16
PICK_RED = 6
TICKET_PRICE = 2
TOTAL_COMBOS = comb(RED_N, PICK_RED) * BLUE_N  # 17,721,088

# 各奖级对应的单注组合数（与开奖号码的匹配方式数量）
TIER_WAYS = {
    1: 1,                                                       # 6+1
    2: BLUE_N - 1,                                              # 6+0
    3: comb(6, 5) * comb(27, 1),                                # 5+1
    4: comb(6, 5) * comb(27, 1) * (BLUE_N - 1) + comb(6, 4) * comb(27, 2),  # 5+0 / 4+1
    5: comb(6, 4) * comb(27, 2) * (BLUE_N - 1) + comb(6, 3) * comb(27, 3),  # 4+0 / 3+1
    6: (comb(6, 2) * comb(27, 4) + comb(6, 1) * comb(27, 5) + comb(27, 6)),  # 2+1 / 1+1 / 0+1
    7: comb(6, 3) * comb(27, 3) * (BLUE_N - 1),                 # 特别规定·福运奖：3红+蓝不中
}
FIXED_PRIZE = {3: 3000, 4: 200, 5: 10, 6: 5, 7: 5}
WINNING_WAYS_STD = sum(TIER_WAYS[t] for t in range(1, 7))          # 1,188,988
WINNING_WAYS_SPECIAL = WINNING_WAYS_STD + TIER_WAYS[7]             # 2,066,488

TIER_NAMES = {1: "一等奖", 2: "二等奖", 3: "三等奖", 4: "四等奖", 5: "五等奖", 6: "六等奖", 7: "福运奖"}
TIER_CONDITION = {
    1: "6 红 + 1 蓝",
    2: "6 红 + 0 蓝",
    3: "5 红 + 1 蓝",
    4: "5 红 + 0 蓝 / 4 红 + 1 蓝",
    5: "4 红 + 0 蓝 / 3 红 + 1 蓝",
    6: "蓝球命中（红球 0~2 个）",
    7: "3 红 + 0 蓝（仅特别规定期间）",
}
TIER_PRIZE_TEXT = {
    1: "浮动奖金（单注封顶 500 万/部分）",
    2: "浮动奖金（单注封顶 500 万）",
    3: "固定 3,000 元",
    4: "固定 200 元",
    5: "固定 10 元",
    6: "固定 5 元",
    7: "固定 5 元",
}

WEEK_NAMES = {0: "一", 1: "二", 2: "三", 3: "四", 4: "五", 5: "六", 6: "日"}


def tier_table(special: bool = False) -> list[dict[str, Any]]:
    rows = []
    for tier in (1, 2, 3, 4, 5, 6, 7):
        if tier == 7 and not special:
            continue
        ways = TIER_WAYS[tier]
        rows.append(
            {
                "tier": tier,
                "name": TIER_NAMES[tier],
                "condition": TIER_CONDITION[tier],
                "ways": ways,
                "prob": ways / TOTAL_COMBOS,
                "one_in": TOTAL_COMBOS / ways,
                "prize_text": TIER_PRIZE_TEXT[tier],
                "fixed": FIXED_PRIZE.get(tier),
            }
        )
    ways = WINNING_WAYS_SPECIAL if special else WINNING_WAYS_STD
    rows.append(
        {
            "tier": 0,
            "name": "合计中奖",
            "condition": "任意奖级",
            "ways": ways,
            "prob": ways / TOTAL_COMBOS,
            "one_in": TOTAL_COMBOS / ways,
            "prize_text": "—",
            "fixed": None,
        }
    )
    return rows


def evaluate_ticket(reds: Iterable[int], blue: int, draw_reds: Iterable[int], draw_blue: int, special: bool = False) -> int:
    """返回奖级：0 表示未中奖，1~7 对应一至六等奖/福运奖。"""
    r = len(set(reds) & set(draw_reds))
    b = int(blue) == int(draw_blue)
    if r == 6:
        return 1 if b else 2
    if r == 5:
        return 3 if b else 4
    if r == 4:
        return 4 if b else 5
    if r == 3:
        return 5 if b else (7 if special else 0)
    if b:
        return 6
    return 0


def any_prize_prob_independent(n: int, special: bool = False) -> float:
    """N 注独立随机单式票至少中一个奖的概率（近似重复抽样的结果）。"""
    if n <= 0:
        return 0.0
    p = (WINNING_WAYS_SPECIAL if special else WINNING_WAYS_STD) / TOTAL_COMBOS
    return 1.0 - (1.0 - p) ** n


def any_prize_prob_distinct(n: int, special: bool = False) -> float:
    """N 注互不相同的单式票至少中一个奖的概率：1 - C(T-W, N)/C(T, N)。"""
    w = WINNING_WAYS_SPECIAL if special else WINNING_WAYS_STD
    if n <= 0:
        return 0.0
    n = min(n, TOTAL_COMBOS - w)
    log_p = math.fsum(math.log((TOTAL_COMBOS - w - i) / (TOTAL_COMBOS - i)) for i in range(n))
    return 1.0 - math.exp(log_p)


def first_prize_prob(n: int) -> float:
    """N 注互不相同的票至少中一注一等奖的概率（一等奖事件互斥）。"""
    return min(1.0, n / TOTAL_COMBOS)


def second_prize_prob(n: int) -> float:
    return min(1.0, n * TIER_WAYS[2] / TOTAL_COMBOS)


def ev_per_ticket(avg_first: float, avg_second: float, special: bool = False) -> float:
    """按历史平均一、二等奖金额估算单注期望返还（元）。

    特别规定期间新增福运奖（固定 5 元），其奖金来自“当期奖金 − 固定奖级奖金”的浮动奖池，
    因此浮动奖级（一、二等奖）的期望会相应减少；按总派奖规模不变处理：
    EV = (历史浮动奖期望 − 福运奖期望) + 固定奖期望 + 福运奖期望 ≈ 历史总期望（不变）。
    """
    floating_hist = (avg_first * TIER_WAYS[1] + avg_second * TIER_WAYS[2]) / TOTAL_COMBOS
    fixed_way_sum = sum(FIXED_PRIZE[t] * TIER_WAYS[t] for t in (3, 4, 5, 6))
    fixed = fixed_way_sum / TOTAL_COMBOS
    fortune = FIXED_PRIZE[7] * TIER_WAYS[7] / TOTAL_COMBOS
    if special:
        floating = max(0.0, floating_hist - fortune)
        return floating + fixed + fortune
    return floating_hist + fixed


def next_draw_info(latest_code: str, latest_date: str) -> dict[str, Any]:
    """根据最新一期推算下一期期号与开奖日期（周二、周四、周日）。"""
    d = datetime.strptime(latest_date, "%Y-%m-%d")
    nxt = d + timedelta(days=1)
    while nxt.weekday() not in (1, 3, 6):  # Tue/Thu/Sun
        nxt += timedelta(days=1)
    year = int(latest_code[:4])
    seq = int(latest_code[4:])
    if nxt.year > year:
        code = f"{nxt.year}001"
    else:
        code = f"{year}{seq + 1:03d}"
    return {
        "code": code,
        "date": nxt.strftime("%Y-%m-%d"),
        "week": WEEK_NAMES[nxt.weekday()],
        "weekday": nxt.weekday(),
    }


def simulate_portfolio(
    tickets: list[dict[str, Any]],
    n_sim: int = 5000,
    special: bool = False,
    avg_first: float = 7_686_557.0,
    avg_second: float = 197_892.0,
    seed: int = 20261221,
) -> dict[str, Any]:
    """对一组单式票做蒙特卡洛模拟（开奖号码等概率随机）。

    返回：中奖/盈利/回本概率、各奖级命中概率、平均返还与分布分位数。
    """
    n = len(tickets)
    if n == 0:
        return {}
    cost = n * TICKET_PRICE
    amounts = {1: avg_first, 2: avg_second, 3: 3000.0, 4: 200.0, 5: 10.0, 6: 5.0, 7: 5.0}
    masks = []
    for t in tickets:
        m = 0
        for r in t["reds"]:
            m |= 1 << (int(r) - 1)
        masks.append((m, int(t["blue"])))

    rng = random.Random(seed)
    payouts: list[float] = []
    win_tier_counts = [0] * 8          # 至少有一注命中某奖级的模拟次数
    ticket_tier_counts = [0] * 8       # 全部模拟中命中各奖级的注次数
    any_win = profit = breakeven = 0
    for _ in range(n_sim):
        dm = 0
        for r in rng.sample(range(33), 6):
            dm |= 1 << r
        db = rng.randrange(16)  # 0-based blue
        payout = 0.0
        best = 8
        for m, b in masks:
            hits = (m & dm).bit_count()
            bh = (b - 1) == db
            tier = 0
            if hits == 6:
                tier = 1 if bh else 2
            elif hits == 5:
                tier = 3 if bh else 4
            elif hits == 4:
                tier = 4 if bh else 5
            elif hits == 3:
                tier = 5 if bh else (7 if special else 0)
            elif bh:
                tier = 6
            if tier:
                payout += amounts[tier]
                ticket_tier_counts[tier] += 1
                if tier < best:
                    best = tier
        payouts.append(payout)
        total = payout
        if best <= 7:
            win_tier_counts[best] += 1
        if total > 0:
            any_win += 1
        if total > cost:
            profit += 1
        if total >= cost:
            breakeven += 1

    payouts.sort()
    mean_payout = sum(payouts) / n_sim
    return {
        "n_sim": n_sim,
        "cost": cost,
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
    for t in tier_table(False):
        print(t["name"], t["ways"], f"{t['prob']:.6%}", f"1/{t['one_in']:.1f}")
    print("EV/ticket", ev_per_ticket(7_686_557.0, 197_892.0, False))
    for n in (5, 16, 50, 100):
        print(n, "any distinct", round(any_prize_prob_distinct(n), 6), "indep", round(any_prize_prob_independent(n), 6))
