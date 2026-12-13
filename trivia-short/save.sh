#!/bin/bash
# results/ だけを保存する。途中で別の原稿が push されていても、取り込んでから送り直す
git config user.name "trivia-short-bot"; git config user.email "actions@users.noreply.github.com"
git add trivia-short/results
git diff --cached --quiet && exit 0
git commit -q -m "trivia-short: $1 [skip ci]"
for i in 1 2 3 4 5; do git pull -q --rebase origin claude/trivia-short && git push -q origin HEAD:claude/trivia-short && exit 0; sleep 3; done
exit 1
