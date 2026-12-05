#!/bin/bash
# Entfernt den automatischen Themes-Lauf.
LABEL=local.tradingtool-themes
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
rm -f "$HOME/Library/LaunchAgents/$LABEL.plist"
launchctl bootout "gui/$(id -u)/$LABEL-watch" 2>/dev/null || true
rm -f "$HOME/Library/LaunchAgents/$LABEL-watch.plist"
echo "Autostart und Dienst für „Jetzt rechnen“ entfernt."
