#!/bin/bash
# Entfernt den automatischen Themes-Lauf.
LABEL=local.tradingtool-themes
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
rm -f "$HOME/Library/LaunchAgents/$LABEL.plist"
echo "Autostart entfernt."
