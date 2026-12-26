#!/bin/sh
# 停止概率实验室 Web 服务
#
# 用法：
#   ./bin/stop.sh                  # 默认端口 8765
#   SSQ_PORT=9000 ./bin/stop.sh    # 与 start.sh 使用的端口一致
#
# 行为：
#   1. 先查端口监听进程（lsof），再核对 logs/server.pid；
#   2. 只停止「工作目录为本项目」的 server.py 进程，避免误杀占用同一端口的其它程序；
#   3. 未在运行时提示并返回 0（可重复执行）；先 TERM 等待 10 秒，仍在则 KILL。
set -u

DIR=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd) || exit 1
PORT=${SSQ_PORT:-8765}
LOG_DIR="$DIR/logs"
PID_FILE="$LOG_DIR/server.pid"

# 判断某 PID 是否确实是本项目的服务进程（工作目录 = 项目根目录，或命令行含本项目 server.py）
is_our_service() {
  p=$1
  kill -0 "$p" 2>/dev/null || return 1
  cwd=""
  if command -v lsof >/dev/null 2>&1; then
    cwd=$(lsof -a -p "$p" -d cwd -Fn 2>/dev/null | sed -n 's/^n//p' | head -n 1)
  fi
  # 能读到命令行时（正常终端环境）：必须同时是 server.py 且工作目录为本项目
  if command -v ps >/dev/null 2>&1; then
    cmd=$(ps -p "$p" -o command= 2>/dev/null)
    if [ -n "$cmd" ]; then
      case "$cmd" in
        *"server.py"*)
          if [ "$cwd" = "$DIR" ]; then return 0; fi
          ;;
      esac
      return 1
    fi
  fi
  # ps 不可用（受限环境）时退化为仅按工作目录判断
  [ -n "$cwd" ] && [ "$cwd" = "$DIR" ] && return 0
  return 1
}

PIDS=""
# 1) 端口监听者
if command -v lsof >/dev/null 2>&1; then
  PIDS=$(lsof -nP -iTCP:"$PORT" -sTCP:LISTEN -t 2>/dev/null | tr '\n' ' ')
fi
# 2) PID 文件记录的进程（若仍在运行）
if [ -f "$PID_FILE" ]; then
  FILE_PID=$(cat "$PID_FILE" 2>/dev/null | tr -dc '0-9')
  if [ -n "$FILE_PID" ] && kill -0 "$FILE_PID" 2>/dev/null; then
    case " $PIDS " in
      *" $FILE_PID "*) ;;
      *) PIDS="$PIDS$FILE_PID " ;;
    esac
  fi
fi

TARGETS=""
SKIPPED=""
for p in $PIDS; do
  if is_our_service "$p"; then
    case " $TARGETS " in *" $p "*) ;; *) TARGETS="$TARGETS$p " ;; esac
  else
    case " $SKIPPED " in *" $p "*) ;; *) SKIPPED="$SKIPPED$p " ;; esac
  fi
done

if [ -z "$TARGETS" ]; then
  if [ -n "$SKIPPED" ]; then
    SKIPPED_SHOW=$(printf '%s' "$SKIPPED" | sed 's/ *$//')
    echo "⚠ 端口 $PORT 被其它程序占用（PID ${SKIPPED_SHOW}），不属于本项目，未做处理" >&2
  else
    echo "ℹ 服务未在运行（端口 $PORT 无监听进程）"
  fi
  rm -f "$PID_FILE"
  exit 0
fi

FAILED=0
for p in $TARGETS; do
  echo "→ 正在停止服务：PID $p"
  kill -TERM "$p" 2>/dev/null
  i=0
  while [ "$i" -lt 20 ] && kill -0 "$p" 2>/dev/null; do
    sleep 0.5
    i=$((i + 1))
  done
  if kill -0 "$p" 2>/dev/null; then
    echo "  10 秒未退出，强制结束（KILL）"
    kill -KILL "$p" 2>/dev/null
    sleep 0.3
  fi
  if kill -0 "$p" 2>/dev/null; then
    echo "✗ 停止失败：PID $p 仍在运行" >&2
    FAILED=1
  else
    echo "✓ 已停止：PID $p"
  fi
done

rm -f "$PID_FILE"
exit "$FAILED"
