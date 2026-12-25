#!/usr/bin/env bash
# 功能：全量备份——MySQL 逻辑dump + Redis RDB + Milvus Lite 文件（三件套）
# 用法：bash scripts/backup.sh [输出目录]   默认 backups/YYYYmmdd-HHMMSS/
# 数据流向：mysqldump jxc → sql；redis-cli BGSAVE → rdb；cp jxc_rag.db → vector/
# 恢复：bash scripts/restore.sh <备份目录>   （含恢复演练说明）
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STAMP="$(date +%Y%m%d-%H%M%S)"
OUT="${1:-$ROOT/backups/$STAMP}"
MYSQL_DUMP="${MYSQL_DUMP:-mysqldump}"
MYSQL_ARGS="${MYSQL_ARGS:--uroot -p123456 --default-character-set=utf8mb4}"

mkdir -p "$OUT/vector"

echo "[1/3] MySQL → $OUT/jxc.sql"
$MYSQL_DUMP $MYSQL_ARGS --single-transaction --routines jxc > "$OUT/jxc.sql"
echo "      $(wc -c < "$OUT/jxc.sql") bytes"

echo "[2/3] Redis RDB → $OUT/dump.rdb"
REDIS_CLI="${REDIS_CLI:-redis-cli}"
if command -v "$REDIS_CLI" >/dev/null 2>&1; then
    "$REDIS_CLI" BGSAVE >/dev/null 2>&1 || true
    sleep 2
    RDB_DIR="$("$REDIS_CLI" CONFIG GET dir 2>/dev/null | tail -1 || true)"
    if [ -n "${RDB_DIR:-}" ] && cp "$RDB_DIR/dump.rdb" "$OUT/dump.rdb" 2>/dev/null; then
        echo "      $(wc -c < "$OUT/dump.rdb") bytes"
    else
        echo "      [跳过] 未找到 dump.rdb"
    fi
else
    echo "      [跳过] redis-cli 不在 PATH（设 REDIS_CLI=D:/Redis5/redis-cli.exe 启用）"
fi

echo "[3/3] Milvus Lite → $OUT/vector/"
if [ -e "$ROOT/ai-service/data/milvus/jxc_rag.db" ]; then
    cp -R "$ROOT/ai-service/data/milvus/jxc_rag.db" "$OUT/vector/"
    echo "      $(du -sb "$OUT/vector/jxc_rag.db" | cut -f1) bytes"
else
    echo "      [跳过] 索引不存在"
fi

echo "备份完成: $OUT"
echo "恢复演练: bash scripts/restore_drill.sh $STAMP"
