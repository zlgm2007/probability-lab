"""大乐透开奖数据自动刷新管理器：启动自检 + 定时检查 + 手动触发。

并发模型：
* 联网抓取（``crawler.fetch_updates``）在业务锁 ``service_lock`` **之外**执行，爬虫慢不会阻塞页面请求；
* 只有「写库 + 重算 9 个模型」（``crawler.apply_updates`` + ``Service.reload``）短暂持有业务锁；
* 同一时刻只允许一个检查任务（``_run_lock`` 非阻塞抢占），重复触发直接返回 ``skipped``。
"""
from __future__ import annotations

import threading
import time
import traceback
from datetime import datetime
from typing import Any

from . import crawler, db
from .db import now_iso


def _ts_to_iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, db.TZ).isoformat(timespec="seconds")


class RefreshManager:
    def __init__(
        self,
        service: Any,
        service_lock: threading.Lock,
        interval: float = 1800.0,
        enabled: bool = True,
        fetch_kwargs: dict[str, Any] | None = None,
    ):
        self.service = service
        self.lock = service_lock
        self.interval = max(0.0, float(interval))
        self.enabled = bool(enabled)
        self.fetch_kwargs = dict(fetch_kwargs or {"max_pages": 2})
        self._run_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._state: dict[str, Any] = {
            "enabled": self.enabled,
            "interval_seconds": self.interval,
            "running": False,
            "checks": 0,
            "updates_applied": 0,
            "last_check_at": None,
            "last_reason": None,
            "last_new_codes": [],
            "last_message": "",
            "last_error": None,
            "next_check_at": None,
        }

    # ------------------------------------------------------------------ 状态
    def _set(self, **kw: Any) -> None:
        with self._state_lock:
            self._state.update(kw)

    def status(self, meta: dict[str, str] | None = None) -> dict[str, Any]:
        """返回状态快照。``meta`` 由调用方在已持有业务锁时传入，避免重入死锁。"""
        with self._state_lock:
            out = dict(self._state)
            out["last_new_codes"] = list(out["last_new_codes"])
        if meta is None:
            try:
                with self.lock:
                    meta = db.get_all_meta(self.service.conn)
            except Exception:  # noqa: BLE001
                meta = {}
        out["meta"] = {
            "last_check_at": meta.get("last_check_at"),
            "last_check_result": meta.get("last_check_result"),
            "last_check_reason": meta.get("last_check_reason"),
            "last_update_fetch": meta.get("last_update_fetch"),
        }
        return out

    # ------------------------------------------------------------------ 检查
    def run_check(self, reason: str = "manual") -> dict[str, Any]:
        """执行一次「检查官网 → 写入新期 → 重算模型」。可被任意线程调用（同步返回）。"""
        if not self._run_lock.acquire(blocking=False):
            return {
                "ok": False, "skipped": True,
                "message": "已有更新检查正在进行，请稍后再试",
                "new_codes": [], "new_draws_count": 0, "checked_at": now_iso(),
            }
        t0 = time.time()
        self._set(running=True, last_reason=reason)
        try:
            # 以数据库为准（而非内存快照）判断已有期号，避免外部写入/删除后漏判
            with self.lock:
                existing = [r["code"] for r in self.service.conn.execute("SELECT code FROM draws")]
            try:
                fetched = crawler.fetch_updates(existing, **self.fetch_kwargs)
            except Exception as exc:  # noqa: BLE001  网络失败：记录到 meta，不中断服务
                msg = f"检查失败：{exc}"
                checked_at = now_iso()
                crawler.log(f"更新检查({reason}) {msg}")
                with self.lock:
                    try:
                        db.set_meta(self.service.conn, "last_check_at", checked_at)
                        db.set_meta(self.service.conn, "last_check_result", msg[:500])
                        db.set_meta(self.service.conn, "last_check_reason", reason)
                    except Exception:  # noqa: BLE001
                        traceback.print_exc()
                self._finish(checked_at, msg, [], error=msg)
                return {
                    "ok": False, "skipped": False, "message": msg, "error": msg,
                    "new_codes": [], "new_draws_count": 0, "checked_at": checked_at,
                    "elapsed_ms": int((time.time() - t0) * 1000),
                }

            try:
                with self.lock:
                    new_codes = crawler.apply_updates(self.service.conn, fetched, reason=reason)
                    row = self.service.conn.execute("SELECT MAX(code) AS mx FROM draws").fetchone()
                    db_latest = row["mx"] if row else None
                    reloaded = bool(new_codes) or (bool(db_latest) and db_latest != self.service.latest["code"])
                    if reloaded:
                        self.service.reload()
                    total = len(self.service.draws)
                    latest = self.service.latest["code"]
            except Exception as exc:  # noqa: BLE001  写库/重算失败
                msg = f"写入或重算失败：{exc}"
                traceback.print_exc()
                self._finish(now_iso(), msg, [], error=msg)
                return {
                    "ok": False, "skipped": False, "message": msg, "error": msg,
                    "new_codes": [], "new_draws_count": 0, "checked_at": now_iso(),
                    "elapsed_ms": int((time.time() - t0) * 1000),
                }

            checked_at = fetched.get("checked_at") or now_iso()
            if new_codes:
                msg = f"发现 {len(new_codes)} 期新开奖（{'、'.join(new_codes)}），已入库并重算 9 个模型"
            elif reloaded:
                msg = "库内数据已变化，已重算 9 个模型"
            else:
                msg = "已是最新，无需更新"
            elapsed_ms = int((time.time() - t0) * 1000)
            crawler.log(f"更新检查({reason}) {msg}（{elapsed_ms}ms）")
            self._finish(checked_at, msg, new_codes, total=total, latest=latest)
            return {
                "ok": True, "skipped": False, "reason": reason, "message": msg,
                "new_codes": new_codes, "new_draws_count": len(new_codes), "reloaded": reloaded,
                "requests": fetched.get("requests", 0), "checked_at": checked_at,
                "total_draws": total, "latest_code": latest, "elapsed_ms": elapsed_ms,
            }
        finally:
            self._set(running=False)
            self._run_lock.release()

    def _finish(
        self,
        checked_at: str,
        msg: str,
        new_codes: list[str],
        error: str | None = None,
        total: int | None = None,
        latest: str | None = None,
    ) -> None:
        with self._state_lock:
            st = self._state
            st["checks"] += 1
            st["last_check_at"] = checked_at
            st["last_message"] = msg
            st["last_new_codes"] = list(new_codes)
            st["last_error"] = error
            if new_codes:
                st["updates_applied"] += 1

    # ------------------------------------------------------------------ 后台线程
    def start(self) -> None:
        if not self.enabled or self._thread is not None:
            return
        self._thread = threading.Thread(target=self._loop, name="dlt-refresh", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        reason = "startup"
        while not self._stop.is_set():
            try:
                self.run_check(reason)
            except Exception:  # noqa: BLE001
                traceback.print_exc()
            if self.interval <= 0:
                break
            self._set(next_check_at=_ts_to_iso(time.time() + self.interval))
            if self._stop.wait(self.interval):
                break
            reason = "scheduled"
        self._set(next_check_at=None)
