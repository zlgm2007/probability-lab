"""大乐透业务服务层：模型状态管理，方案/统计/留档能力由三个 mixin 提供。"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from . import db, game
from .backtest import historical_avg_prizes, latest_fixed_map
from .engine_common import (  # noqa: F401  重导出常量与异常，保持对外接口
    CURVE_BUDGETS_APPEND,
    CURVE_BUDGETS_STD,
    DEFAULT_SEED,
    MAX_BUDGET,
    ROOT,
    RULES_PATH,
    ServiceError,
)
from .engine_plan import PlanMixin
from .engine_record import RecordMixin
from .engine_stats import StatsMixin
from .models import (
    ALL_KEYS,
    BASE_KEYS,  # noqa: F401
    ENSEMBLE_KEY,
    MODEL_META,
    build_base_models,
    build_ensemble,
    rank_numbers,
)
from .portfolio import BACK_PAIRS_TOTAL, generate_portfolio, generate_quick_portfolio  # noqa: F401


class Service(StatsMixin, PlanMixin, RecordMixin):
    def __init__(self, db_path: Path | str | None = None):
        self.conn = db.connect(db_path)
        db.init_db(self.conn)
        self._curve_cache: dict[tuple[str, bool], dict[str, Any]] = {}
        self._trend_cache: dict[Any, dict[str, Any]] = {}
        self._backtest: dict[str, Any] | None = None
        self._portfolio_backtests: dict[int, dict[str, Any]] = {}
        self.refresh_manager: Any = None  # 由 server.py 注入，用于总览展示自动更新状态
        self.reload()

    # ------------------------------------------------------------------ 数据与模型状态
    def reload(self) -> None:
        self.draws = db.get_draws(self.conn)
        if not self.draws:
            raise RuntimeError("大乐透数据库为空，请先运行 scripts/fetch_dlt.py")
        self.draw_by_code = {d["code"]: d for d in self.draws}
        self.prizes_map = db.get_prizes_map(self.conn)
        self.avg_first, self.avg_second = historical_avg_prizes(self.prizes_map)
        self.fixed_map = latest_fixed_map(self.draws, self.prizes_map)
        latest = self.draws[-1]
        self.latest = latest
        self.pool_high = (latest.get("poolmoney") or 0) >= game.POOL_HIGH_THRESHOLD
        self.next_draw = game.next_draw_info(latest["code"], latest["date"])
        self._fit_models()
        # 开奖入库后自动结算到期的手动留档（待开奖记录保持不变）
        self._evaluate_saved()
        self._curve_cache.clear()
        self._trend_cache.clear()
        self._backtest = None
        if hasattr(self, "_portfolio_backtests"):
            self._portfolio_backtests.clear()

    def _fit_models(self) -> None:
        self.base_models = build_base_models()
        self.ensemble = build_ensemble()
        for d in self.draws:
            for m in self.base_models.values():
                m.update(d["fronts"], d["backs"])
            self.ensemble.update(d["fronts"], d["backs"])

    def get_probs(self, model_key: str) -> tuple[list[float], list[float]]:
        if model_key == ENSEMBLE_KEY:
            return self.ensemble.probs()
        if model_key not in self.base_models:
            raise ServiceError(f"未知模型: {model_key}")
        return self.base_models[model_key].probs()

    def model_payload(self, model_key: str) -> dict[str, Any]:
        if model_key not in ALL_KEYS:
            raise ServiceError(f"未知模型: {model_key}")
        pf, pb = self.get_probs(model_key)
        rf = rank_numbers(pf)
        rb = rank_numbers(pb)
        d = dict(MODEL_META[model_key])
        d["top_fronts"] = rf[:10]
        d["top_backs"] = rb[:6]
        d["pick"] = {"fronts": sorted(rf[: game.PICK_FRONT]), "backs": sorted(rb[: game.PICK_BACK])}
        d["front_probs"] = [round(x, 6) for x in pf]
        d["back_probs"] = [round(x, 6) for x in pb]
        d["front_rank"] = rf
        d["back_rank"] = rb
        if model_key == ENSEMBLE_KEY:
            d["weights"] = {k: round(v, 5) for k, v in self.ensemble.weights.items()}
        return d

    def models_payload(self) -> list[dict[str, Any]]:
        out = []
        for k in ALL_KEYS:
            meta = dict(MODEL_META[k])
            if k == ENSEMBLE_KEY:
                meta["weights"] = {kk: round(v, 5) for kk, v in self.ensemble.weights.items()}
            out.append(meta)
        return out