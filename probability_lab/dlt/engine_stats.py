"""大乐透 Service 统计类方法：遗漏、总览、走势、规则。"""
from __future__ import annotations

import json
import math
import statistics
from collections import Counter
from typing import Any

from . import db, game
from .engine_common import RULES_PATH

# 走势窗口
WINDOWS = (30, 50, 100, 300, 500)
# 后区均值与理论值
BACK_SUM_MEAN = 2 * (12 + 1) / 2 / 2 * 2  # 13.0（2 个后区球和值均值 = 2 * 6.5）
SUM_BINS_START = 45
SUM_BINS_STEP = 15
SUM_BINS_END = 150
ZONE_BOUNDS = ((1, 12), (13, 24), (25, 35))


def _sum_bin_labels() -> list[str]:
    labels = [f"{SUM_BINS_START}以下"]
    lo = SUM_BINS_START
    while lo < SUM_BINS_END:
        labels.append(f"{lo}-{lo + SUM_BINS_STEP - 1}")
        lo += SUM_BINS_STEP
    labels.append(f"{SUM_BINS_END}以上")
    return labels


def _sum_bin(s: int) -> str:
    if s < SUM_BINS_START:
        return f"{SUM_BINS_START}以下"
    if s >= SUM_BINS_END:
        return f"{SUM_BINS_END}以上"
    lo = SUM_BINS_START + ((s - SUM_BINS_START) // SUM_BINS_STEP) * SUM_BINS_STEP
    return f"{lo}-{lo + SUM_BINS_STEP - 1}"


class StatsMixin:
    # ------------------------------------------------------------------ 遗漏扫描
    @staticmethod
    def _omission_front(draws: list[dict[str, Any]]) -> list[int]:
        om = [0] * game.FRONT_N
        for i in range(game.FRONT_N):
            cnt = 0
            for d in reversed(draws):
                if (i + 1) in d["fronts"]:
                    break
                cnt += 1
            om[i] = cnt
        return om

    @staticmethod
    def _omission_back(draws: list[dict[str, Any]]) -> list[int]:
        om = [0] * game.BACK_N
        for i in range(game.BACK_N):
            cnt = 0
            for d in reversed(draws):
                if (i + 1) in d["backs"]:
                    break
                cnt += 1
            om[i] = cnt
        return om

    # ------------------------------------------------------------------ 总览
    def overview(self) -> dict[str, Any]:
        latest = self.latest
        n = len(self.draws)
        front_all = [0] * game.FRONT_N
        back_all = [0] * game.BACK_N
        year_counts: Counter = Counter()
        era_counts: Counter = Counter()
        era_codes: dict[str, list[str]] = {}
        era_dates: dict[str, list[str]] = {}
        sums = []
        back_sums = []
        for d in self.draws:
            for r in d["fronts"]:
                front_all[r - 1] += 1
            for b in d["backs"]:
                back_all[b - 1] += 1
            year_counts[d["issue_year"]] += 1
            era = d.get("rules_era") or game.ERA_C
            era_counts[era] += 1
            era_codes.setdefault(era, []).append(d["code"])
            era_dates.setdefault(era, []).append(d["date"])
            sums.append(sum(d["fronts"]))
            back_sums.append(sum(d["backs"]))
        last100 = self.draws[-100:]
        front_100 = [0] * game.FRONT_N
        back_100 = [0] * game.BACK_N
        for d in last100:
            for r in d["fronts"]:
                front_100[r - 1] += 1
            for b in d["backs"]:
                back_100[b - 1] += 1
        om_f = self._omission_front(self.draws)
        om_b = self._omission_back(self.draws)
        overdue_front = sorted(
            [{"n": i + 1, "omission": om_f[i], "ratio": om_f[i] / (game.FRONT_N / game.PICK_FRONT)} for i in range(game.FRONT_N)],
            key=lambda x: (-x["omission"], x["n"]),
        )[:6]
        overdue_back = sorted(
            [{"n": i + 1, "omission": om_b[i], "ratio": om_b[i] / (game.BACK_N / game.PICK_BACK)} for i in range(game.BACK_N)],
            key=lambda x: (-x["omission"], x["n"]),
        )[:4]

        # 最新一期官方奖级明细（保持官网顺序）
        latest_prizes = []
        for t, p in sorted(self.prizes_map.get(latest["code"], {}).items()):
            if p.get("num") is not None or p.get("money") is not None or p.get("money_raw"):
                latest_prizes.append({
                    "tier": t,
                    "label": p.get("label") or game.tier_name(t),
                    "num": p.get("num"),
                    "money": p.get("money"),
                    "money_raw": p.get("money_raw"),
                })
        recent = []
        for d in self.draws[-7:][::-1]:
            recent.append({
                "code": d["code"],
                "date": d["date"],
                "week": d["week"],
                "fronts": d["fronts"],
                "backs": d["backs"],
                "sum": sum(d["fronts"]),
                "back_sum": sum(d["backs"]),
                "poolmoney": d["poolmoney"],
                "sales": d["sales"],
                "rules_era": d.get("rules_era"),
            })

        tl = game.TIER_WAYS_C
        ev_std = game.ev_per_ticket(self.avg_first, self.avg_second, self.fixed_map, append=False)
        ev_append = game.ev_per_ticket(self.avg_first, self.avg_second, self.fixed_map, append=True)
        mgr = getattr(self, "refresh_manager", None)
        era_order = [e for e in (game.ERA_A, game.ERA_B, game.ERA_C) if era_counts.get(e)]
        return {
            "game": "dlt",
            "storage": db.describe(self.conn),
            "refresh": mgr.status(meta=db.get_all_meta(self.conn)) if mgr is not None else None,
            "stats": {
                "draws_count": n,
                "first_code": self.draws[0]["code"],
                "last_code": latest["code"],
                "first_date": self.draws[0]["date"],
                "last_date": latest["date"],
                "year_counts": [{"year": y, "count": c} for y, c in sorted(year_counts.items())],
                "avg_sum": round(statistics.fmean(sums), 2),
                "avg_back_sum": round(statistics.fmean(back_sums), 2),
                "years": len(year_counts),
            },
            "latest": {
                "code": latest["code"],
                "date": latest["date"],
                "week": latest["week"],
                "fronts": latest["fronts"],
                "backs": latest["backs"],
                "sum": sum(latest["fronts"]),
                "back_sum": sum(latest["backs"]),
                "sales": latest["sales"],
                "poolmoney": latest["poolmoney"],
                "rules_era": latest.get("rules_era") or game.ERA_C,
                "pool_high": bool((latest.get("poolmoney") or 0) >= game.POOL_HIGH_THRESHOLD),
                "prizes": latest_prizes,
            },
            "next_draw": self.next_draw,
            "recent": recent,
            "rules_era_latest": latest.get("rules_era") or game.ERA_C,
            "era_counts": [
                {
                    "era": e,
                    "label": {"A": "6 奖级（2007–2019）", "B": "9 奖级（2019–2026）", "C": "7 奖级（现行）"}[e],
                    "count": era_counts[e],
                    "first_code": era_codes[e][0],
                    "last_code": era_codes[e][-1],
                    "first_date": era_dates[e][0],
                    "last_date": era_dates[e][-1],
                }
                for e in era_order
            ],
            "avg_first": self.avg_first,
            "avg_second": self.avg_second,
            "fixed_map": {str(k): v for k, v in self.fixed_map.items()},
            "pool_high": self.pool_high,
            "pool_high_threshold": game.POOL_HIGH_THRESHOLD,
            "ev": {
                "ticket_price": game.TICKET_PRICE,
                "append_price": game.APPEND_PRICE,
                "append_rate": game.APPEND_RATE,
                "per_ticket_std": ev_std,
                "return_rate_std": ev_std / game.TICKET_PRICE,
                "per_ticket_append": ev_append,
                "return_rate_append": ev_append / game.APPEND_PRICE,
                "theoretical_return_rate": 0.51,
            },
            "probability": {
                "total_combos": game.TOTAL_COMBOS,
                "any": game.WINNING_WAYS_C / game.TOTAL_COMBOS,
                "first": tl[1] / game.TOTAL_COMBOS,
                "second": tl[2] / game.TOTAL_COMBOS,
                "third": tl[3] / game.TOTAL_COMBOS,
                "fourth": tl[4] / game.TOTAL_COMBOS,
                "fifth": tl[5] / game.TOTAL_COMBOS,
                "sixth": tl[6] / game.TOTAL_COMBOS,
                "seventh": tl[7] / game.TOTAL_COMBOS,
                "back_pair": 1 / 66,
                "back_pair_tickets": 66,
                "guarantee_budget_std": 132,
                "guarantee_budget_append": 198,
            },
            "tier_tables": {
                "A": game.tier_table(game.ERA_A),
                "B": game.tier_table(game.ERA_B),
                "C_low": game.tier_table(game.ERA_C, None),
                "C_high": game.tier_table(game.ERA_C, game.POOL_HIGH_THRESHOLD),
            },
            "numbers": {
                "front_freq_all": front_all,
                "back_freq_all": back_all,
                "front_freq_100": front_100,
                "back_freq_100": back_100,
                "expected_front_all": n * game.PICK_FRONT / game.FRONT_N,
                "expected_back_all": n * game.PICK_BACK / game.BACK_N,
                "expected_front_100": 100 * game.PICK_FRONT / game.FRONT_N,
                "expected_back_100": 100 * game.PICK_BACK / game.BACK_N,
                "overdue_front": overdue_front,
                "overdue_back": overdue_back,
                "omission_front": om_f,
                "omission_back": om_b,
            },
        }

    # ------------------------------------------------------------------ 走势
    def trends(self, window: Any = 100) -> dict[str, Any]:
        if window == "all" or window is None:
            wkey: Any = "all"
            slice_draws = self.draws
        else:
            try:
                w = int(window)
            except (TypeError, ValueError):
                w = 100
            if w not in WINDOWS:
                w = 100
            wkey = w
            slice_draws = self.draws[-w:]
        if wkey in self._trend_cache:
            return self._trend_cache[wkey]
        n = len(slice_draws)
        front_counts = [0] * game.FRONT_N
        back_counts = [0] * game.BACK_N
        max_om_f = [0] * game.FRONT_N
        max_om_b = [0] * game.BACK_N
        cur_om_f = [0] * game.FRONT_N
        cur_om_b = [0] * game.BACK_N
        sum_bins: Counter = Counter()
        odd_even = [0] * (game.PICK_FRONT + 1)
        big_small = [0] * (game.PICK_FRONT + 1)
        zones_counter: Counter = Counter()
        sum_series = []
        consec_draws = 0
        spans, acs, s_vals = [], [], []
        for d in slice_draws:
            fronts = d["fronts"]
            fset = set(fronts)
            bset = set(d["backs"])
            for r in fronts:
                front_counts[r - 1] += 1
            for b in d["backs"]:
                back_counts[b - 1] += 1
            for i in range(game.FRONT_N):
                if (i + 1) in fset:
                    cur_om_f[i] = 0
                else:
                    cur_om_f[i] += 1
                    if cur_om_f[i] > max_om_f[i]:
                        max_om_f[i] = cur_om_f[i]
            for i in range(game.BACK_N):
                if (i + 1) in bset:
                    cur_om_b[i] = 0
                else:
                    cur_om_b[i] += 1
                    if cur_om_b[i] > max_om_b[i]:
                        max_om_b[i] = cur_om_b[i]
            s = sum(fronts)
            odd = sum(1 for r in fronts if r % 2 == 1)
            big = sum(1 for r in fronts if r >= 18)
            span = max(fronts) - min(fronts)
            z1 = sum(1 for r in fronts if ZONE_BOUNDS[0][0] <= r <= ZONE_BOUNDS[0][1])
            z2 = sum(1 for r in fronts if ZONE_BOUNDS[1][0] <= r <= ZONE_BOUNDS[1][1])
            z3 = sum(1 for r in fronts if ZONE_BOUNDS[2][0] <= r <= ZONE_BOUNDS[2][1])
            consec = sum(1 for a, b in zip(fronts, fronts[1:]) if b - a == 1)
            diffs = set()
            for a in range(game.PICK_FRONT):
                for b in range(a + 1, game.PICK_FRONT):
                    diffs.add(fronts[b] - fronts[a])
            ac = len(diffs) - (game.PICK_FRONT - 1)
            s_vals.append(s)
            spans.append(span)
            acs.append(ac)
            odd_even[odd] += 1
            big_small[big] += 1
            zones_counter[f"{z1}:{z2}:{z3}"] += 1
            if consec:
                consec_draws += 1
            sum_bins[_sum_bin(s)] += 1
            sum_series.append({
                "code": d["code"],
                "date": d["date"],
                "sum": s,
                "back_sum": sum(d["backs"]),
                "odd": odd,
                "big": big,
                "span": span,
                "consec": consec,
                "zones": f"{z1}:{z2}:{z3}",
                "ac": ac,
            })
        sum_order = _sum_bin_labels()
        # 理论参考值（均匀随机）
        ff_theory = game.PICK_FRONT * 18 / 35
        consec_theory = 1 - math.comb(game.FRONT_N - game.PICK_FRONT + 1, game.PICK_FRONT) / math.comb(game.FRONT_N, game.PICK_FRONT)
        result = {
            "game": "dlt",
            "window": wkey,
            "window_size": n,
            "from_code": slice_draws[0]["code"],
            "to_code": slice_draws[-1]["code"],
            "front_freq": front_counts,
            "back_freq": back_counts,
            "expected_front": n * game.PICK_FRONT / game.FRONT_N,
            "expected_back": n * game.PICK_BACK / game.BACK_N,
            "omission_front": [
                {"n": i + 1, "om": cur_om_f[i], "max_om": max_om_f[i], "expect_gap": game.FRONT_N / game.PICK_FRONT} for i in range(game.FRONT_N)
            ],
            "omission_back": [
                {"n": i + 1, "om": cur_om_b[i], "max_om": max_om_b[i], "expect_gap": game.BACK_N / game.PICK_BACK} for i in range(game.BACK_N)
            ],
            "sum_trend": sum_series[-100:],
            "sum_hist": [{"label": lb, "count": sum_bins.get(lb, 0)} for lb in sum_order],
            "odd_even": [{"k": k, "count": odd_even[k]} for k in range(game.PICK_FRONT + 1)],
            "big_small": [{"k": k, "count": big_small[k]} for k in range(game.PICK_FRONT + 1)],
            "zones_top": [{"pattern": p, "count": c} for p, c in zones_counter.most_common(8)],
            "summary": {
                "avg_sum": round(statistics.fmean(s_vals), 2) if s_vals else 0,
                "avg_span": round(statistics.fmean(spans), 2) if spans else 0,
                "avg_ac": round(statistics.fmean(acs), 2) if acs else 0,
                "consec_rate": consec_draws / n if n else 0,
                "odd_mean": round(sum((i * odd_even[i]) for i in range(game.PICK_FRONT + 1)) / n, 3) if n else 0,
                "big_mean": round(sum((i * big_small[i]) for i in range(game.PICK_FRONT + 1)) / n, 3) if n else 0,
            },
            "theory": {
                "sum_mean": 90.0,
                "back_sum_mean": 13.0,
                "span_mean": 24.0,
                "odd_mean": round(ff_theory, 3),
                "big_mean": round(ff_theory, 3),
                "consec_rate": round(consec_theory, 4),
            },
        }
        self._trend_cache[wkey] = result
        return result

    # ------------------------------------------------------------------ 规则
    def rules(self) -> dict[str, Any]:
        cached: dict[str, Any] = {}
        if RULES_PATH.exists():
            try:
                cached = json.loads(RULES_PATH.read_text(encoding="utf-8"))
            except Exception:
                cached = {}
        data: dict[str, Any] = {
            "game": "dlt",
            "title": "中国体育彩票超级大乐透游戏规则（要点）",
            "source_url": "https://www.lottery.gov.cn/dlt/index.html",
            "history_url": "https://www.lottery.gov.cn/kj/kjlb.html?dlt",
            "updated": "2026-02（现行 7 奖级规则）",
            "intro": [
                "超级大乐透由国家体育总局体育彩票管理中心发行，采用“前区 + 后区”双区选号：前区从 01–35 中选 5 个号码，后区从 01–12 中选 2 个号码，组成一注单式投注。",
                "每注基本投注 2 元；可在基本投注基础上进行追加投注，每注多付 1 元（合计 3 元），追加投注仅参与一、二等奖的追加奖金分配（追加奖金 = 基本奖金 × 80%）。",
                "开奖日为每周一、周三、周六，摇奖过程公证监督；开奖结果与奖池、销量数据来源于中国体彩网（www.lottery.gov.cn）。",
                "单注中奖条件：前区命中数 + 后区命中数达到奖级表对应条件即中奖；同一注同时满足多个条件时按最高奖级计奖，不兼得。",
            ],
            "sections": [
                {
                    "heading": "投注方式",
                    "items": [
                        "单式投注：前区 5 个不重复号码 + 后区 2 个不重复号码，1 注 2 元。",
                        "复式投注：前区选 5–18 个号码、后区选 2–12 个号码，按组合数折算注数（注数 = C(前区个数,5) × C(后区个数,2)）。",
                        "胆拖投注：前区选定 1–4 个胆码与若干拖码（前区总号码数不少于 6 个）；后区可选定 0–1 个胆码与若干拖码（后区总号码数不少于 3 个）。",
                        "追加投注：每注加付 1 元，仅对一、二等奖增加 80% 的追加奖金；固定奖级（三~七等奖）不因追加而变化。",
                        "多倍投注：同一组号码可购买 1–99 倍，单张彩票金额不超过 20,000 元。",
                    ],
                },
                {
                    "heading": "现行奖级设置（2026-02 起，共 7 个奖级）",
                    "items": [
                        "一、二等奖为浮动奖，按当期销量、奖池与中奖注数均分（追加投注另得 80% 追加奖金）。",
                        "三~七等奖为固定奖，固定奖金按开奖当期奖池是否达到 8 亿元分两档：奖池 < 8 亿元时三 5,000 / 四 300 / 五 150 / 六 15 / 七 5 元；奖池 ≥ 8 亿元时三 6,666 / 四 380 / 五 200 / 六 18 / 七 7 元。",
                        "后区 2 码全中即至少中七等奖；12 选 2 共 66 个后区对子，买满 66 注（132 元，追加 198 元）可覆盖全部对子，保底中 5 注七等奖。",
                    ],
                },
                {
                    "heading": "奖级沿革（本项目历史数据按此三代规则结算）",
                    "items": [
                        "A 时代（6 个奖级）：2007-05-30（07001 期）至 2019-02-18（19018 期），奖级为一~六等奖；当时固定奖与现行不同，追加投注比例也经历调整。",
                        "B 时代（9 个奖级）：2019-02-20（19019 期）至 2026-01-31（26013 期），奖级为一~九等奖：一 5+2、二 5+1、三 5+0 10,000 元、四 4+2 3,000 元、五 4+1 300 元、六 3+2 200 元、七 4+0 100 元、八 3+1/2+2 15 元、九 3+0/2+1/1+2/0+2 5 元。",
                        "C 时代（现行 7 个奖级）：2026-02-02（26014 期）起，奖级为一~七等奖，固定奖按奖池 8 亿元分档。",
                        "回测时每期按当期所属规则时代的奖级映射与当期实际奖金结算；统计展示统一折算为现行 7 奖级；预测留档仅面向规则 C 时代（2026-02 之后）的未来开奖。",
                    ],
                },
                {
                    "heading": "中奖概率与期望（单注 2 元）",
                    "items": [
                        f"总组合数：C(35,5) × C(12,2) = 324,632 × 66 = {game.TOTAL_COMBOS:,} 种。",
                        f"任意奖级中奖概率：{game.WINNING_WAYS_C:,} / {game.TOTAL_COMBOS:,} = {game.WINNING_WAYS_C / game.TOTAL_COMBOS:.2%}（约 1/{game.TOTAL_COMBOS / game.WINNING_WAYS_C:.2f}）。",
                        "一等奖 1/21,425,712；二等奖 20/21,425,712 ≈ 1/1,071,286；七等奖（含 0+2）概率最高，单注约 6.006%。",
                        "本项目期望返还按近 300 期一、二等奖实际单注均值与当前固定奖表估算；理论返奖率约 51%（含奖池滚存部分），长期购彩期望为负，请理性购彩。",
                    ],
                },
            ],
            "disclaimer": "本页面用于概率教学与数据分析演示，不构成任何投注建议；彩票为随机游戏，量力而行，未满 18 周岁禁止购彩。",
        }
        data.update(cached)
        data["tier_table_current"] = game.tier_table(game.ERA_C, None)
        data["tier_table_high_pool"] = game.tier_table(game.ERA_C, game.POOL_HIGH_THRESHOLD)
        data["tier_table_b"] = game.tier_table(game.ERA_B)
        data["tier_table_a"] = game.tier_table(game.ERA_A)
        data["calculator_rules"] = {
            "front_min": 5, "front_max": 18, "back_min": 2, "back_max": 12,
            "ticket_price": game.TICKET_PRICE, "append_price": game.APPEND_PRICE,
            "dantuo_front_dan": [1, 4], "dantuo_back_dan": [0, 1],
        }
        return data