"""双色球多模型选号（下篇）：周期节奏 KDE、定位分布、在线逻辑回归与自适应 Hedge 集成。

基础模型与元数据定义在 model_base.py；本模块重新导出全部公共名称，
外部只需 `from ssq.models import ...`。
"""
from __future__ import annotations

import math
from collections import deque
from typing import Any

from .model_base import (  # noqa: F401  (re-export)
    ALL_KEYS,
    BASE_KEYS,
    BLUE_N,
    ENSEMBLE_KEY,
    MODEL_META,
    PRIOR_B,
    PRIOR_R,
    RED_N,
    BayesModel,
    HotEWMA,
    MarkovModel,
    OmissionModel,
    UniformModel,
    _logit,
    _norm,
    _normalize_log_weights,
    _sigmoid,
)

# ---------------------------------------------------------------------------
def _build_kernel(bins: int, bw: float) -> list[list[float]]:
    table = []
    for x in range(bins + 1):
        row = [0.0] * (bins + 1)
        for g in range(1, bins + 1):
            d = (x - g) / bw
            row[g] = math.exp(-0.5 * d * d)
        table.append(row)
    return table


_KERNEL_R = _build_kernel(80, 2.5)
_KERNEL_B = _build_kernel(120, 5.0)


class RhythmModel:
    def __init__(self, base: float = 0.45):
        self.bins_r, self.bins_b = 80, 120
        self.hist_r = [[0.0] * (self.bins_r + 1) for _ in range(RED_N)]
        self.hist_b = [[0.0] * (self.bins_b + 1) for _ in range(BLUE_N)]
        self.seen_r = [False] * RED_N
        self.seen_b = [False] * BLUE_N
        self.om_r = [0] * RED_N
        self.om_b = [0] * BLUE_N
        self.base = base

    def probs(self):
        kr, kb = _KERNEL_R, _KERNEL_B
        base = self.base
        sr = []
        for i in range(RED_N):
            x = self.om_r[i] + 1
            if x > self.bins_r:
                x = self.bins_r
            row = kr[x]
            h = self.hist_r[i]
            sr.append(base + sum(h[g] * row[g] for g in range(1, self.bins_r + 1)))
        sb = []
        for i in range(BLUE_N):
            x = self.om_b[i] + 1
            if x > self.bins_b:
                x = self.bins_b
            row = kb[x]
            h = self.hist_b[i]
            sb.append(base + sum(h[g] * row[g] for g in range(1, self.bins_b + 1)))
        return _norm(sr, 6), _norm(sb, 1)

    def update(self, reds, blue):
        rset = set(reds)
        for i in range(RED_N):
            if (i + 1) in rset:
                if self.seen_r[i]:
                    gap = self.om_r[i] + 1
                    if gap > self.bins_r:
                        gap = self.bins_r
                    self.hist_r[i][gap] += 1.0
                self.seen_r[i] = True
                self.om_r[i] = 0
            else:
                self.om_r[i] += 1
        for i in range(BLUE_N):
            if (i + 1) == blue:
                if self.seen_b[i]:
                    gap = self.om_b[i] + 1
                    if gap > self.bins_b:
                        gap = self.bins_b
                    self.hist_b[i][gap] += 1.0
                self.seen_b[i] = True
                self.om_b[i] = 0
            else:
                self.om_b[i] += 1


# ---------------------------------------------------------------------------
# 6. 定位分布
# ---------------------------------------------------------------------------
class PositionalModel:
    def __init__(self, halflife_r: float = 45.0, halflife_b: float = 28.0, prior: float = 24.0):
        self.dr = 0.5 ** (1.0 / halflife_r)
        self.db = 0.5 ** (1.0 / halflife_b)
        self.pos = [[0.0] * RED_N for _ in range(6)]
        self.pos_t = [0.0] * 6
        self.bc = [0.0] * BLUE_N
        self.bt = 0.0
        self.prior = prior

    def probs(self):
        prior_p = self.prior / RED_N
        pr = [0.0] * RED_N
        for k in range(6):
            pk = self.pos[k]
            pt = self.pos_t[k] + self.prior
            for i in range(RED_N):
                pr[i] += (pk[i] + prior_p) / pt
        pb = [(self.bc[i] + self.prior * PRIOR_B) / (self.bt + self.prior) for i in range(BLUE_N)]
        return _norm(pr, 6), _norm(pb, 1)

    def update(self, reds, blue):
        dr = self.dr
        for k in range(6):
            row = self.pos[k]
            for i in range(RED_N):
                row[i] *= dr
            row[reds[k] - 1] += 1.0
            self.pos_t[k] = self.pos_t[k] * dr + 1.0
        db = self.db
        self.bc = [x * db for x in self.bc]
        self.bt = self.bt * db + 1.0
        self.bc[blue - 1] += 1.0


# ---------------------------------------------------------------------------
# 7. 在线逻辑回归
# ---------------------------------------------------------------------------
class LogisticModel:
    def __init__(self, lr_r: float = 0.03, lr_b: float = 0.02, l2: float = 1e-4, decay: float = 0.94):
        # 红球 10 维特征
        self.wr = [_logit(PRIOR_R)] + [0.0] * 9
        self.om_r = [0] * RED_N
        self.p1_r = [0] * RED_N
        self.p2_r = [0] * RED_N
        self.c10_r = [0] * RED_N
        self.c30_r = [0] * RED_N
        self.c100_r = [0] * RED_N
        self.q10_r: deque = deque()
        self.q30_r: deque = deque()
        self.q100_r: deque = deque()
        self.ew_r = [0.0] * RED_N
        self.ewt_r = 0.0
        self.gc_r = [0] * RED_N
        self.gn = 0
        # 蓝球 10 维特征
        self.wb = [_logit(PRIOR_B)] + [0.0] * 9
        self.om_b = [0] * BLUE_N
        self.p1_b = [0] * BLUE_N
        self.p2_b = [0] * BLUE_N
        self.p3_b = [0] * BLUE_N
        self.c10_b = [0] * BLUE_N
        self.c30_b = [0] * BLUE_N
        self.c100_b = [0] * BLUE_N
        self.q10_b: deque = deque()
        self.q30_b: deque = deque()
        self.q100_b: deque = deque()
        self.ew_b = [0.0] * BLUE_N
        self.ewt_b = 0.0
        self.gc_b = [0] * BLUE_N
        self.gnb = 0
        self.lr_r = lr_r
        self.lr_b = lr_b
        self.l2 = l2
        self.decay = decay

    # ---- 特征 ----
    def _features_red(self) -> list[list[float]]:
        gn = self.gn
        ew_t = self.ewt_r if self.ewt_r > 0 else 1.0
        p1, p2 = self.p1_r, self.p2_r
        feats = []
        for i in range(RED_N):
            prev1 = p1[i]
            neigh = 0.0
            cnt = 0
            if i > 0:
                cnt += 1
                neigh += p1[i - 1]
            if i < RED_N - 1:
                cnt += 1
                neigh += p1[i + 1]
            x = [
                1.0,
                self.c10_r[i] / 10.0,
                self.c30_r[i] / 30.0,
                self.c100_r[i] / 100.0,
                self.ew_r[i] / ew_t,
                (self.gc_r[i] + 6.0) / (gn + 33.0),
                min(self.om_r[i], 40) / 20.0 - 1.0,
                float(prev1),
                float(p2[i]),
                neigh / cnt,
            ]
            feats.append(x)
        return feats

    def _features_blue(self) -> list[list[float]]:
        gnb = self.gnb
        ew_t = self.ewt_b if self.ewt_b > 0 else 1.0
        feats = []
        for i in range(BLUE_N):
            x = [
                1.0,
                self.c10_b[i] / 10.0,
                self.c30_b[i] / 30.0,
                self.c100_b[i] / 100.0,
                self.ew_b[i] / ew_t,
                (self.gc_b[i] + 1.0) / (gnb + 16.0),
                min(self.om_b[i], 80) / 40.0 - 1.0,
                float(self.p1_b[i]),
                float(self.p2_b[i]),
                float(self.p3_b[i]),
            ]
            feats.append(x)
        return feats

    def probs(self):
        fr = self._features_red()
        w = self.wr
        pr = []
        for x in fr:
            z = 0.0
            for a, b in zip(w, x):
                z += a * b
            pr.append(_sigmoid(z))
        fb = self._features_blue()
        wb = self.wb
        pb = []
        for x in fb:
            z = 0.0
            for a, b in zip(wb, x):
                z += a * b
            pb.append(_sigmoid(z))
        return _norm(pr, 6), _norm(pb, 1)

    def _sgd(self, w, feats, labels, lr):
        l2 = self.l2
        for x, y in zip(feats, labels):
            z = 0.0
            for a, b in zip(w, x):
                z += a * b
            p = _sigmoid(z)
            err = y - p
            for j in range(len(w)):
                w[j] += lr * (err * x[j] - l2 * w[j])

    def update(self, reds, blue):
        rset = set(reds)
        # 先更新权重（使用开奖前的特征）
        fr = self._features_red()
        labels_r = [1.0 if (i + 1) in rset else 0.0 for i in range(RED_N)]
        self._sgd(self.wr, fr, labels_r, self.lr_r)
        fb = self._features_blue()
        labels_b = [1.0 if (i + 1) == blue else 0.0 for i in range(BLUE_N)]
        self._sgd(self.wb, fb, labels_b, self.lr_b)
        # ---- 红球状态 ----
        for i in range(RED_N):
            self.om_r[i] = 0 if (i + 1) in rset else self.om_r[i] + 1
        drawn_idx = tuple(r - 1 for r in reds)
        self.p2_r = self.p1_r[:]
        p1 = [0] * RED_N
        for idx in drawn_idx:
            p1[idx] = 1
        self.p1_r = p1
        # 滑动计数
        self.q10_r.append(drawn_idx)
        for idx in drawn_idx:
            self.c10_r[idx] += 1
        if len(self.q10_r) > 10:
            old = self.q10_r.popleft()
            for idx in old:
                self.c10_r[idx] -= 1
        self.q30_r.append(drawn_idx)
        for idx in drawn_idx:
            self.c30_r[idx] += 1
        if len(self.q30_r) > 30:
            old = self.q30_r.popleft()
            for idx in old:
                self.c30_r[idx] -= 1
        self.q100_r.append(drawn_idx)
        for idx in drawn_idx:
            self.c100_r[idx] += 1
        if len(self.q100_r) > 100:
            old = self.q100_r.popleft()
            for idx in old:
                self.c100_r[idx] -= 1
        d = self.decay
        self.ew_r = [x * d for x in self.ew_r]
        for idx in drawn_idx:
            self.ew_r[idx] += 1.0
            self.gc_r[idx] += 1
        self.ewt_r = self.ewt_r * d + 6.0
        self.gn += 1
        # ---- 蓝球状态 ----
        for i in range(BLUE_N):
            self.om_b[i] = 0 if (i + 1) == blue else self.om_b[i] + 1
        bidx = blue - 1
        self.p3_b = self.p2_b[:]
        self.p2_b = self.p1_b[:]
        p1b = [0] * BLUE_N
        p1b[bidx] = 1
        self.p1_b = p1b
        self.q10_b.append(bidx)
        self.c10_b[bidx] += 1
        if len(self.q10_b) > 10:
            self.c10_b[self.q10_b.popleft()] -= 1
        self.q30_b.append(bidx)
        self.c30_b[bidx] += 1
        if len(self.q30_b) > 30:
            self.c30_b[self.q30_b.popleft()] -= 1
        self.q100_b.append(bidx)
        self.c100_b[bidx] += 1
        if len(self.q100_b) > 100:
            self.c100_b[self.q100_b.popleft()] -= 1
        self.ew_b = [x * d for x in self.ew_b]
        self.ew_b[bidx] += 1.0
        self.ewt_b = self.ewt_b * d + 1.0
        self.gc_b[bidx] += 1
        self.gnb += 1


def build_base_models() -> dict[str, Any]:
    return {
        "uniform": UniformModel(),
        "hot": HotEWMA(),
        "omission": OmissionModel(),
        "markov": MarkovModel(),
        "bayes": BayesModel(),
        "rhythm": RhythmModel(),
        "positional": PositionalModel(),
        "logistic": LogisticModel(),
    }


# ---------------------------------------------------------------------------
# 8. 自适应 Hedge 集成
# ---------------------------------------------------------------------------
class AdaptiveEnsemble:
    def __init__(self, bases: dict[str, Any] | None = None, eta: float = 0.6, weight_floor: float = 0.01):
        self.bases = bases if bases is not None else build_base_models()
        self.keys = list(self.bases.keys())
        self.eta = eta
        self.weight_floor = weight_floor
        self.weights = {k: 1.0 / len(self.keys) for k in self.keys}
        self.history: list[dict[str, Any]] = []

    def probs(self):
        pr = [0.0] * RED_N
        pb = [0.0] * BLUE_N
        for k, m in self.bases.items():
            r, b = m.probs()
            w = self.weights[k]
            for i in range(RED_N):
                pr[i] += w * r[i]
            for i in range(BLUE_N):
                pb[i] += w * b[i]
        return _norm(pr, 6), _norm(pb, 1)

    def update(self, reds, blue, issue: str | None = None, record: bool = False):
        # 1) 用开奖前各模型概率计算对数似然
        ll: dict[str, float] = {}
        for k, m in self.bases.items():
            r, b = m.probs()
            s = 0.0
            for red in reds:
                s += math.log(max(r[red - 1], 1e-12))
            s += math.log(max(b[blue - 1], 1e-12))
            ll[k] = s
        # 均匀随机模型对任意一期的对数似然是常数
        base_ll = 6.0 * math.log(PRIOR_R) + math.log(PRIOR_B)
        # 2) 指数权重更新（相对均匀基线的对数似然优势）
        raw = {}
        eta = self.eta
        for k in self.keys:
            adv = max(-30.0, min(30.0, ll[k] - base_ll))
            raw[k] = self.weights[k] * math.exp(eta * adv)
        total = sum(raw.values())
        for k in self.keys:
            self.weights[k] = max(self.weight_floor, raw[k] / total)
        total = sum(self.weights.values())
        for k in self.keys:
            self.weights[k] /= total
        # 3) 更新基础模型
        for m in self.bases.values():
            m.update(reds, blue)
        if record:
            self.history.append({"issue": issue, "weights": dict(self.weights)})


def build_ensemble() -> AdaptiveEnsemble:
    bases = build_base_models()
    bases.pop("uniform", None)  # 均匀随机只作外部对照基线，不参与自适应加权
    return AdaptiveEnsemble(bases)


def rank_numbers(probs: list[float]) -> list[int]:
    """按概率降序返回号码（1-based），概率相同则号码小者在前。"""
    return sorted(range(1, len(probs) + 1), key=lambda n: (-probs[n - 1], n))
