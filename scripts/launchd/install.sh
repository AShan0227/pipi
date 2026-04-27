#!/usr/bin/env bash
# 安装/启动 / 卸载 Pipi KB daemon
set -e

PLIST_NAME="com.pipi.kb-daemon.plist"
PLIST_SRC="$(cd "$(dirname "$0")" && pwd)/$PLIST_NAME"
PLIST_DST="$HOME/Library/LaunchAgents/$PLIST_NAME"

cmd="${1:-install}"

case "$cmd" in
  install)
    mkdir -p "$HOME/Library/LaunchAgents"
    cp "$PLIST_SRC" "$PLIST_DST"
    launchctl unload "$PLIST_DST" 2>/dev/null || true
    launchctl load "$PLIST_DST"
    echo "✓ 已加载 $PLIST_DST"
    echo "  日志: ~/Library/Logs/pipi-kb-daemon.log"
    ;;
  uninstall)
    launchctl unload "$PLIST_DST" 2>/dev/null || true
    rm -f "$PLIST_DST"
    echo "✓ 已卸载"
    ;;
  reload)
    launchctl unload "$PLIST_DST" 2>/dev/null || true
    cp "$PLIST_SRC" "$PLIST_DST"
    launchctl load "$PLIST_DST"
    echo "✓ 已重新加载"
    ;;
  status)
    launchctl list | grep pipi || echo "未运行"
    ;;
  logs)
    tail -50 "$HOME/Library/Logs/pipi-kb-daemon.log" 2>/dev/null
    echo "---"
    tail -20 "$HOME/Library/Logs/pipi-kb-daemon.err" 2>/dev/null
    ;;
  *)
    echo "Usage: $0 [install|uninstall|reload|status|logs]"
    exit 1
    ;;
esac
