#!/usr/bin/env bash
# 功能：恢复演练（A5 关键证据）——备份集恢复进影子库 jxc_restore_test → 行数核对 → 清理
# 用法：bash scripts/restore_drill.sh [备份时间戳]   默认用最近一次 backups/*/
# 原则：不碰演示库 jxc；演练=恢复到新库+校验，证明备份真的可用
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STAMP="${1:-$(ls -1t "$ROOT/backups" | head -1)}"
BACKUP="$ROOT/backups/$STAMP"
[ -f "$BACKUP/jxc.sql" ] || { echo "找不到备份: $BACKUP/jxc.sql"; exit 2; }
MYSQL_ARGS="${MYSQL_ARGS:--uroot -p123456 --default-character-set=utf8mb4}"

echo "[1/4] 创建影子库 jxc_restore_test（存在则先清）"
mysql $MYSQL_ARGS -e "DROP DATABASE IF EXISTS jxc_restore_test; CREATE DATABASE jxc_restore_test CHARACTER SET utf8mb4;"

echo "[2/4] 恢复 $BACKUP/jxc.sql"
mysql $MYSQL_ARGS jxc_restore_test < "$BACKUP/jxc.sql"

echo "[3/4] 行数核对（jxc vs jxc_restore_test）"
MISMATCH=0
TABLES=$(mysql $MYSQL_ARGS -N -e "SELECT table_name FROM information_schema.tables WHERE table_schema='jxc_restore_test' AND table_type='BASE TABLE'" | tr -d '\r')
for t in $TABLES; do
  A=$(mysql $MYSQL_ARGS -N -e "SELECT COUNT(*) FROM jxc.\`$t\`" 2>/dev/null | tr -d '\r' || true)
  B=$(mysql $MYSQL_ARGS -N -e "SELECT COUNT(*) FROM jxc_restore_test.\`$t\`" 2>/dev/null | tr -d '\r' || true)
  # -1/空 = 查询本身失败（如表名带 \r），一律判失败——不许 -1==-1 蒙混过关
  if [ -z "$A" ] || [ -z "$B" ] || [ "$A" = "-1" ] || [ "$B" = "-1" ] || [ "$A" != "$B" ]; then
    echo "  ✗ $t: 源=${A:-ERR} 恢复=${B:-ERR}"
    MISMATCH=1
  else
    echo "  ✓ $t: $A 行"
  fi
done

echo "[4/4] 清理影子库"
mysql $MYSQL_ARGS -e "DROP DATABASE IF EXISTS jxc_restore_test;"

if [ "$MISMATCH" = "0" ]; then
  echo "恢复演练通过 ✓（备份 $STAMP 全表行数一致）"
else
  echo "恢复演练失败 ✗（存在行数差异或查询失败）"
  exit 1
fi
