"""Service 统计类方法：遗漏、总览、走势、规则文本。"""
from __future__ import annotations

import json
import statistics
from collections import Counter
from typing import Any

from . import db, game
from .engine_common import RULES_PATH


class StatsMixin:
    # ------------------------------------------------------------------ 总览 / 走势 / 规则
    def _omission_scan(self, draws: list[dict[str, Any]]) -> list[int]:
        """当前遗漏：某号码距离最近一次出现的期数（按开奖期数计，未出现为 0）。"""
        om = [0] * 33
        for i in range(33):
            cnt = 0
            for d in reversed(draws):
                if (i + 1) in d["reds"]:
                    break
                cnt += 1
            om[i] = cnt
        return om

    def _omission_scan_blue(self, draws: list[dict[str, Any]]) -> list[int]:
        om = [0] * 16
        for i in range(16):
            cnt = 0
            for d in reversed(draws):
                if d["blue"] == i + 1:
                    break
                cnt += 1
            om[i] = cnt
        return om

    def overview(self) -> dict[str, Any]:
        latest = self.latest
        n = len(self.draws)
        red_all = [0] * 33
        blue_all = [0] * 16
        year_counts: Counter = Counter()
        sums = []
        for d in self.draws:
            for r in d["reds"]:
                red_all[r - 1] += 1
            blue_all[d["blue"] - 1] += 1
            year_counts[d["issue_year"]] += 1
            sums.append(sum(d["reds"]))
        last100 = self.draws[-100:]
        red_100 = [0] * 33
        blue_100 = [0] * 16
        for d in last100:
            for r in d["reds"]:
                red_100[r - 1] += 1
            blue_100[d["blue"] - 1] += 1
        om_r = self._omission_scan(self.draws)
        om_b = self._omission_scan_blue(self.draws)
        overdue_red = sorted(
            [{"n": i + 1, "omission": om_r[i], "ratio": om_r[i] / (33 / 6)} for i in range(33)],
            key=lambda x: (-x["omission"], x["n"]),
        )[:6]
        overdue_blue = sorted(
            [{"n": i + 1, "omission": om_b[i], "ratio": om_b[i] / 16.0} for i in range(16)],
            key=lambda x: (-x["omission"], x["n"]),
        )[:4]

        latest_prizes = []
        for t in range(1, 8):
            p = self.prizes_map.get(latest["code"], {}).get(t)
            if p and (p.get("num") is not None or p.get("money") is not None):
                latest_prizes.append(
                    {
                        "tier": t,
                        "name": game.TIER_NAMES[t],
                        "num": p["num"],
                        "money": p["money"],
                        "money_raw": p["money_raw"],
                    }
                )
        recent = []
        for d in self.draws[-7:][::-1]:
            recent.append(
                {
                    "code": d["code"],
                    "date": d["date"],
                    "week": d["week"],
                    "reds": d["reds"],
                    "blue": d["blue"],
                    "sum": sum(d["reds"]),
                    "poolmoney": d["poolmoney"],
                    "sales": d["sales"],
                }
            )

        any_std = game.WINNING_WAYS_STD / game.TOTAL_COMBOS
        any_sp = game.WINNING_WAYS_SPECIAL / game.TOTAL_COMBOS
        ev_std = game.ev_per_ticket(self.avg_first, self.avg_second, False)
        ev_sp = game.ev_per_ticket(self.avg_first, self.avg_second, True)
        mgr = getattr(self, "refresh_manager", None)
        return {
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
                "years": len(year_counts),
            },
            "latest": {
                "code": latest["code"],
                "date": latest["date"],
                "week": latest["week"],
                "reds": latest["reds"],
                "blue": latest["blue"],
                "sum": sum(latest["reds"]),
                "sales": latest["sales"],
                "poolmoney": latest["poolmoney"],
                "prizes": latest_prizes,
            },
            "next_draw": self.next_draw,
            "recent": recent,
            "special_active": self.special_active,
            "special_threshold": 1_500_000_000,
            "avg_first": self.avg_first,
            "avg_second": self.avg_second,
            "ev": {
                "per_ticket_std": ev_std,
                "return_rate_std": ev_std / 2,
                "per_ticket_special": ev_sp,
                "return_rate_special": ev_sp / 2,
                "theoretical_current_prize_rate": 0.49,
            },
            "probability": {
                "total_combos": game.TOTAL_COMBOS,
                "any_std": any_std,
                "any_special": any_sp,
                "first": 1 / game.TOTAL_COMBOS,
                "second": game.TIER_WAYS[2] / game.TOTAL_COMBOS,
                "third": game.TIER_WAYS[3] / game.TOTAL_COMBOS,
                "fourth": game.TIER_WAYS[4] / game.TOTAL_COMBOS,
                "fifth": game.TIER_WAYS[5] / game.TOTAL_COMBOS,
                "sixth": game.TIER_WAYS[6] / game.TOTAL_COMBOS,
                "fortune": game.TIER_WAYS[7] / game.TOTAL_COMBOS,
            },
            "tier_table_std": game.tier_table(False),
            "tier_table_special": game.tier_table(True),
            "numbers": {
                "red_freq_all": red_all,
                "blue_freq_all": blue_all,
                "red_freq_100": red_100,
                "blue_freq_100": blue_100,
                "expected_red_all": n * 6 / 33,
                "expected_blue_all": n / 16,
                "expected_red_100": 100 * 6 / 33,
                "expected_blue_100": 100 / 16,
                "overdue_red": overdue_red,
                "overdue_blue": overdue_blue,
                "omission_red": om_r,
                "omission_blue": om_b,
            },
        }

    def trends(self, window: Any = 100) -> dict[str, Any]:
        if window == "all" or window is None:
            wkey: Any = "all"
            slice_draws = self.draws
        else:
            try:
                w = int(window)
            except (TypeError, ValueError):
                w = 100
            if w not in (30, 50, 100, 300, 500):
                w = 100
            wkey = w
            slice_draws = self.draws[-w:]
        if wkey in self._trend_cache:
            return self._trend_cache[wkey]
        n = len(slice_draws)
        red_counts = [0] * 33
        blue_counts = [0] * 16
        max_om_r = [0] * 33
        max_om_b = [0] * 16
        cur_om_r = [0] * 33
        cur_om_b = [0] * 16
        sum_bins = Counter()
        odd_even = [0] * 7
        big_small = [0] * 7
        zones_counter: Counter = Counter()
        sum_series = []
        consec_draws = 0
        spans = []
        acs = []
        s_vals = []
        for d in slice_draws:
            reds = d["reds"]
            rset = set(reds)
            for r in reds:
                red_counts[r - 1] += 1
            blue_counts[d["blue"] - 1] += 1
            # 遗漏（窗口内）
            for i in range(33):
                if (i + 1) in rset:
                    cur_om_r[i] = 0
                else:
                    cur_om_r[i] += 1
                    if cur_om_r[i] > max_om_r[i]:
                        max_om_r[i] = cur_om_r[i]
            for i in range(16):
                if d["blue"] == i + 1:
                    cur_om_b[i] = 0
                else:
                    cur_om_b[i] += 1
                    if cur_om_b[i] > max_om_b[i]:
                        max_om_b[i] = cur_om_b[i]
            s = sum(reds)
            odd = sum(1 for r in reds if r % 2 == 1)
            big = sum(1 for r in reds if r >= 17)
            span = max(reds) - min(reds)
            z1 = sum(1 for r in reds if r <= 11)
            z2 = sum(1 for r in reds if 12 <= r <= 22)
            z3 = sum(1 for r in reds if r >= 23)
            consec = sum(1 for a, b in zip(reds, reds[1:]) if b - a == 1)
            diffs = set()
            for a in range(6):
                for b in range(a + 1, 6):
                    diffs.add(reds[b] - reds[a])
            ac = len(diffs) - 5
            s_vals.append(s)
            spans.append(span)
            acs.append(ac)
            odd_even[odd] += 1
            big_small[big] += 1
            zones_counter[f"{z1}:{z2}:{z3}"] += 1
            if consec:
                consec_draws += 1
            # 和值分箱（15 一档）
            if s < 30:
                label = "30以下"
            elif s >= 180:
                label = "180以上"
            else:
                lo = 30 + ((s - 30) // 15) * 15
                label = f"{lo}-{lo + 14}"
            sum_bins[label] += 1
            sum_series.append(
                {
                    "code": d["code"],
                    "date": d["date"],
                    "sum": s,
                    "odd": odd,
                    "big": big,
                    "span": span,
                    "consec": consec,
                    "zones": f"{z1}:{z2}:{z3}",
                    "ac": ac,
                }
            )
        sum_order = ["30以下"] + [f"{lo}-{lo + 14}" for lo in range(30, 180, 15)] + ["180以上"]
        result = {
            "window": wkey,
            "window_size": n,
            "from_code": slice_draws[0]["code"],
            "to_code": slice_draws[-1]["code"],
            "red_freq": red_counts,
            "blue_freq": blue_counts,
            "expected_red": n * 6 / 33,
            "expected_blue": n / 16,
            "omission_red": [
                {"n": i + 1, "om": cur_om_r[i], "max_om": max_om_r[i], "expect_gap": 5.5} for i in range(33)
            ],
            "omission_blue": [
                {"n": i + 1, "om": cur_om_b[i], "max_om": max_om_b[i], "expect_gap": 16.0} for i in range(16)
            ],
            "sum_trend": sum_series[-100:],
            "sum_hist": [{"label": lb, "count": sum_bins.get(lb, 0)} for lb in sum_order],
            "odd_even": [{"k": k, "count": odd_even[k]} for k in range(7)],
            "big_small": [{"k": k, "count": big_small[k]} for k in range(7)],
            "zones_top": [{"pattern": p, "count": c} for p, c in zones_counter.most_common(8)],
            "summary": {
                "avg_sum": round(statistics.fmean(s_vals), 2) if s_vals else 0,
                "avg_span": round(statistics.fmean(spans), 2) if spans else 0,
                "avg_ac": round(statistics.fmean(acs), 2) if acs else 0,
                "consec_rate": consec_draws / n if n else 0,
                "odd_mean": round(sum((i * odd_even[i]) for i in range(7)) / n, 3) if n else 0,
                "big_mean": round(sum((i * big_small[i]) for i in range(7)) / n, 3) if n else 0,
            },
        }
        self._trend_cache[wkey] = result
        return result

    def rules(self) -> dict[str, Any]:
        if RULES_PATH.exists():
            data = json.loads(RULES_PATH.read_text(encoding="utf-8"))
        else:
            data = {
                "title": "中国福利彩票双色球游戏规则",
                "paragraphs": [],
                "source_url": "https://www.cwl.gov.cn/c/2026/01/29/417937.shtml",
            }
        data["tier_table_std"] = game.tier_table(False)
        data["tier_table_special"] = game.tier_table(True)
        return data
