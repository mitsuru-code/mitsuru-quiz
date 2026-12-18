# ichiji: Antigravity CLI（agy）で毎朝の一次情報収集を行う。Windows のタスクスケジューラから呼ぶ。
# 登録方法は ichiji/ANTIGRAVITY.md §5-B (3) の「CLI で動かす」を参照。
# Windows PowerShell 5.1 で日本語を正しく読むため、このファイルは UTF-8（BOM 付き）で保存すること。

$ErrorActionPreference = 'Continue'
$repo = Split-Path -Parent $PSScriptRoot          # リポジトリのルート（このファイルは ichiji/ の中）
Set-Location $repo

$model = 'claude-sonnet-5-5-medium'               # モデルは固定（変えるときは試験で確認してから）
$agy = Join-Path $env:LOCALAPPDATA 'agy\bin\agy.exe'

$logDir = Join-Path $repo 'ichiji\inbox\logs'     # ichiji/inbox/ は git の対象外
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$log = Join-Path $logDir ('agy-' + (Get-Date -Format 'yyyyMMdd-HHmm') + '.log')

$prompt = 'mitsuru-quiz リポジトリで一次情報の定期収集を行う。ichiji/ANTIGRAVITY.md の §6「毎日の流れ」に従い、まず連携チェック（スキル ichiji-escalate の A）で Claude からの回答・指示を処理し、続けてスキル ichiji-browser を実行する（クラウドで拾えなかったサイトだけブラウザで補う→取り込み→見直し→コミット→報告）。ブラウザが使えない場合はスキル ichiji-collect だけを実行し、その旨を報告に書く。Tavily などの検索APIは使わない。force push はしない。最後に、今回増えた⭐重要の見出しとリンク、失敗した情報源を日本語で報告する。'

"=== 開始 $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') モデル $model ===" | Out-File -FilePath $log -Encoding utf8
& git pull --rebase 2>&1 | Out-File -FilePath $log -Append -Encoding utf8
& $agy -p $prompt --model $model --mode auto --print-timeout 60m 2>&1 | Out-File -FilePath $log -Append -Encoding utf8
"=== 終了 $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') 終了コード $LASTEXITCODE ===" | Out-File -FilePath $log -Append -Encoding utf8

# 30日より古い記録は消す（このフォルダの agy-*.log だけ）
Get-ChildItem -Path $logDir -Filter 'agy-*.log' | Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-30) } | Remove-Item
