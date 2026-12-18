#!/usr/bin/env bash
# backup_restore.sh - резервне копіювання та відновлення конфігурації теплиці.
#   ./backup_restore.sh backup  [каталог_конфігурації_openHAB] [каталог_архівів]
#   ./backup_restore.sh restore <архів.tar.gz> [каталог_конфігурації_openHAB]
# Секрети (токени, паролі) входять до архіву, тому архів зберігати лише в захищеному місці.
set -euo pipefail
CMD="${1:?вкажіть backup або restore}"
case "$CMD" in
  backup)
    CONF="${2:-/etc/openhab}"; DEST="${3:-./backups}"
    mkdir -p "$DEST"
    ARCHIVE="$DEST/greenhouse-config-$(date +%Y%m%d-%H%M%S).tar.gz"
    tar -czf "$ARCHIVE" -C "$CONF" things items rules sitemaps persistence services transform
    echo "Резервну копію створено: $ARCHIVE"
    ;;
  restore)
    ARCHIVE="${2:?вкажіть архів}"; CONF="${3:-/etc/openhab}"
    tar -tzf "$ARCHIVE" >/dev/null                     # перевірка цілісності архіву
    tar -xzf "$ARCHIVE" -C "$CONF"
    echo "Конфігурацію відновлено з $ARCHIVE. Перезапустіть openHAB: systemctl restart openhab"
    ;;
  *) echo "Невідома команда: $CMD" >&2; exit 1 ;;
esac
