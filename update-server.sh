#!/usr/bin/env bash
# ============================================================
# PageHelper 服务器端一键更新脚本
# 用法: 本地打包后上传到服务器，然后:
#   cd /data/demo/pageHelper && bash update-server.sh
# 功能: 停服务 → 备份旧代码 → 解压覆盖(保留 data/logs/.env/.venv)
#       → 装依赖(首次) → 启动 → 健康检查
# ============================================================
set -e

BASE_DIR="$(cd "$(dirname "$0")" && pwd)"
PKG="$BASE_DIR/pagehelper-code.tar.gz"
PID_FILE="$BASE_DIR/logs/server.pid"
LOG_FILE="$BASE_DIR/logs/server.log"
PORT=8020

mkdir -p "$BASE_DIR/logs" "$BASE_DIR/backup"

# ── 0. 检查更新包 ──
if [ ! -f "$PKG" ]; then
  echo "❌ 未找到更新包: $PKG"
  echo "   请先在本地执行 deploy-fast.bat 打包上传后再运行本脚本"
  exit 1
fi

# ── 1. 停止旧服务 ──
# 策略：PID 文件优先 + 端口占用兜底（防止服务是手动/其他方式启动导致 PID 文件失效，
#       此时服务仍占用 $PORT 端口，若不杀新进程会因端口冲突启动失败 = 部署不生效）
STOPPED=0
if [ -f "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
  OLD_PID=$(cat "$PID_FILE")
  echo "==> [1/7] 停止旧服务 (PID $OLD_PID)"
  kill "$OLD_PID" 2>/dev/null || true
  STOPPED=1
else
  echo "==> [1/7] PID 文件无效或进程不存在，按端口 $PORT 查找占用进程..."
fi

# 端口兜底：无论 PID 文件是否有效，只要端口被占就强制停止
if command -v fuser >/dev/null 2>&1; then
  PORT_PIDS=$(fuser "$PORT/tcp" 2>/dev/null || true)
  if [ -n "$PORT_PIDS" ]; then
    echo "    端口 $PORT 被占用: $PORT_PIDS，强制停止"
    fuser -k "$PORT/tcp" 2>/dev/null || true
    STOPPED=1
  fi
elif command -v lsof >/dev/null 2>&1; then
  PORT_PIDS=$(lsof -ti:"$PORT" 2>/dev/null || true)
  if [ -n "$PORT_PIDS" ]; then
    echo "    端口 $PORT 被 PID [$PORT_PIDS] 占用，强制停止"
    echo "$PORT_PIDS" | xargs -r kill 2>/dev/null || true
    STOPPED=1
  fi
else
  echo "    ⚠️ 未找到 fuser/lsof，跳过端口检查（若服务仍在运行请手动停止）"
fi

if [ "$STOPPED" = "0" ]; then
  echo "==> [1/7] 服务未在运行，跳过停止"
fi
sleep 2

# ── 2. 备份旧代码 ──
STAMP=$(date +%Y%m%d_%H%M%S)
BACKUP_DIR="$BASE_DIR/backup/$STAMP"
mkdir -p "$BACKUP_DIR"
echo "==> [2/7] 备份旧代码 → $BACKUP_DIR"
tar -czf "$BACKUP_DIR/code.tar.gz" \
  --exclude='backend/.env' --exclude='.venv' \
  --exclude='*__pycache__*' --exclude='*.pyc' \
  --exclude='data' --exclude='logs' --exclude='backup' --exclude='wheels' \
  -C "$BASE_DIR" backend frontend 2>/dev/null || true
echo "    备份完成"

# ── 3. 解压新代码（保留 .env / .venv / data / logs）──
echo "==> [3/7] 解压新代码 → $BASE_DIR"
tar -xzf "$PKG" -C "$BASE_DIR"

# ── 4. 配置检查：.env 缺失则复制模板（首次部署需手动填写）──
if [ ! -f "$BASE_DIR/backend/.env" ]; then
  echo "==> [4/7] ⚠️ 未找到 backend/.env，已复制模板。请编辑后重启服务！"
  cp "$BASE_DIR/backend/.env.example" "$BASE_DIR/backend/.env"
else
  echo "==> [4/7] backend/.env 已存在，跳过"
fi

# ── 5. 清理 Python 缓存 ──
echo "==> [5/7] 清理 Python 缓存"
find "$BASE_DIR" -name "__pycache__" -type d -exec rm -rf {} + 2>/dev/null || true
find "$BASE_DIR" -name "*.pyc" -delete 2>/dev/null || true

# ── 6. 准备 venv 并安装依赖（首次自动创建；优先用本地 wheels，避免重复下载）──
VENV="$BASE_DIR/.venv"
WHEELS_DIR="$BASE_DIR/wheels"
if [ ! -x "$VENV/bin/python" ]; then
  echo "==> [6/7] 首次部署：创建虚拟环境并安装依赖（优先离线 wheels，可能需要几分钟）"
  # 优先用 miniconda Python 3.13（与 fmea-agent 一致，wheels 是 cp313 编译的）
  PY_BIN=""
  if [ -x /home/appuser/miniconda3/bin/python3.13 ]; then
    PY_BIN=/home/appuser/miniconda3/bin/python3.13
  elif [ -x /opt/miniconda3/bin/python3.13 ]; then
    PY_BIN=/opt/miniconda3/bin/python3.13
  else
    PY_BIN=python3
  fi
  echo "    使用 Python: $PY_BIN"
  "$PY_BIN" -m venv "$VENV"
  "$VENV/bin/pip" install --upgrade pip -q
  if [ -d "$WHEELS_DIR" ] && [ -n "$(ls -A "$WHEELS_DIR" 2>/dev/null)" ]; then
    echo "    使用离线依赖源: $WHEELS_DIR"
    "$VENV/bin/pip" install --find-links="$WHEELS_DIR" -r "$BASE_DIR/backend/requirements.txt" -q
  else
    echo "    wheels 目录为空/不存在，走在线安装"
    "$VENV/bin/pip" install -r "$BASE_DIR/backend/requirements.txt" -q
  fi
else
  echo "==> [6/7] 虚拟环境已存在，跳过安装（依赖变更时请用 deploy-fast.bat wheels 重传后删除服务器 .venv 或手动 pip install）"
fi

# ── 7. 启动服务 + 健康检查 ──
echo "==> [7/7] 启动服务 (port $PORT)"
cd "$BASE_DIR/backend"
nohup "$VENV/bin/python" -m uvicorn app.main:app --host 0.0.0.0 --port "$PORT" >> "$LOG_FILE" 2>&1 &
echo $! > "$PID_FILE"

echo "==> 健康检查"
for i in 1 2 3 4 5 6 7 8 9 10; do
  if curl -s "http://localhost:$PORT/api/health" > /dev/null 2>&1; then
    echo "✅ 服务已启动: http://$(hostname -I 2>/dev/null | awk '{print $1}'):$PORT/ (第 ${i} 次检查通过)"
    echo "   浏览器记得 Ctrl+Shift+R 强刷"
    exit 0
  fi
  sleep 3
done
echo "⚠️  健康检查未通过（30 秒内未就绪），查看日志:"
tail -20 "$LOG_FILE"
echo "   回滚: tar -xzf $BACKUP_DIR/code.tar.gz -C $BASE_DIR && bash update-server.sh"
exit 1
