"""双色球多模型选号：每个模型对 33 个红球、16 个蓝球输出下一期出现的概率估计。

全部模型均为因果（walk-forward）实现：
`probs()` 只使用当前已观察到的历史，`update(reds, blue)` 在本期开奖揭示后更新状态。
"""
from __future__ import annotations

import math
from collections import deque
from typing import Any

RED_N, BLUE_N = 33, 16
PRIOR_R = 6 / 33
PRIOR_B = 1 / 16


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
        "logic": "红球每个号码概率 6/33，蓝球 1/16；组合内红球无重复。",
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
        "logic": "红球平均间隔 5.5 期、蓝球 16 期；权重 = exp(β·(当前遗漏 − 平均间隔)/间隔)，再归一化。",
        "source": "遗漏值均值回归（民间常用思路）",
    },
    "markov": {
        "key": "markov",
        "name": "马尔可夫转移",
        "short": "马尔可夫",
        "family": "状态转移",
        "color": "#7c5cd6",
        "desc": "按“上期是否出现”把每个号码分成两种状态，统计状态间的转移概率。",
        "logic": "对每个号码估计 P(下期出现 | 上期出现/未出现)，用拉普拉斯平滑并归一化。",
        "source": "一阶马尔可夫链",
    },
    "bayes": {
        "key": "bayes",
        "name": "贝叶斯收缩",
        "short": "贝叶斯",
        "family": "贝叶斯统计",
        "color": "#2f7de1",
        "desc": "用全历史频率作先验，用最近 100 期频率作似然，做经验贝叶斯收缩。",
        "logic": "p = (近 100 期次数 + κ·全史频率) / (期数 + κ)，红球 κ=40、蓝球 κ=40。",
        "source": "Beta-Binomial 经验贝叶斯",
    },
    "rhythm": {
        "key": "rhythm",
        "name": "周期节奏 KDE",
        "short": "周期节奏",
        "family": "间隔分布",
        "color": "#12a594",
        "desc": "统计每个号码历史“回归间隔”的分布，当前间隔越落在其常见间隔附近，得分越高。",
        "logic": "对每个号码的间隔直方图做高斯核密度估计（红球带宽 2.5 期、蓝球 5 期），在“当前遗漏+1”处取值。",
        "source": "核密度估计（KDE）",
    },
    "positional": {
        "key": "positional",
        "name": "定位分布",
        "short": "定位分布",
        "family": "位置结构",
        "color": "#b25cc4",
        "desc": "红球从小到大排序后，第 1~6 位各有不同的号码分布（如第 1 位偏小号），分别建模再汇总。",
        "logic": "6 个位置各自维护 EWMA 分布（半衰期 45 期），号码出现概率 = 它在 6 个位置上的概率之和；蓝球用半衰期 28 期的 EWMA。",
        "source": "定位走势 / 位置概率模型",
    },
    "logistic": {
        "key": "logistic",
        "name": "在线逻辑回归",
        "short": "逻辑回归",
        "family": "机器学习",
        "color": "#3d4f9f",
        "desc": "把每个号码是否出现当作二分类问题，在线学习频率、遗漏、上期状态、邻号等特征的权重。",
        "logic": "10 维特征（偏差、近 10/30/100 期频率、EWMA、全史频率、遗漏、上期/前两期是否出现、邻号热度），SGD 逐期更新权重，逻辑函数输出概率。",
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
        return [PRIOR_R] * RED_N, [PRIOR_B] * BLUE_N

    def update(self, reds, blue):
        return None


# ---------------------------------------------------------------------------
# 1. 近势热号 EWMA
# ---------------------------------------------------------------------------
class HotEWMA:
    def __init__(self, halflife_r: float = 15.0, halflife_b: float = 15.0, prior_weight: float = 24.0):
        self.dr = 0.5 ** (1.0 / halflife_r)
        self.db = 0.5 ** (1.0 / halflife_b)
        self.rc = [0.0] * RED_N
        self.rt = 0.0
        self.bc = [0.0] * BLUE_N
        self.bt = 0.0
        self.prior = prior_weight

    def probs(self):
        pr = [(self.rc[i] + self.prior * PRIOR_R) / (self.rt + self.prior) for i in range(RED_N)]
        pb = [(self.bc[i] + self.prior * PRIOR_B) / (self.bt + self.prior) for i in range(BLUE_N)]
        return _norm(pr, 6), _norm(pb, 1)

    def update(self, reds, blue):
        d = self.dr
        self.rc = [x * d for x in self.rc]
        self.rt = self.rt * d + 6
        for r in reds:
            self.rc[r - 1] += 1.0
        d = self.db
        self.bc = [x * d for x in self.bc]
        self.bt = self.bt * d + 1
        self.bc[blue - 1] += 1.0


# ---------------------------------------------------------------------------
# 2. 遗漏回补
# ---------------------------------------------------------------------------
class OmissionModel:
    def __init__(self, beta_r: float = 0.55, beta_b: float = 0.5):
        self.om_r = [0] * RED_N
        self.om_b = [0] * BLUE_N
        self.beta_r = beta_r
        self.beta_b = beta_b

    def probs(self):
        lr = [self.beta_r * (self.om_r[i] - 4.5) / 5.5 for i in range(RED_N)]
        lb = [self.beta_b * (self.om_b[i] - 15.0) / 16.0 for i in range(BLUE_N)]
        return _normalize_log_weights(lr, 6), _normalize_log_weights(lb, 1)

    def update(self, reds, blue):
        rset = set(reds)
        for i in range(RED_N):
            self.om_r[i] = 0 if (i + 1) in rset else self.om_r[i] + 1
        for i in range(BLUE_N):
            self.om_b[i] = 0 if (i + 1) == blue else self.om_b[i] + 1


# ---------------------------------------------------------------------------
# 3. 马尔可夫转移
# ---------------------------------------------------------------------------
class MarkovModel:
    def __init__(self, alpha_r: float = 14.0, alpha_b: float = 24.0):
        # counts[i][prev_state][next_state]
        self.rc = [[[0, 0], [0, 0]] for _ in range(RED_N)]
        self.bc = [[[0, 0], [0, 0]] for _ in range(BLUE_N)]
        self.prev_r = [0] * RED_N
        self.last_blue = 0
        self.alpha_r = alpha_r
        self.alpha_b = alpha_b

    def probs(self):
        pr = []
        for i in range(RED_N):
            s = self.prev_r[i]
            c = self.rc[i][s]
            pr.append((c[1] + self.alpha_r * PRIOR_R) / (c[0] + c[1] + self.alpha_r))
        pb = []
        for i in range(BLUE_N):
            s = 1 if (i + 1) == self.last_blue else 0
            c = self.bc[i][s]
            pb.append((c[1] + self.alpha_b * PRIOR_B) / (c[0] + c[1] + self.alpha_b))
        return _norm(pr, 6), _norm(pb, 1)

    def update(self, reds, blue):
        rset = set(reds)
        for i in range(RED_N):
            y = 1 if (i + 1) in rset else 0
            self.rc[i][self.prev_r[i]][y] += 1
            self.prev_r[i] = y
        for i in range(BLUE_N):
            s = 1 if (i + 1) == self.last_blue else 0
            y = 1 if (i + 1) == blue else 0
            self.bc[i][s][y] += 1
        self.last_blue = blue


# ---------------------------------------------------------------------------
# 4. 贝叶斯收缩
# ---------------------------------------------------------------------------
class BayesModel:
    def __init__(self, window: int = 100, kappa: float = 40.0, prior_strength: float = 12.0):
        self.window = window
        self.kappa = kappa
        self.prior_strength = prior_strength
        self.gc_r = [0] * RED_N
        self.gc_b = [0] * BLUE_N
        self.gn = 0
        self.wc_r = [0] * RED_N
        self.wc_b = [0] * BLUE_N
        self.queue: deque = deque()

    def probs(self):
        n = len(self.queue)
        k = self.kappa
        gn = self.gn
        pr = []
        pb = []
        for i in range(RED_N):
            g = (self.gc_r[i] + self.prior_strength * PRIOR_R) / (gn + self.prior_strength)
            pr.append((self.wc_r[i] + k * g) / (n + k))
        for i in range(BLUE_N):
            g = (self.gc_b[i] + self.prior_strength * PRIOR_B) / (gn + self.prior_strength)
            pb.append((self.wc_b[i] + k * g) / (n + k))
        return _norm(pr, 6), _norm(pb, 1)

    def update(self, reds, blue):
        rtuple = tuple(reds)
        if len(self.queue) >= self.window:
            old_r, old_b = self.queue.popleft()
            for r in old_r:
                self.wc_r[r - 1] -= 1
            self.wc_b[old_b - 1] -= 1
        self.queue.append((rtuple, blue))
        for r in reds:
            self.wc_r[r - 1] += 1
            self.gc_r[r - 1] += 1
        self.wc_b[blue - 1] += 1
        self.gc_b[blue - 1] += 1
        self.gn += 1


# ---------------------------------------------------------------------------
# 5. 周期节奏 KDE
