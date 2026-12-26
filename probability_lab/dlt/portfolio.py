"""大乐透投注组合生成：固定预算（注数 = 预算 / 单注价格）下构造“均衡覆盖”的互不相同单式票。

设计目标：
1. 后区按「对子」轮转分配 —— 每注后区是一对 (b1,b2)，12 选 2 共 66 个对子，按模型分数从高到低排序后轮转；
   注数 ≥ 66 时覆盖全部 66 个后区对子，无论开奖后区是什么，必有 1 注后区 2 码全中 → 至少中七等奖（0+2，¥5）；
2. 前区在模型高分号码中加权采样（5 码），同时用贪心多样性（新号码、新对子、新三组合）提高覆盖均衡度；
3. 所有票互不相同，最大化组合覆盖效率。
"""
from __future__ import annotations

import random
from itertools import combinations
from typing import Any

FRONT_N, BACK_N = 35, 12
PICK_FRONT, PICK_BACK = 5, 2
MAX_TICKETS = 10000          # 单张彩票 20000 元上限：非追加 10000 注 / 追加 6666 注，统一按 10000 注封顶


def _build_index_maps() -> tuple[dict[tuple[int, int], int], dict[tuple[int, int, int], int]]:
    pair_idx: dict[tuple[int, int], int] = {}
    for a in range(1, FRONT_N + 1):
        for b in range(a + 1, FRONT_N + 1):
            pair_idx[(a, b)] = len(pair_idx)
    triple_idx: dict[tuple[int, int, int], int] = {}
    for a in range(1, FRONT_N + 1):
        for b in range(a + 1, FRONT_N + 1):
            for c in range(b + 1, FRONT_N + 1):
                triple_idx[(a, b, c)] = len(triple_idx)
    return pair_idx, triple_idx


_PAIR_IDX, _TRIPLE_IDX = _build_index_maps()   # 595 对子 / 6545 三组合
PAIRS_TOTAL = len(_PAIR_IDX)                   # C(35,2) = 595
TRIPLES_TOTAL = len(_TRIPLE_IDX)               # C(35,3) = 6545
BACK_PAIRS_TOTAL = BACK_N * (BACK_N - 1) // 2  # C(12,2) = 66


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


def rank_back_pairs(back_probs: list[float]) -> list[tuple[int, int]]:
    """按模型分数降序排列全部 C(12,2)=66 个后区对子；分数相同按号码小者优先。"""
    pairs = [(a, b) for a in range(1, BACK_N + 1) for b in range(a + 1, BACK_N + 1)]
    return sorted(pairs, key=lambda ab: (-(back_probs[ab[0] - 1] + back_probs[ab[1] - 1]), ab))


def _effective_front_weights(front_probs: list[float], gamma: float = 1.6) -> list[float]:
    return [max(p, 1e-9) ** gamma for p in front_probs]


def weighted_front_sample(weights: list[float], rng: random.Random) -> tuple[int, ...]:
    """Efraimidis-Spirakis 加权无放回抽样，返回升序的 5 个前区号码。"""
    scored = [(rng.random() ** (1.0 / w), i + 1) for i, w in enumerate(weights) if w > 0]
    scored.sort(reverse=True)
    return tuple(sorted(n for _, n in scored[:PICK_FRONT]))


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
        combo = weighted_front_sample(weights, rng)
        if combo not in seen:
            seen.add(combo)
            pool.append(combo)
    return pool


def generate_portfolio(
    n_tickets: int,
    front_probs: list[float],
    back_probs: list[float],
    seed: int = 20261226,
    gamma: float = 1.6,
    vary_first: bool = False,
) -> dict[str, Any]:
    """生成均衡覆盖组合，返回 tickets（fronts/backs）与组合统计。"""
    n = max(1, min(int(n_tickets), MAX_TICKETS))
    rng = random.Random(seed)
    weights = _effective_front_weights(front_probs, gamma)
    ranked_fronts = sorted(range(1, FRONT_N + 1), key=lambda r: (-front_probs[r - 1], r))
    top_combo = tuple(sorted(ranked_fronts[:PICK_FRONT]))

    target = min(2600, max(260, 10 * n + 60))
    pool = _sample_candidates(weights, target, rng, extra=[top_combo])

    if len(pool) < n:
        all_seen = set(pool)
        while len(pool) < n:
            combo = tuple(sorted(rng.sample(range(1, FRONT_N + 1), PICK_FRONT)))
            if combo not in all_seen:
                all_seen.add(combo)
                pool.append(combo)

    num_masks: list[int] = []
    pair_masks: list[int] = []
    triple_masks: list[int] = []
    combo_prob: list[float] = []
    for combo in pool:
        nm, pm, tm = _combo_masks(combo)
        num_masks.append(nm)
        pair_masks.append(pm)
        triple_masks.append(tm)
        combo_prob.append(sum(front_probs[r - 1] for r in combo))

    selected: list[tuple[int, ...]] = []
    used = [False] * len(pool)
    num_count = [0] * (FRONT_N + 1)
    num_covered = 0
    pair_covered = 0
    triple_covered = 0

    def score_of(ci: int) -> float:
        return (1.15 * combo_prob[ci]
                + 0.55 * ((num_masks[ci] & ~num_covered).bit_count() / PICK_FRONT)
                + 0.60 * ((pair_masks[ci] & ~pair_covered).bit_count() / 10.0)
                + 0.14 * ((triple_masks[ci] & ~triple_covered).bit_count() / 10.0))

    full_scan = n <= 140
    for step in range(n):
        if step == 0 and not vary_first:
            try:
                idx = pool.index(top_combo)
            except ValueError:
                idx = 0
        elif step == 0 and vary_first:
            best_score = -1e18
            idx = 0
            for ci, combo in enumerate(pool):
                if combo == top_combo:
                    continue
                if combo_prob[ci] > best_score:
                    best_score = combo_prob[ci]
                    idx = ci
        elif full_scan:
            best_score = -1e18
            idx = 0
            for ci in range(len(pool)):
                if used[ci]:
                    continue
                sc = score_of(ci)
                if sc > best_score:
                    best_score = sc
                    idx = ci
        else:
            unused = [i for i in range(len(pool)) if not used[i]]
            if not unused:
                break
            sample_size = min(96, len(unused))
            subset = rng.sample(unused, sample_size)
            top_unused = max(unused, key=lambda i: combo_prob[i])
            if top_unused not in subset:
                subset[0] = top_unused
            best_score = -1e18
            idx = subset[0]
            for ci in subset:
                sc = score_of(ci)
                if sc > best_score:
                    best_score = sc
                    idx = ci

        used[idx] = True
        combo = pool[idx]
        selected.append(combo)
        num_covered |= num_masks[idx]
        pair_covered |= pair_masks[idx]
        triple_covered |= triple_masks[idx]
        for r in combo:
            num_count[r] += 1

    pairs = rank_back_pairs(back_probs)
    tickets = [{"fronts": list(combo), "backs": list(pairs[j % BACK_PAIRS_TOTAL])} for j, combo in enumerate(selected)]

    back_counts = [0] * (BACK_N + 1)
    pair_seen: set[tuple[int, int]] = set()
    for t in tickets:
        for b in t["backs"]:
            back_counts[b] += 1
        pair_seen.add(tuple(t["backs"]))
    stats = {
        "n_tickets": len(tickets),
        "unique_tickets": len({(tuple(t["fronts"]), tuple(t["backs"])) for t in tickets}),
        "front_coverage": sum(1 for r in range(1, FRONT_N + 1) if num_count[r] > 0),
        "back_coverage": sum(1 for b in range(1, BACK_N + 1) if back_counts[b] > 0),
        "pairs_covered": pair_covered.bit_count(),
        "pairs_total": PAIRS_TOTAL,
        "triples_covered": triple_covered.bit_count(),
        "triples_total": TRIPLES_TOTAL,
        "front_counts": {str(r): num_count[r] for r in range(1, FRONT_N + 1)},
        "back_counts": {str(b): back_counts[b] for b in range(1, BACK_N + 1)},
        "back_pairs_covered": len(pair_seen),
        "back_pairs_total": BACK_PAIRS_TOTAL,
        "all_backs_covered": all(back_counts[b] > 0 for b in range(1, BACK_N + 1)),
        "all_back_pairs_covered": len(pair_seen) >= BACK_PAIRS_TOTAL,
    }
    return {"tickets": tickets, "stats": stats}


def generate_quick_portfolio(
    n_tickets: int,
    front_probs: list[float],
    back_probs: list[float],
    seed: int = 20261226,
    gamma: float = 1.6,
) -> list[dict[str, Any]]:
    """快速构造加权不重复组合（用于加注曲线模拟，不追求最优均衡）。后区对子仍按排序轮转，注数 ≥ 66 时全覆盖。"""
    n = max(1, min(int(n_tickets), MAX_TICKETS))
    rng = random.Random(seed)
    weights = _effective_front_weights(front_probs, gamma)
    pairs = rank_back_pairs(back_probs)
    seen: set[tuple[int, ...]] = set()
    combos: list[tuple[int, ...]] = []
    attempts = 0
    while len(combos) < n and attempts < n * 30 + 500:
        attempts += 1
        combo = weighted_front_sample(weights, rng)
        if combo in seen:
            continue
        seen.add(combo)
        combos.append(combo)
    if len(combos) < n:
        while len(combos) < n:
            combo = tuple(sorted(rng.sample(range(1, FRONT_N + 1), PICK_FRONT)))
            if combo in seen:
                continue
            seen.add(combo)
            combos.append(combo)
    return [{"fronts": list(combo), "backs": list(pairs[j % BACK_PAIRS_TOTAL])} for j, combo in enumerate(combos)]