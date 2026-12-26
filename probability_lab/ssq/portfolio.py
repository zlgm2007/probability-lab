"""投注组合生成：在预算固定（注数 = 预算 / 2）的前提下构造“均衡覆盖”的互不相同单式票。

设计目标：
1. 蓝球按模型排序轮转分配 —— 注数 >= 16 时覆盖全部 16 个蓝球，保证至少中一注六等奖；
2. 红球在模型高分号码中加权采样，同时用贪心多样性（新号码、新对子、新三组合）提高覆盖均衡度；
3. 所有票互不相同，最大化组合覆盖效率。

性能：贪心打分用位掩码 + int.bit_count() 计算“新增号码/对子/三组合”，结果与集合写法逐位一致。
"""
from __future__ import annotations

import math
import random
from itertools import combinations
from typing import Any

RED_N, BLUE_N = 33, 16
MAX_TICKETS = 10000  # 单张彩票 20000 元上限对应 10000 注


def _build_index_maps() -> tuple[dict[tuple[int, int], int], dict[tuple[int, int, int], int]]:
    pair_idx: dict[tuple[int, int], int] = {}
    for a in range(1, RED_N + 1):
        for b in range(a + 1, RED_N + 1):
            pair_idx[(a, b)] = len(pair_idx)
    triple_idx: dict[tuple[int, int, int], int] = {}
    for a in range(1, RED_N + 1):
        for b in range(a + 1, RED_N + 1):
            for c in range(b + 1, RED_N + 1):
                triple_idx[(a, b, c)] = len(triple_idx)
    return pair_idx, triple_idx


_PAIR_IDX, _TRIPLE_IDX = _build_index_maps()  # 528 对子 / 5456 三组合


def _combo_masks(combo: tuple[int, ...]) -> tuple[int, int, int]:
    num_mask = 0
    for r in combo:
        num_mask |= 1 << (r - 1)
    pair_mask = 0
    for a, b in combinations(combo, 2):
        pair_mask |= 1 << _PAIR_IDX[(a, b)]
    triple_mask = 0
    for t in combinations(combo, 3):
        triple_mask |= 1 << _TRIPLE_IDX[t]
    return num_mask, pair_mask, triple_mask


def _rank_blues(blue_probs: list[float]) -> list[int]:
    return sorted(range(1, BLUE_N + 1), key=lambda b: (-blue_probs[b - 1], b))


def _effective_red_weights(red_probs: list[float], gamma: float = 1.6) -> list[float]:
    return [max(p, 1e-9) ** gamma for p in red_probs]


def weighted_red_sample(weights: list[float], rng: random.Random) -> tuple[int, ...]:
    """Efraimidis-Spirakis 加权无放回抽样，返回升序的 6 个红球号码。"""
    scored = [(rng.random() ** (1.0 / w), i + 1) for i, w in enumerate(weights) if w > 0]
    scored.sort(reverse=True)
    return tuple(sorted(n for _, n in scored[:6]))


def _sample_candidates(weights: list[float], target: int, rng: random.Random, extra: list[tuple[int, ...]] | None = None) -> list[tuple[int, ...]]:
    pool: list[tuple[int, ...]] = []
    seen: set[tuple[int, ...]] = set()
    for combo in extra or []:
        if combo not in seen:
            seen.add(combo)
            pool.append(combo)
    attempts = 0
    max_attempts = target * 12 + 200
    while len(pool) < target and attempts < max_attempts:
        attempts += 1
        combo = weighted_red_sample(weights, rng)
        if combo not in seen:
            seen.add(combo)
            pool.append(combo)
    return pool


def generate_portfolio(
    n_tickets: int,
    red_probs: list[float],
    blue_probs: list[float],
    seed: int = 20261221,
    gamma: float = 1.6,
    vary_first: bool = False,
) -> dict[str, Any]:
    """生成均衡覆盖组合。返回 tickets 与组合统计。

    vary_first=True 时（用于“换一组号码”）首注不再固定为 Top6，而是在新采样池中选模型分最高的组合。
    """
    n = max(1, min(int(n_tickets), MAX_TICKETS))
    rng = random.Random(seed)
    weights = _effective_red_weights(red_probs, gamma)
    ranked_reds = sorted(range(1, RED_N + 1), key=lambda r: (-red_probs[r - 1], r))
    top_combo = tuple(sorted(ranked_reds[:6]))

    target = min(2600, max(260, 10 * n + 60))
    pool = _sample_candidates(weights, target, rng, extra=[top_combo])

    # 若高分候选不足（极端概率分布），用其余组合补足到 n 条
    if len(pool) < n:
        all_seen = set(pool)
        while len(pool) < n:
            combo = tuple(sorted(rng.sample(range(1, RED_N + 1), 6)))
            if combo not in all_seen:
                all_seen.add(combo)
                pool.append(combo)

    # 预计算候选池的位掩码与模型分（替代原来的 tuple 集合逐项查表）
    num_masks: list[int] = []
    pair_masks: list[int] = []
    triple_masks: list[int] = []
    combo_prob: list[float] = []
    for combo in pool:
        nm, pm, tm = _combo_masks(combo)
        num_masks.append(nm)
        pair_masks.append(pm)
        triple_masks.append(tm)
        combo_prob.append(sum(red_probs[r - 1] for r in combo))

    selected: list[tuple[int, ...]] = []
    used = [False] * len(pool)
    num_count = [0] * (RED_N + 1)
    num_covered = 0
    pair_covered = 0
    triple_covered = 0

    full_scan = n <= 140
    for step in range(n):
        if step == 0 and not vary_first:
            # 第一注：直接取模型 Top6 红球
            try:
                idx = pool.index(top_combo)
            except ValueError:
                idx = 0
        elif step == 0 and vary_first:
            # 换一组：在新采样池中选模型分最高、且不是固定 Top6 的组合
            best_score = -1e18
            idx = 0
            for ci, combo in enumerate(pool):
                if combo == top_combo:
                    continue
                score = combo_prob[ci]
                if score > best_score:
                    best_score = score
                    idx = ci
        elif full_scan:
            best_score = -1e18
            idx = 0
            for ci in range(len(pool)):
                if used[ci]:
                    continue
                score = 1.15 * combo_prob[ci]
                score += (
                    0.55 * ((num_masks[ci] & ~num_covered).bit_count() / 6.0)
                    + 0.60 * ((pair_masks[ci] & ~pair_covered).bit_count() / 15.0)
                    + 0.14 * ((triple_masks[ci] & ~triple_covered).bit_count() / 20.0)
                )
                if score > best_score:
                    best_score = score
                    idx = ci
        else:
            # 大注数：随机采样候选子集评估，降低耗时
            unused = [i for i in range(len(pool)) if not used[i]]
            if not unused:
                break
            sample_size = min(96, len(unused))
            subset = rng.sample(unused, sample_size)
            # 始终把当前模型分最高的未用组合纳入候选
            top_unused = max(unused, key=lambda i: combo_prob[i])
            if top_unused not in subset:
                subset[0] = top_unused
            best_score = -1e18
            idx = subset[0]
            for ci in subset:
                score = 1.15 * combo_prob[ci]
                score += (
                    0.55 * ((num_masks[ci] & ~num_covered).bit_count() / 6.0)
                    + 0.60 * ((pair_masks[ci] & ~pair_covered).bit_count() / 15.0)
                    + 0.14 * ((triple_masks[ci] & ~triple_covered).bit_count() / 20.0)
                )
                if score > best_score:
                    best_score = score
                    idx = ci

        used[idx] = True
        combo = pool[idx]
        selected.append(combo)
        num_covered |= num_masks[idx]
        pair_covered |= pair_masks[idx]
        triple_covered |= triple_masks[idx]
        for r in combo:
            num_count[r] += 1

    blues = _rank_blues(blue_probs)
    tickets = [{"reds": list(combo), "blue": blues[j % BLUE_N]} for j, combo in enumerate(selected)]

    blue_counts = [0] * (BLUE_N + 1)
    for t in tickets:
        blue_counts[t["blue"]] += 1
    stats = {
        "n_tickets": len(tickets),
        "unique_tickets": len({(tuple(t["reds"]), t["blue"]) for t in tickets}),
        "red_coverage": sum(1 for r in range(1, RED_N + 1) if num_count[r] > 0),
        "blue_coverage": sum(1 for b in range(1, BLUE_N + 1) if blue_counts[b] > 0),
        "pairs_covered": pair_covered.bit_count(),
        "pairs_total": 528,
        "triples_covered": triple_covered.bit_count(),
        "triples_total": 5456,
        "red_counts": {str(r): num_count[r] for r in range(1, RED_N + 1)},
        "blue_counts": {str(b): blue_counts[b] for b in range(1, BLUE_N + 1)},
        "all_blues_covered": all(blue_counts[b] > 0 for b in range(1, BLUE_N + 1)),
    }
    return {"tickets": tickets, "stats": stats}


def generate_quick_portfolio(
    n_tickets: int,
    red_probs: list[float],
    blue_probs: list[float],
    seed: int = 20261221,
    gamma: float = 1.6,
) -> list[dict[str, Any]]:
    """快速构造加权不重复组合（用于加注曲线模拟，不追求最优均衡）。蓝球仍保证全覆盖。"""
    n = max(1, min(int(n_tickets), MAX_TICKETS))
    rng = random.Random(seed)
    weights = _effective_red_weights(red_probs, gamma)
    blues = _rank_blues(blue_probs)
    seen: set[tuple[int, ...]] = set()
    combos: list[tuple[int, ...]] = []
    attempts = 0
    while len(combos) < n and attempts < n * 30 + 500:
        attempts += 1
        combo = weighted_red_sample(weights, rng)
        if combo in seen:
            continue
        seen.add(combo)
        combos.append(combo)
    if len(combos) < n:
        while len(combos) < n:
            combo = tuple(sorted(rng.sample(range(1, RED_N + 1), 6)))
            if combo in seen:
                continue
            seen.add(combo)
            combos.append(combo)
    return [{"reds": list(combo), "blue": blues[j % BLUE_N]} for j, combo in enumerate(combos)]
