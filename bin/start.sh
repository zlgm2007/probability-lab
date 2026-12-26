#!/bin/sh
# 启动概率实验室 Web 服务（后台常驻，日志写入 logs/server.log）
#
# 用法：
#   ./bin/start.sh                          # 默认 127.0.0.1:8765
#   SSQ_PORT=9000 ./bin/start.sh            # 指定端口（stop.sh 也要带同样的 SSQ_PORT）
#   ./bin/start.sh --refresh-interval 600   # 其它参数原样传给 server.py
#
# 已启动时会提示正在运行的 PID 并直接返回 0（不会重复启动）。
set -u

DIR=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd) || exit 1
HOST=${SSQ_HOST:-127.0.0.1}
PORT=${SSQ_PORT:-8765}
LOG_DIR="$DIR/logs"
PID_FILE="$LOG_DIR/server.pid"
LOG_FILE="$LOG_DIR/server.log"
CHECK_HOST="$HOST"
[ "$CHECK_HOST" = "0.0.0.0" ] && CHECK_HOST="127.0.0.1"

mkdir -p "$LOG_DIR" || exit 1

# 查找当前是否已有本服务在监听该端口
listening_pid() {
  if command -v lsof >/dev/null 2>&1; then
    lsof -nP -iTCP:"$PORT" -sTCP:LISTEN -t 2>/dev/null | head -n 1
  fi
}

if ! command -v python3 >/dev/null 2>&1; then
  echo "✗ 未找到 python3，请先安装 Python 3" >&2
  exit 1
fi
if [ ! -f "$DIR/server.py" ]; then
  echo "✗ 找不到 $DIR/server.py，请在项目目录内运行本脚本" >&2
  exit 1
fi

EXIST_PID=$(listening_pid)
if [ -n "$EXIST_PID" ]; then
  echo "$EXIST_PID" > "$PID_FILE"
  echo "ℹ 服务已在运行：PID $EXIST_PID · http://$CHECK_HOST:$PORT/ （如需重启请先 ./bin/stop.sh）"
  exit 0
fi

# 清理上次异常退出留下的旧 PID 文件
if [ -f "$PID_FILE" ]; then
  OLD_PID=$(cat "$PID_FILE" 2>/dev/null)
  if [ -z "$OLD_PID" ] || ! kill -0 "$OLD_PID" 2>/dev/null; then
    rm -f "$PID_FILE"
  fi
fi

cd "$DIR" || exit 1

echo "→ 启动服务：http://$CHECK_HOST:$PORT/ （日志：${LOG_FILE}）"
# 以新会话（setsid）后台启动：脱离当前终端与进程组，关掉终端后服务仍常驻
NEW_PID=$(python3 - "$DIR" "$HOST" "$PORT" "$LOG_FILE" "$@" <<'PY' | tr -dc '0-9'
import os, subprocess, sys

proj, host, port, log_path, *extra = sys.argv[1:]
# 清理可能注入子进程的 Python / 沙盒环境变量（普通终端下本就不存在，清理无副作用）
env = {
    k: v for k, v in os.environ.items()
    if k not in ("PYTHONPATH", "PYTHONSTARTUP", "BASH_ENV", "ENV")
    and not k.startswith(("CODEBUDDY_", "WORKBUDDY_"))
}
with open(log_path, "ab") as log:
    proc = subprocess.Popen(
        [sys.executable, "-u", f"{proj}/server.py", "--host", host, "--port", port, *extra],
        cwd=proj,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=log,
        stderr=subprocess.STDOUT,
        start_new_session=True,
        close_fds=True,
    )
print(proc.pid)
PY
)
if [ -z "$NEW_PID" ]; then
  echo "✗ 启动失败：未能创建后台进程" >&2
  tail -n 20 "$LOG_FILE" 2>/dev/null >&2
  exit 1
fi
echo "$NEW_PID" > "$PID_FILE"

# 等待服务就绪（最多约 15 秒）：优先用接口探活，其次看进程是否存活
i=0
READY=0
while [ "$i" -lt 30 ]; do
  if ! kill -0 "$NEW_PID" 2>/dev/null; then
    break
  fi
  if command -v curl >/dev/null 2>&1; then
    if curl -fsS --noproxy '*' -o /dev/null --max-time 1 "http://$CHECK_HOST:$PORT/api/overview" 2>/dev/null; then
      READY=1
      break
    fi
  else
    # 无 curl 时退化为等待 1 秒后认为已就绪
    sleep 1
    READY=1
    break
  fi
  sleep 0.5
  i=$((i + 1))
done

if [ "$READY" = "1" ]; then
  echo "✓ 启动成功：PID $NEW_PID · http://$CHECK_HOST:$PORT/"
  exit 0
fi

echo "✗ 启动失败，最近日志：" >&2
tail -n 20 "$LOG_FILE" 2>/dev/null >&2
if kill -0 "$NEW_PID" 2>/dev/null; then
  kill -TERM "$NEW_PID" 2>/dev/null
fi
rm -f "$PID_FILE"
exit 1
