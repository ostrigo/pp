#!/usr/bin/env bash
# Ночной бэкап БД Poodle's Plate: консистентная копия через sqlite3 .backup,
# gzip и хранение 14 последних копий. Запускается по cron от пользователя poodle.
set -euo pipefail
umask 077

APP_DIR="${APP_DIR:-/opt/poodleplate}"
DB_PATH="${DB_PATH:-$APP_DIR/data/poodleplate.db}"
BACKUP_DIR="${BACKUP_DIR:-$APP_DIR/backups}"
KEEP="${KEEP:-14}"

mkdir -p "$BACKUP_DIR"
stamp="$(date -u +%Y-%m-%dT%H%M%SZ)"
target="$BACKUP_DIR/poodleplate-$stamp.db"

# .backup безопасен при работающем приложении: SQLite сам снимет блокировки.
sqlite3 "$DB_PATH" ".backup '$target'"
gzip -9 "$target"

# Оставляем только последние KEEP копий.
ls -1t "$BACKUP_DIR"/poodleplate-*.db.gz 2>/dev/null | tail -n "+$((KEEP + 1))" | xargs -r rm -f

echo "Бэкап готов: $target.gz"
