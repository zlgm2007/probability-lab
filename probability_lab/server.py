#!/usr/bin/env python3
"""概率实验室 Web 服务（双色球 + 大乐透，纯 Python 标准库，无需额外依赖）。

启动：
    python3 server.py --port 8765

接口分两组，数据完全隔离：
    /api/*       福利彩票 · 双色球（MySQL ssq 库）
    /api/dlt/*   体育彩票 · 大乐透（MySQL dlt 库）
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from .dlt.engine import Service as DltService, ServiceError as DltServiceError, DEFAULT_SEED as DLT_DEFAULT_SEED
from .dlt.models import ALL_KEYS as DLT_ALL_KEYS
from .dlt.refresher import RefreshManager as DltRefreshManager
from .paths import WEB_DIR
from .ssq.engine import Service, ServiceError, DEFAULT_SEED
from .ssq.models import ALL_KEYS
from .ssq.refresher import RefreshManager
SERVICE_LOCK = threading.Lock()
SERVICE: Service | None = None
REFRESHER: RefreshManager | None = None
# 大乐透独立服务 / 锁 / 刷新器（与双色球完全隔离）
DLT_LOCK = threading.Lock()
DLT_SERVICE: DltService | None = None
DLT_REFRESHER: DltRefreshManager | None = None
ServiceErrorTypes = (ServiceError, DltServiceError)
STATIC_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".json": "application/json; charset=utf-8",
    ".png": "image/png",
    ".ico": "image/x-icon",
}


def _pred_filters(qs: dict) -> dict:
    """解析预测留档的筛选参数（期号 / 模型 / 状态 / 来源）。"""
    ev = (qs.get("evaluated") or [""])[0].strip().lower()
    return {
        "issue": (qs.get("issue") or [""])[0].strip() or None,
        "model": (qs.get("model") or [""])[0].strip() or None,
        "evaluated": True if ev in ("1", "true") else False if ev in ("0", "false") else None,
        "source": (qs.get("source") or [""])[0].strip() or None,
        "pid": (qs.get("id") or [""])[0].strip() or None,
    }


def _dlt_pred_filters(qs: dict) -> dict:
    """解析大乐透预测留档筛选参数（期号 / 模型 / 状态 / 来源 / 追加）。"""
    out = _pred_filters(qs)
    ap = (qs.get("appended") or [""])[0].strip().lower()
    out["appended"] = True if ap in ("1", "true") else False if ap in ("0", "false") else None
    return out


def _truthy(v) -> bool:
    if isinstance(v, str):
        return v.strip().lower() in ("1", "true", "yes", "on")
    return bool(v)


class Handler(BaseHTTPRequestHandler):
    server_version = "SSQLab/1.0"

    def log_message(self, fmt: str, *args) -> None:  # noqa: A003
        if "/api/" in (self.path or "") or self.path == "/":
            print(f"[{time.strftime('%H:%M:%S')}] {self.address_string()} {fmt % args}", flush=True)

    # ---------------------------------------------------------------- helpers
    def _send_json(self, payload, status: int = 200) -> None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(data)

    def _send_csv(self, text: str, filename: str) -> None:
        data = text.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/csv; charset=utf-8")
        self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(data)

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def _send_error_json(self, message: str, status: int = 400) -> None:
        self._send_json({"error": message}, status)

    def _read_json(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            return {}
        if length > 2_000_000:
            raise ServiceError("请求体过大")
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception as exc:  # noqa: BLE001
            raise ServiceError(f"请求 JSON 无法解析: {exc}")
        if not isinstance(data, dict):
            raise ServiceError("请求体必须是 JSON 对象")
        return data

    def _serve_static(self, rel: str) -> None:
        rel = rel.lstrip("/")
        if not rel:
            rel = "index.html"
        path = (WEB_DIR / rel).resolve()
        if not str(path).startswith(str(WEB_DIR.resolve())) or not path.is_file():
            self._send_error_json("Not Found", 404)
            return
        ctype = STATIC_TYPES.get(path.suffix.lower()) or mimetypes.guess_type(str(path))[0] or "application/octet-stream"
        data = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        # 本地工具型服务：静态资源每次回源校验，避免更新脚本后浏览器仍用旧缓存
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    # ---------------------------------------------------------------- 大乐透路由（/api/dlt/*）
    def _dlt_unavailable(self) -> bool:
        if DLT_SERVICE is None:
            self._send_error_json("大乐透服务未启用：请先运行 scripts/fetch_dlt.py 初始化 dlt 数据库", 503)
            return True
        return False

    def _dlt_get(self, sub: str, qs: dict) -> None:
        """sub 为 /api/dlt 之后的部分，例如 /overview、/predictions。"""
        if self._dlt_unavailable():
            return
        try:
            if sub == "/refresh/status":
                if DLT_REFRESHER is None:
                    self._send_error_json("大乐透自动刷新未启用", 503)
                else:
                    self._send_json({"ok": True, **DLT_REFRESHER.status()})
                return
            with DLT_LOCK:
                if sub == "/overview":
                    self._send_json(DLT_SERVICE.overview())
                elif sub == "/models":
                    self._send_json({"models": [DLT_SERVICE.model_payload(k) for k in DLT_ALL_KEYS], "keys": DLT_ALL_KEYS})
                elif sub == "/trends":
                    window = (qs.get("window") or ["100"])[0]
                    self._send_json(DLT_SERVICE.trends(window))
                elif sub == "/curve":
                    model = (qs.get("model") or ["ensemble"])[0]
                    appended = _truthy((qs.get("appended") or ["0"])[0])
                    self._send_json(DLT_SERVICE.stake_curve(model, appended))
                elif sub == "/backtest":
                    self._send_json(DLT_SERVICE.backtest())
                elif sub == "/backtest_portfolio":
                    budget = (qs.get("budget") or ["100"])[0]
                    refresh = _truthy((qs.get("refresh") or ["0"])[0])
                    self._send_json(DLT_SERVICE.portfolio_backtest(budget, refresh=refresh))
                elif sub == "/rules":
                    self._send_json(DLT_SERVICE.rules())
                elif sub == "/predictions":
                    self._send_json(DLT_SERVICE.predictions_payload(**_dlt_pred_filters(qs)))
                elif sub == "/predictions/export":
                    csv_text = DLT_SERVICE.predictions_csv(**_dlt_pred_filters(qs))
                    stamp = time.strftime("%Y%m%d_%H%M%S")
                    self._send_csv(csv_text, f"dlt_predictions_{stamp}.csv")
                elif sub == "/predictions/detail":
                    pid = (qs.get("id") or [""])[0].strip()
                    self._send_json(DLT_SERVICE.prediction_detail(pid))
                elif sub == "/predictions/tickets.csv":
                    pid = (qs.get("id") or [""])[0].strip()
                    csv_text = DLT_SERVICE.prediction_tickets_csv(pid)
                    self._send_csv(csv_text, f"dlt_prediction_{pid}_tickets.csv")
                elif sub == "/plan":
                    model = (qs.get("model") or ["ensemble"])[0]
                    budget = (qs.get("budget") or ["100"])[0]
                    appended = _truthy((qs.get("appended") or ["0"])[0])
                    self._send_json(DLT_SERVICE.plan(model, budget, appended))
                else:
                    self._send_error_json("未知接口", 404)
        except ServiceErrorTypes as exc:
            self._send_error_json(str(exc), 404 if "不存在" in str(exc) else 400)
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            self._send_error_json(f"服务器内部错误: {exc}", 500)

    def _dlt_delete(self, path: str, qs: dict) -> None:
        if self._dlt_unavailable():
            return
        try:
            if path == "/api/dlt/predictions":
                pid = (qs.get("id") or [""])[0].strip()
            elif path.startswith("/api/dlt/predictions/"):
                pid = path[len("/api/dlt/predictions/"):].strip("/")
            else:
                self._send_error_json("未知接口", 404)
                return
            with DLT_LOCK:
                self._send_json(DLT_SERVICE.delete_prediction(pid))
        except ServiceErrorTypes as exc:
            self._send_error_json(str(exc), 404 if "不存在" in str(exc) else 400)
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            self._send_error_json(f"服务器内部错误: {exc}", 500)

    def _dlt_post(self, path: str, body: dict) -> None:
        if self._dlt_unavailable():
            return
        try:
            if path == "/api/dlt/refresh":
                if DLT_REFRESHER is None:
                    self._send_error_json("大乐透自动刷新未启用", 503)
                    return
                reason = str(body.get("reason") or "manual")
                self._send_json(DLT_REFRESHER.run_check(reason=reason))
                return
            with DLT_LOCK:
                if path == "/api/dlt/plan":
                    model = body.get("model", "ensemble")
                    budget = body.get("budget", 100)
                    appended = _truthy(body.get("appended", False))
                    seed = body.get("seed")
                    seed_i = int(seed) if seed is not None else DLT_DEFAULT_SEED
                    self._send_json(DLT_SERVICE.plan(model, budget, appended, seed=seed_i))
                elif path == "/api/dlt/plan_all":
                    budget = body.get("budget", 100)
                    appended = _truthy(body.get("appended", False))
                    seed = body.get("seed")
                    seed_i = int(seed) if seed is not None else DLT_DEFAULT_SEED
                    self._send_json(DLT_SERVICE.plan_all(budget, appended, seed=seed_i))
                elif path == "/api/dlt/predictions":
                    model = body.get("model", "ensemble")
                    budget = body.get("budget", 100)
                    appended = _truthy(body.get("appended", False))
                    record = DLT_SERVICE.save_prediction(model, budget, appended, tickets=body.get("tickets"))
                    payload = DLT_SERVICE.predictions_payload()
                    self._send_json({"ok": True, "record": record, "items": payload["items"], "summary": payload["summary"]})
                else:
                    self._send_error_json("未知接口", 404)
        except ServiceErrorTypes as exc:
            self._send_error_json(str(exc), 400)
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            self._send_error_json(f"服务器内部错误: {exc}", 500)

    # ---------------------------------------------------------------- routes
    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)
        if not path.startswith("/api/"):
            if path in ("/dlt", "/dlt/", "/dlt/index.html"):
                path = "/dlt.html"
            self._serve_static(path)
            return
        if path.startswith("/api/dlt/"):
            self._dlt_get(path[len("/api/dlt"):], qs)
            return
        try:
            # 刷新相关接口自带锁，不能放在 SERVICE_LOCK 内（否则与检查线程互锁）
            if path == "/api/refresh/status":
                if REFRESHER is None:
                    self._send_error_json("自动刷新未启用", 503)
                else:
                    self._send_json({"ok": True, **REFRESHER.status()})
                return
            with SERVICE_LOCK:
                if path == "/api/overview":
                    self._send_json(SERVICE.overview())
                elif path == "/api/models":
                    self._send_json({"models": [SERVICE.model_payload(k) for k in ALL_KEYS], "keys": ALL_KEYS})
                elif path == "/api/trends":
                    window = (qs.get("window") or ["100"])[0]
                    self._send_json(SERVICE.trends(window))
                elif path == "/api/curve":
                    model = (qs.get("model") or ["ensemble"])[0]
                    special = (qs.get("special") or ["0"])[0] in ("1", "true", "True")
                    self._send_json(SERVICE.stake_curve(model, special))
                elif path == "/api/backtest":
                    self._send_json(SERVICE.backtest())
                elif path == "/api/backtest_portfolio":
                    budget = (qs.get("budget") or ["100"])[0]
                    special = (qs.get("special") or ["0"])[0] in ("1", "true", "True")
                    refresh = (qs.get("refresh") or ["0"])[0] in ("1", "true", "True")
                    self._send_json(SERVICE.portfolio_backtest(budget, special, refresh=refresh))
                elif path == "/api/rules":
                    self._send_json(SERVICE.rules())
                elif path == "/api/predictions":
                    self._send_json(SERVICE.predictions_payload(**_pred_filters(qs)))
                elif path == "/api/predictions/export":
                    filters = _pred_filters(qs)
                    csv_text = SERVICE.predictions_csv(**filters)
                    stamp = time.strftime("%Y%m%d_%H%M%S")
                    self._send_csv(csv_text, f"ssq_predictions_{stamp}.csv")
                elif path == "/api/predictions/detail":
                    pid = (qs.get("id") or [""])[0].strip()
                    self._send_json(SERVICE.prediction_detail(pid))
                elif path == "/api/predictions/tickets.csv":
                    pid = (qs.get("id") or [""])[0].strip()
                    csv_text = SERVICE.prediction_tickets_csv(pid)
                    self._send_csv(csv_text, f"ssq_prediction_{pid}_tickets.csv")
                elif path == "/api/plan":
                    # 便于调试的 GET 版本
                    model = (qs.get("model") or ["ensemble"])[0]
                    budget = (qs.get("budget") or ["100"])[0]
                    special = (qs.get("special") or ["0"])[0] in ("1", "true", "True")
                    self._send_json(SERVICE.plan(model, budget, special))
                else:
                    self._send_error_json("未知接口", 404)
        except ServiceError as exc:
            self._send_error_json(str(exc), 404 if "不存在" in str(exc) else 400)
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            self._send_error_json(f"服务器内部错误: {exc}", 500)

    def do_DELETE(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)
        if path.startswith("/api/dlt/"):
            self._dlt_delete(path, qs)
            return
        try:
            if path == "/api/predictions":
                pid = (qs.get("id") or [""])[0].strip()
            elif path.startswith("/api/predictions/"):
                pid = path[len("/api/predictions/"):].strip("/")
            else:
                self._send_error_json("未知接口", 404)
                return
            with SERVICE_LOCK:
                self._send_json(SERVICE.delete_prediction(pid))
        except ServiceError as exc:
            self._send_error_json(str(exc), 404 if "不存在" in str(exc) else 400)
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            self._send_error_json(f"服务器内部错误: {exc}", 500)

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            body = self._read_json()
            if path.startswith("/api/dlt/"):
                self._dlt_post(path, body)
                return
            if path == "/api/refresh":
                # 网络抓取在业务锁之外执行；有新期时才短暂加锁写库 + 重算模型
                if REFRESHER is None:
                    self._send_error_json("自动刷新未启用", 503)
                    return
                reason = str(body.get("reason") or "manual")
                self._send_json(REFRESHER.run_check(reason=reason))
                return
            with SERVICE_LOCK:
                if path == "/api/plan":
                    model = body.get("model", "ensemble")
                    budget = body.get("budget", 100)
                    special = bool(body.get("special", False))
                    seed = body.get("seed")
                    seed_i = int(seed) if seed is not None else 20261221
                    self._send_json(SERVICE.plan(model, budget, special, seed=seed_i))
                elif path == "/api/plan_all":
                    # 批量投注：全部模型各生成一组方案并保存留档
                    budget = body.get("budget", 100)
                    special = bool(body.get("special", False))
                    seed = body.get("seed")
                    seed_i = int(seed) if seed is not None else DEFAULT_SEED
                    self._send_json(SERVICE.plan_all(budget, special, seed=seed_i))
                elif path == "/api/predictions":
                    model = body.get("model", "ensemble")
                    budget = body.get("budget", 100)
                    special = bool(body.get("special", False))
                    record = SERVICE.save_prediction(model, budget, special, tickets=body.get("tickets"))
                    payload = SERVICE.predictions_payload()
                    self._send_json({"ok": True, "record": record, "items": payload["items"], "summary": payload["summary"]})
                else:
                    self._send_error_json("未知接口", 404)
        except ServiceError as exc:
            self._send_error_json(str(exc), 400)
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            self._send_error_json(f"服务器内部错误: {exc}", 500)


def main() -> None:
    global SERVICE, REFRESHER, DLT_SERVICE, DLT_REFRESHER
    parser = argparse.ArgumentParser(description="概率实验室 Web 服务（双色球 + 大乐透）")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--refresh-interval", type=float, default=1800.0,
                        help="自动检查新开奖的间隔秒数（默认 1800；设 0 表示只在启动时检查一次）")
    parser.add_argument("--refresh-pages", type=int, default=2,
                        help="每次检查最多翻官网几页（每页 100 期）")
    parser.add_argument("--no-refresh", action="store_true", help="关闭启动自检与定时更新")
    args = parser.parse_args()

    t0 = time.time()
    try:
        SERVICE = Service()
    except Exception as exc:  # noqa: BLE001
        print(
            f"启动失败：{exc}\n"
            "请检查 config/db.json（可复制 config/db.example.json；默认连接本机 MySQL root@127.0.0.1:3306/ssq）与 MySQL 服务状态；\n"
            "如需临时回退到 SQLite：设置环境变量 SSQ_DB_BACKEND=sqlite 后重新启动。",
            flush=True,
        )
        raise SystemExit(1)
    storage = SERVICE.overview()["storage"]
    print(f"模型状态已就绪：{len(SERVICE.draws)} 期数据，最新 {SERVICE.latest['code']}，用时 {time.time() - t0:.2f}s", flush=True)
    print(f"存储后端：{storage['backend']}（{storage['dsn']}）", flush=True)
    REFRESHER = RefreshManager(
        SERVICE, SERVICE_LOCK,
        interval=args.refresh_interval,
        enabled=not args.no_refresh,
        fetch_kwargs={"max_pages": max(1, args.refresh_pages)},
    )
    SERVICE.refresh_manager = REFRESHER
    if REFRESHER.enabled:
        REFRESHER.start()
        print(f"启动自检已触发，之后每 {args.refresh_interval:.0f}s 检查一次官网新开奖", flush=True)
    else:
        print("自动更新已关闭（--no-refresh），仅使用库内数据", flush=True)

    # ---------------- 大乐透（独立服务 / 独立数据库 / 独立刷新线程；失败不影响双色球）
    t_dlt = time.time()
    try:
        DLT_SERVICE = DltService()
        dlt_storage = DLT_SERVICE.overview()["storage"]
        print(
            f"大乐透已就绪：{len(DLT_SERVICE.draws)} 期数据，最新 {DLT_SERVICE.latest['code']}，"
            f"用时 {time.time() - t_dlt:.2f}s，存储 {dlt_storage['backend']}（{dlt_storage['dsn']}）",
            flush=True,
        )
        DLT_REFRESHER = DltRefreshManager(
            DLT_SERVICE, DLT_LOCK,
            interval=args.refresh_interval,
            enabled=not args.no_refresh,
            fetch_kwargs={"max_pages": max(1, args.refresh_pages)},
        )
        DLT_SERVICE.refresh_manager = DLT_REFRESHER
        if DLT_REFRESHER.enabled:
            DLT_REFRESHER.start()
    except Exception as exc:  # noqa: BLE001
        DLT_SERVICE = None
        DLT_REFRESHER = None
        print(f"大乐透未启用：{exc}（可运行 scripts/fetch_dlt.py 初始化 dlt 数据库后重启）", flush=True)

    httpd = ThreadingHTTPServer((args.host, args.port), Handler)
    httpd.daemon_threads = True
    print(f"概率实验室已启动：http://{args.host}:{args.port}/ （双色球） /dlt.html （大乐透）", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止", flush=True)
    finally:
        REFRESHER.stop()
        if DLT_REFRESHER is not None:
            DLT_REFRESHER.stop()
        httpd.server_close()


if __name__ == "__main__":
    main()
