"""超级大乐透多模型选号：每个模型对 35 个前区号码（选 5）、12 个后区号码（选 2）输出下期出现概率。

全部模型均为因果（walk-forward）实现：
`probs()` 只使用当前已观察到的历史，`update(fronts, backs)` 在本期开奖揭示后更新状态。
模型体系与双色球保持一致（8 个基础策略 + 自适应 Hedge 集成），参数按大乐透的号码空间重新标定。
"""
from __future__ import annotations

import math
from collections import deque
from typing import Any

FRONT_N, BACK_N = 35, 12
PICK_FRONT, PICK_BACK = 5, 2
PRIOR_F = PICK_FRONT / FRONT_N      # 1/7
PRIOR_B = PICK_BACK / BACK_N        # 1/6
GAP_F = FRONT_N / PICK_FRONT        # 平均间隔 7 期
GAP_B = BACK_N / PICK_BACK          # 平均间隔 6 期


def _norm(p: list[float], total: float) -> list[float]:
    s = sum(p)
    if s <= 0:
        return [total / len(p)] * len(p)
    k = total / s
    return [x * k for x in p]


def _logit(p: float) -> float:
    return math.log(p / (1.0 - p))


def _sigmoid(z: float) -> float:
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    e = math.exp(z)
    return e / (1.0 + e)


def _normalize_log_weights(logw: list[float], total: float) -> list[float]:
    m = max(logw)
    w = [math.exp(x - m) for x in logw]
    return _norm(w, total)


# ---------------------------------------------------------------------------
# 模型元数据（供前端展示）
# ---------------------------------------------------------------------------
MODEL_META: dict[str, dict[str, Any]] = {
    "uniform": {
        "key": "uniform",
        "name": "均匀随机",
        "short": "均匀随机基线",
        "family": "基线",
        "color": "#94a3b8",
        "desc": "每个号码等概率，不利用任何历史信息，用来检验其它模型是否真的优于“闭眼机选”。",
        "logic": "前区每个号码概率 5/35，后区每个号码概率 2/12；组合内号码无重复。",
        "source": "概率论基线",
    },
    "hot": {
        "key": "hot",
        "name": "近势热号 EWMA",
        "short": "近势热号",
        "family": "频率统计",
        "color": "#e0533d",
        "desc": "给近期开奖更高权重（指数衰减），追随最近一段时间的相对热号。",
        "logic": "每个号码维护衰减计数：新一期权重 1，每期按 0.5^(1/15) 衰减，再除以总权重得到出现概率。",
        "source": "指数加权移动平均（EWMA）",
    },
    "omission": {
        "key": "omission",
        "name": "遗漏回补",
        "short": "遗漏回补",
        "family": "遗漏统计",
        "color": "#d98b2b",
        "desc": "当前遗漏越接近或超过历史平均间隔的号码，得分越高，押注“冷号回补”。",
        "logic": "前区平均间隔 7 期（35/5）、后区 6 期（12/2）；权重 = exp(β·(当前遗漏 − 平均间隔)/间隔)，再归一化。",
        "source": "遗漏值均值回归（民间常用思路）",
    },
    "markov": {
        "key": "markov",
        "name": "马尔可夫转移",
        "short": "马尔可夫",
        "family": "状态转移",
        "color": "#7c5cd6",
        "desc": "按“上期是否出现”把每个号码分成两种状态，统计状态间的转移概率。",
        "logic": "对每个号码估计 P(下期出现 | 上期出现/未出现)，用拉普拉斯平滑并归一化（后区按上期是否在 2 个后区号中划分状态）。",
        "source": "一阶马尔可夫链",
    },
    "bayes": {
        "key": "bayes",
        "name": "贝叶斯收缩",
        "short": "贝叶斯",
        "family": "贝叶斯统计",
        "color": "#2f7de1",
        "desc": "用全历史频率作先验，用最近 100 期频率作似然，做经验贝叶斯收缩。",
        "logic": "p = (近 100 期次数 + κ·全史频率) / (期数 + κ)，前区 κ=40、后区 κ=60。",
        "source": "Beta-Binomial 经验贝叶斯",
    },
    "rhythm": {
        "key": "rhythm",
        "name": "周期节奏 KDE",
        "short": "周期节奏",
        "family": "间隔分布",
        "color": "#12a594",
        "desc": "统计每个号码历史“回归间隔”的分布，当前间隔越落在其常见间隔附近，得分越高。",
        "logic": "对每个号码的间隔直方图做高斯核密度估计（前区带宽 2.5 期、后区带宽 3.0 期），在“当前遗漏+1”处取值。",
        "source": "核密度估计（KDE）",
    },
    "positional": {
        "key": "positional",
        "name": "定位分布",
        "short": "定位分布",
        "family": "位置结构",
        "color": "#b25cc4",
        "desc": "前区从小到大排序后第 1~5 位、后区排序后第 1~2 位各有不同的号码分布，分别建模再汇总。",
        "logic": "前区 5 个位置各自维护 EWMA 分布（半衰期 45 期），号码概率 = 它在 5 个位置上的概率之和；后区 2 个位置同样建模（半衰期 28 期）。",
        "source": "定位走势 / 位置概率模型",
    },
    "logistic": {
        "key": "logistic",
        "name": "在线逻辑回归",
        "short": "逻辑回归",
        "family": "机器学习",
        "color": "#3d4f9f",
        "desc": "把每个号码是否出现当作二分类问题，在线学习频率、遗漏、上期状态、邻号等特征的权重。",
        "logic": "10 维特征（偏差、近 10/30/100 期频率、EWMA、全史频率、遗漏、近期状态、邻号热度），SGD 逐期更新权重，逻辑函数输出概率。",
        "source": "在线 Logistic Regression（SGD）",
    },
    "ensemble": {
        "key": "ensemble",
        "name": "自适应 Hedge 集成",
        "short": "自适应集成",
        "family": "集成学习",
        "color": "#c8102e",
        "desc": "把 7 个策略模型按滚动表现动态加权：每期开奖后，给对数似然更高的模型更高权重，形成逐步优化的计算规则。",
        "logic": "权重 w_m ∝ w_m · exp(η · (logL_m − logL_均匀))，η=0.6，单模型权重下限 1%；预测概率为 7 个策略模型的加权平均（均匀随机只作外部基线）。",
        "source": "Online Hedge / Exponentially Weighted Average",
    },
}

BASE_KEYS = ["uniform", "hot", "omission", "markov", "bayes", "rhythm", "positional", "logistic"]
ENSEMBLE_KEY = "ensemble"
ALL_KEYS = BASE_KEYS + [ENSEMBLE_KEY]


# ---------------------------------------------------------------------------
# 0. 均匀随机
# ---------------------------------------------------------------------------
class UniformModel:
    def probs(self):
        return [PRIOR_F] * FRONT_N, [PRIOR_B] * BACK_N

    def update(self, fronts, backs):
        return None


# ---------------------------------------------------------------------------
# 1. 近势热号 EWMA
# ---------------------------------------------------------------------------
class HotEWMA:
    def __init__(self, halflife_f: float = 15.0, halflife_b: float = 15.0, prior_weight: float = 24.0):
        self.df = 0.5 ** (1.0 / halflife_f)
        self.db = 0.5 ** (1.0 / halflife_b)
        self.fc = [0.0] * FRONT_N
        self.ft = 0.0
        self.bc = [0.0] * BACK_N
        self.bt = 0.0
        self.prior = prior_weight

    def probs(self):
        pf = [(self.fc[i] + self.prior * PRIOR_F) / (self.ft + self.prior) for i in range(FRONT_N)]
        pb = [(self.bc[i] + self.prior * PRIOR_B) / (self.bt + self.prior) for i in range(BACK_N)]
        return _norm(pf, PICK_FRONT), _norm(pb, PICK_BACK)

    def update(self, fronts, backs):
        d = self.df
        self.fc = [x * d for x in self.fc]
        self.ft = self.ft * d + PICK_FRONT
        for r in fronts:
            self.fc[r - 1] += 1.0
        d = self.db
        self.bc = [x * d for x in self.bc]
        self.bt = self.bt * d + PICK_BACK
        for b in backs:
            self.bc[b - 1] += 1.0


# ---------------------------------------------------------------------------
# 2. 遗漏回补
# ---------------------------------------------------------------------------
class OmissionModel:
    def __init__(self, beta_f: float = 0.55, beta_b: float = 0.5):
        self.om_f = [0] * FRONT_N
        self.om_b = [0] * BACK_N
        self.beta_f = beta_f
        self.beta_b = beta_b

    def probs(self):
        lf = [self.beta_f * (self.om_f[i] - GAP_F) / GAP_F for i in range(FRONT_N)]
        lb = [self.beta_b * (self.om_b[i] - GAP_B) / GAP_B for i in range(BACK_N)]
        return _normalize_log_weights(lf, PICK_FRONT), _normalize_log_weights(lb, PICK_BACK)

    def update(self, fronts, backs):
        fset, bset = set(fronts), set(backs)
        for i in range(FRONT_N):
            self.om_f[i] = 0 if (i + 1) in fset else self.om_f[i] + 1
        for i in range(BACK_N):
            self.om_b[i] = 0 if (i + 1) in bset else self.om_b[i] + 1


# ---------------------------------------------------------------------------
# 3. 马尔可夫转移
# ---------------------------------------------------------------------------
class MarkovModel:
    def __init__(self, alpha_f: float = 14.0, alpha_b: float = 24.0):
        self.fc = [[[0, 0], [0, 0]] for _ in range(FRONT_N)]
        self.bc = [[[0, 0], [0, 0]] for _ in range(BACK_N)]
        self.prev_f = [0] * FRONT_N
        self.prev_b = [0] * BACK_N
        self.alpha_f = alpha_f
        self.alpha_b = alpha_b

    def probs(self):
        pf = []
        for i in range(FRONT_N):
            c = self.fc[i][self.prev_f[i]]
            pf.append((c[1] + self.alpha_f * PRIOR_F) / (c[0] + c[1] + self.alpha_f))
        pb = []
        for i in range(BACK_N):
            c = self.bc[i][self.prev_b[i]]
            pb.append((c[1] + self.alpha_b * PRIOR_B) / (c[0] + c[1] + self.alpha_b))
        return _norm(pf, PICK_FRONT), _norm(pb, PICK_BACK)

    def update(self, fronts, backs):
        fset, bset = set(fronts), set(backs)
        for i in range(FRONT_N):
            y = 1 if (i + 1) in fset else 0
            self.fc[i][self.prev_f[i]][y] += 1
            self.prev_f[i] = y
        for i in range(BACK_N):
            y = 1 if (i + 1) in bset else 0
            self.bc[i][self.prev_b[i]][y] += 1
            self.prev_b[i] = y


# ---------------------------------------------------------------------------
# 4. 贝叶斯收缩
# ---------------------------------------------------------------------------
class BayesModel:
    def __init__(self, window: int = 100, kappa_f: float = 40.0, kappa_b: float = 60.0, prior_strength: float = 12.0):
        self.window = window
        self.kappa_f = kappa_f
        self.kappa_b = kappa_b
        self.prior_strength = prior_strength
        self.gc_f = [0] * FRONT_N
        self.gc_b = [0] * BACK_N
        self.gn = 0
        self.wc_f = [0] * FRONT_N
        self.wc_b = [0] * BACK_N
        self.queue: deque = deque()

    def probs(self):
        n = len(self.queue)
        gn = self.gn
        pf, pb = [], []
        for i in range(FRONT_N):
            g = (self.gc_f[i] + self.prior_strength * PRIOR_F) / (gn + self.prior_strength)
            pf.append((self.wc_f[i] + self.kappa_f * g) / (n + self.kappa_f))
        for i in range(BACK_N):
            g = (self.gc_b[i] + self.prior_strength * PRIOR_B) / (gn + self.prior_strength)
            pb.append((self.wc_b[i] + self.kappa_b * g) / (n + self.kappa_b))
        return _norm(pf, PICK_FRONT), _norm(pb, PICK_BACK)

    def update(self, fronts, backs):
        ftuple, btuple = tuple(fronts), tuple(backs)
        if len(self.queue) >= self.window:
            old_f, old_b = self.queue.popleft()
            for r in old_f:
                self.wc_f[r - 1] -= 1
            for b in old_b:
                self.wc_b[b - 1] -= 1
        self.queue.append((ftuple, btuple))
        for r in fronts:
            self.wc_f[r - 1] += 1
            self.gc_f[r - 1] += 1
        for b in backs:
            self.wc_b[b - 1] += 1
            self.gc_b[b - 1] += 1
        self.gn += 1


# ---------------------------------------------------------------------------
# 5. 周期节奏 KDE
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


_KERNEL_F = _build_kernel(70, 2.5)
_KERNEL_B = _build_kernel(60, 3.0)


class RhythmModel:
    def __init__(self, base: float = 0.45):
        self.bins_f, self.bins_b = 70, 60
        self.hist_f = [[0.0] * (self.bins_f + 1) for _ in range(FRONT_N)]
        self.hist_b = [[0.0] * (self.bins_b + 1) for _ in range(BACK_N)]
        self.seen_f = [False] * FRONT_N
        self.seen_b = [False] * BACK_N
        self.om_f = [0] * FRONT_N
        self.om_b = [0] * BACK_N
        self.base = base

    def probs(self):
        kf, kb = _KERNEL_F, _KERNEL_B
        base = self.base
        sf = []
        for i in range(FRONT_N):
            x = min(self.om_f[i] + 1, self.bins_f)
            row = kf[x]
            h = self.hist_f[i]
            sf.append(base + sum(h[g] * row[g] for g in range(1, self.bins_f + 1)))
        sb = []
        for i in range(BACK_N):
            x = min(self.om_b[i] + 1, self.bins_b)
            row = kb[x]
            h = self.hist_b[i]
            sb.append(base + sum(h[g] * row[g] for g in range(1, self.bins_b + 1)))
        return _norm(sf, PICK_FRONT), _norm(sb, PICK_BACK)

    def update(self, fronts, backs):
        fset, bset = set(fronts), set(backs)
        for i in range(FRONT_N):
            if (i + 1) in fset:
                if self.seen_f[i]:
                    gap = min(self.om_f[i] + 1, self.bins_f)
                    self.hist_f[i][gap] += 1.0
                self.seen_f[i] = True
                self.om_f[i] = 0
            else:
                self.om_f[i] += 1
        for i in range(BACK_N):
            if (i + 1) in bset:
                if self.seen_b[i]:
                    gap = min(self.om_b[i] + 1, self.bins_b)
                    self.hist_b[i][gap] += 1.0
                self.seen_b[i] = True
                self.om_b[i] = 0
            else:
                self.om_b[i] += 1


# ---------------------------------------------------------------------------
# 6. 定位分布（前区 5 个位置 + 后区 2 个位置）
# ---------------------------------------------------------------------------
class PositionalModel:
    def __init__(self, halflife_f: float = 45.0, halflife_b: float = 28.0, prior: float = 24.0):
        self.df = 0.5 ** (1.0 / halflife_f)
        self.db = 0.5 ** (1.0 / halflife_b)
        self.pos_f = [[0.0] * FRONT_N for _ in range(PICK_FRONT)]
        self.pos_ft = [0.0] * PICK_FRONT
        self.pos_b = [[0.0] * BACK_N for _ in range(PICK_BACK)]
        self.pos_bt = [0.0] * PICK_BACK
        self.prior = prior

    def probs(self):
        prior_f = self.prior / FRONT_N
        pf = [0.0] * FRONT_N
        for k in range(PICK_FRONT):
            row = self.pos_f[k]
            pt = self.pos_ft[k] + self.prior
            for i in range(FRONT_N):
                pf[i] += (row[i] + prior_f) / pt
        prior_b = self.prior / BACK_N
        pb = [0.0] * BACK_N
        for k in range(PICK_BACK):
            row = self.pos_b[k]
            pt = self.pos_bt[k] + self.prior
            for i in range(BACK_N):
                pb[i] += (row[i] + prior_b) / pt
        return _norm(pf, PICK_FRONT), _norm(pb, PICK_BACK)

    def update(self, fronts, backs):
        df = self.df
        sf = sorted(fronts)
        for k in range(PICK_FRONT):
            row = self.pos_f[k]
            for i in range(FRONT_N):
                row[i] *= df
            row[sf[k] - 1] += 1.0
            self.pos_ft[k] = self.pos_ft[k] * df + 1.0
        db = self.db
        sb = sorted(backs)
        for k in range(PICK_BACK):
            row = self.pos_b[k]
            for i in range(BACK_N):
                row[i] *= db
            row[sb[k] - 1] += 1.0
            self.pos_bt[k] = self.pos_bt[k] * db + 1.0


# ---------------------------------------------------------------------------
# 7. 在线逻辑回归
# ---------------------------------------------------------------------------
class LogisticModel:
    def __init__(self, lr_f: float = 0.03, lr_b: float = 0.02, l2: float = 1e-4, decay: float = 0.94):
        self.wf = [_logit(PRIOR_F)] + [0.0] * 9
        self.om_f = [0] * FRONT_N
        self.p1_f = [0] * FRONT_N
        self.p2_f = [0] * FRONT_N
        self.c10_f = [0] * FRONT_N
        self.c30_f = [0] * FRONT_N
        self.c100_f = [0] * FRONT_N
        self.q10_f: deque = deque()
        self.q30_f: deque = deque()
        self.q100_f: deque = deque()
        self.ew_f = [0.0] * FRONT_N
        self.ewt_f = 0.0
        self.gc_f = [0] * FRONT_N
        self.gn = 0

        self.wb = [_logit(PRIOR_B)] + [0.0] * 9
        self.om_b = [0] * BACK_N
        self.p1_b = [0] * BACK_N
        self.p2_b = [0] * BACK_N
        self.p3_b = [0] * BACK_N
        self.c10_b = [0] * BACK_N
        self.c30_b = [0] * BACK_N
        self.c100_b = [0] * BACK_N
        self.q10_b: deque = deque()
        self.q30_b: deque = deque()
        self.q100_b: deque = deque()
        self.ew_b = [0.0] * BACK_N
        self.ewt_b = 0.0
        self.gc_b = [0] * BACK_N
        self.gnb = 0
        self.lr_f = lr_f
        self.lr_b = lr_b
        self.l2 = l2
        self.decay = decay

    def _features_front(self) -> list[list[float]]:
        gn = self.gn
        ew_t = self.ewt_f if self.ewt_f > 0 else 1.0
        p1, p2 = self.p1_f, self.p2_f
        feats = []
        for i in range(FRONT_N):
            prev1 = p1[i]
            neigh = 0.0
            cnt = 0
            if i > 0:
                cnt += 1
                neigh += p1[i - 1]
            if i < FRONT_N - 1:
                cnt += 1
                neigh += p1[i + 1]
            feats.append([
                1.0,
                self.c10_f[i] / 10.0,
                self.c30_f[i] / 30.0,
                self.c100_f[i] / 100.0,
                self.ew_f[i] / ew_t,
                (self.gc_f[i] + 5.0) / (gn + 35.0),
                min(self.om_f[i], 50) / 25.0 - 1.0,
                float(prev1),
                float(p2[i]),
                neigh / cnt,
            ])
        return feats

    def _features_back(self) -> list[list[float]]:
        gnb = self.gnb
        ew_t = self.ewt_b if self.ewt_b > 0 else 1.0
        feats = []
        for i in range(BACK_N):
            feats.append([
                1.0,
                self.c10_b[i] / 10.0,
                self.c30_b[i] / 30.0,
                self.c100_b[i] / 100.0,
                self.ew_b[i] / ew_t,
                (self.gc_b[i] + 2.0) / (gnb + 12.0),
                min(self.om_b[i], 60) / 30.0 - 1.0,
                float(self.p1_b[i]),
                float(self.p2_b[i]),
                float(self.p3_b[i]),
            ])
        return feats

    def probs(self):
        pf = []
        for x in self._features_front():
            z = 0.0
            for a, b in zip(self.wf, x):
                z += a * b
            pf.append(_sigmoid(z))
        pb = []
        for x in self._features_back():
            z = 0.0
            for a, b in zip(self.wb, x):
                z += a * b
            pb.append(_sigmoid(z))
        return _norm(pf, PICK_FRONT), _norm(pb, PICK_BACK)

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

    def update(self, fronts, backs):
        fset, bset = set(fronts), set(backs)
        # 先用开奖前特征更新权重
        self._sgd(self.wf, self._features_front(), [1.0 if (i + 1) in fset else 0.0 for i in range(FRONT_N)], self.lr_f)
        self._sgd(self.wb, self._features_back(), [1.0 if (i + 1) in bset else 0.0 for i in range(BACK_N)], self.lr_b)
        # ---- 前区状态 ----
        for i in range(FRONT_N):
            self.om_f[i] = 0 if (i + 1) in fset else self.om_f[i] + 1
        drawn_f = tuple(r - 1 for r in fronts)
        self.p2_f = self.p1_f[:]
        p1 = [0] * FRONT_N
        for idx in drawn_f:
            p1[idx] = 1
        self.p1_f = p1
        for q, cnt, lim, arr in ((self.q10_f, self.c10_f, 10, None), (self.q30_f, self.c30_f, 30, None), (self.q100_f, self.c100_f, 100, None)):
            q.append(drawn_f)
            for idx in drawn_f:
                cnt[idx] += 1
            if len(q) > lim:
                for idx in q.popleft():
                    cnt[idx] -= 1
        d = self.decay
        self.ew_f = [x * d for x in self.ew_f]
        for idx in drawn_f:
            self.ew_f[idx] += 1.0
            self.gc_f[idx] += 1
        self.ewt_f = self.ewt_f * d + float(PICK_FRONT)
        self.gn += 1
        # ---- 后区状态 ----
        for i in range(BACK_N):
            self.om_b[i] = 0 if (i + 1) in bset else self.om_b[i] + 1
        drawn_b = tuple(b - 1 for b in backs)
        self.p3_b = self.p2_b[:]
        self.p2_b = self.p1_b[:]
        p1b = [0] * BACK_N
        for idx in drawn_b:
            p1b[idx] = 1
        self.p1_b = p1b
        for q, cnt, lim in ((self.q10_b, self.c10_b, 10), (self.q30_b, self.c30_b, 30), (self.q100_b, self.c100_b, 100)):
            q.append(drawn_b)
            for idx in drawn_b:
                cnt[idx] += 1
            if len(q) > lim:
                for idx in q.popleft():
                    cnt[idx] -= 1
        self.ew_b = [x * d for x in self.ew_b]
        for idx in drawn_b:
            self.ew_b[idx] += 1.0
            self.gc_b[idx] += 1
        self.ewt_b = self.ewt_b * d + float(PICK_BACK)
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
        pf = [0.0] * FRONT_N
        pb = [0.0] * BACK_N
        for k, m in self.bases.items():
            f, b = m.probs()
            w = self.weights[k]
            for i in range(FRONT_N):
                pf[i] += w * f[i]
            for i in range(BACK_N):
                pb[i] += w * b[i]
        return _norm(pf, PICK_FRONT), _norm(pb, PICK_BACK)

    def update(self, fronts, backs, issue: str | None = None, record: bool = False):
        ll: dict[str, float] = {}
        for k, m in self.bases.items():
            f, b = m.probs()
            s = 0.0
            for x in fronts:
                s += math.log(max(f[x - 1], 1e-12))
            for x in backs:
                s += math.log(max(b[x - 1], 1e-12))
            ll[k] = s
        base_ll = PICK_FRONT * math.log(PRIOR_F) + PICK_BACK * math.log(PRIOR_B)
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
        for m in self.bases.values():
            m.update(fronts, backs)
        if record:
            self.history.append({"issue": issue, "weights": dict(self.weights)})


def build_ensemble() -> AdaptiveEnsemble:
    bases = build_base_models()
    bases.pop("uniform", None)  # 均匀随机只作外部对照基线，不参与自适应加权
    return AdaptiveEnsemble(bases)


def rank_numbers(probs: list[float]) -> list[int]:
    """按概率降序返回号码（1-based），概率相同则号码小者在前。"""
    return sorted(range(1, len(probs) + 1), key=lambda n: (-probs[n - 1], n))