#!/usr/bin/env bash
# ============================================================
# PageHelper 网络连通性诊断脚本（在服务器上运行）
# 用法: bash test-network.sh
# 检查: DNS 解析 / 443 端口 / LLM 端点 / Sciverse API 实际请求
# ============================================================

echo "===== 1. DNS 解析测试 ====="
for host in api.sciverse.space www.sciverse.space sciverse.space; do
  echo -n "  $host -> "
  if command -v getent >/dev/null 2>&1; then
    ip=$(getent hosts "$host" | awk '{print $1}' | head -1)
    [ -n "$ip" ] && echo "OK ($ip)" || echo "解析失败"
  elif command -v nslookup >/dev/null 2>&1; then
    nslookup "$host" 2>/dev/null | grep -m1 Address | awk '{print $2}' | grep -qE '^[0-9.]+$' \
      && echo "OK" || echo "解析失败"
  else
    echo "无 getent/nslookup 工具"
  fi
done

echo ""
echo "===== 2. TCP 443 连通性 (Sciverse API) ====="
timeout 5 bash -c "echo > /dev/tcp/api.sciverse.space/443" 2>/dev/null \
  && echo "  api.sciverse.space:443 -> 可达" || echo "  api.sciverse.space:443 -> 不可达"
timeout 5 bash -c "echo > /dev/tcp/sciverse.space/443" 2>/dev/null \
  && echo "  sciverse.space:443     -> 可达" || echo "  sciverse.space:443     -> 不可达"

echo ""
echo "===== 3. LLM 端点 (10.180.17.11:3000) ====="
timeout 5 bash -c "echo > /dev/tcp/10.180.17.11/3000" 2>/dev/null \
  && echo "  10.180.17.11:3000 -> 可达" || echo "  10.180.17.11:3000 -> 不可达"

echo ""
echo "===== 4. Sciverse API 实际请求 (curl) ====="
if command -v curl >/dev/null 2>&1; then
  curl -s -o /dev/null -w "  HTTP %{http_code} (耗时 %{time_total}s)\n" \
    --max-time 10 "https://api.sciverse.space/" 2>&1 \
    || echo "  curl 失败 (exit $?)"
else
  echo "  未安装 curl"
fi

echo ""
echo "===== 5. DNS 服务器配置 (/etc/resolv.conf) ====="
if [ -f /etc/resolv.conf ]; then
  grep -vE '^#|^$' /etc/resolv.conf
else
  echo "  无 /etc/resolv.conf"
fi

echo ""
echo "===== 6. 本机 hosts 是否写死域名 ====="
if [ -f /etc/hosts ]; then
  grep -E "sciverse|api\." /etc/hosts || echo "  无相关记录"
fi

echo ""
echo "===== 完成 ====="
echo "如果 1/2 都失败 → 服务器无外网 DNS，需配置 /etc/resolv.conf 或代理"
echo "如果 2 可达但 4 失败 → DNS 正常但 HTTP 层被防火墙拦"
echo "如果 1 失败但 2 可达 → hosts 里写死 IP 可绕过 DNS（临时方案）"
