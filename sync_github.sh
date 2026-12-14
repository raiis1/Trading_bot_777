#!/usr/bin/env bash
cd ~/Trading_bot_777 || exit 1
(git config user.name >/dev/null || git config user.name "raiis1")
(git config user.email >/dev/null || git config user.email "raiis1@users.noreply.github.com")
git add -A
git commit -m "${1:-APEX-DNA v36.0 update}" || true
git push && echo "✅ PUSHED TO GITHUB SUCCESSFULLY"
