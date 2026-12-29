# ichiji: 毎朝の見直しを行う。Windows のタスクスケジューラから呼ぶ。登録方法は ichiji/ANTIGRAVITY.md §5-B (3) を参照。
# ここで行うのは準備（文字コード・ドライブ・git の確認と最新化）と、最後の確認・記録だけ。本体は ichiji/daily.py（agy に判定を頼み、反映して push する）。
# Windows PowerShell 5.1 で日本語を正しく読むため、このファイルは UTF-8（BOM 付き）で保存すること。

$ErrorActionPreference = 'Continue'
$repo = Split-Path -Parent $PSScriptRoot          # リポジトリのルート（このファイルは ichiji/ の中）
Set-Location $repo

# 文字化け対策: コンソールと Python の入出力を UTF-8 にする（子プロセスの agy・Python にも引き継がれる）
& chcp.com 65001 > $null
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false
$OutputEncoding = [Console]::OutputEncoding
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'

$model = 'claude-sonnet-5-5-medium'               # モデルは固定（変えるときは試験で確認してから）
$agy = Join-Path $env:LOCALAPPDATA 'agy\bin\agy.exe'

$logDir = Join-Path $repo 'ichiji\inbox\logs'     # ichiji/inbox/ は git の対象外
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$stamp = Get-Date -Format 'yyyyMMdd-HHmm'
$log = Join-Path $logDir "agy-$stamp.log"
$cliLog = Join-Path $logDir "agy-cli-$stamp"      # agy 自身の詳細な記録（止まった原因を調べる用。daily.py が後ろに「-1.log」などを付ける）

function Write-Log([string]$text) { $text | Out-File -FilePath $log -Append -Encoding utf8 }
function Run-Git([string]$gitArgs) { Write-Log "> git $gitArgs"; Write-Log ((& cmd.exe /c "git $gitArgs 2>&1") -join "`n") }
# 記録をまとめてドライブの 記録/ に置く（PC を開かなくても、止まった原因を Claude が調べられるように。実行せずに終わるときも呼ぶ）
function Share-Log { if ($env:ICHIJI_DRIVE_DIR) { Write-Log ((& cmd.exe /c "python ichiji/escalate.py --share-logs 2>&1") -join "`n") } }

Write-Log "=== 開始 $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') モデル $model ==="

# ドライブの連携フォルダ（ICHIJI_DRIVE_DIR）が未設定なら、既定の場所が実在するときだけ使う（agy と Python に引き継がれる）
$defaultDrive = 'G:\マイドライブ\一次情報コレクター（ichiji）\連携'
if (-not $env:ICHIJI_DRIVE_DIR -and (Test-Path -LiteralPath $defaultDrive -PathType Container)) { $env:ICHIJI_DRIVE_DIR = $defaultDrive }
if ($env:ICHIJI_DRIVE_DIR) { Write-Log "ドライブ: $env:ICHIJI_DRIVE_DIR" } else { Write-Log 'ドライブ: なし（ICHIJI_DRIVE_DIR が未設定で既定の場所も無い。ドライブの更新と連携チェックは行われない）' }

# コミットする人の名前とメールが無いと、判定が終わってもコミットできない（2026-12-19 に発生）
$gitName = (& cmd.exe /c "git config user.name") -join ''
$gitMail = (& cmd.exe /c "git config user.email") -join ''
if (-not $gitName -or -not $gitMail) {
    Write-Log "[停止] git の user.name / user.email が未設定のためコミットできない。リポジトリのフォルダで git config user.name と git config user.email を設定してから再実行すること（ANTIGRAVITY.md §5-B (3) の1）"
    Write-Log "=== 終了 $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') 実行せず ==="
    Share-Log
    exit 1
}

# 前回が途中で止まって収集結果（自動で作り直せるファイル）が残っていたら、git stash に退避してから最新にする
$generated = @('ichiji/data/', 'ichiji/state.json', 'ichiji/latest.json', 'ichiji/digest.md')
$dirty = @(& cmd.exe /c "git status --porcelain" | Where-Object { $_ })
if ($dirty.Count -gt 0) {
    $other = @($dirty | Where-Object { $p = $_.Substring(3); -not ($generated | Where-Object { $p.StartsWith($_) }) })
    if ($other.Count -gt 0) {
        Write-Log "[停止] 収集結果以外の未コミットの変更があるため実行しない。手で確認すること:"
        Write-Log ($other -join "`n")
        Write-Log "=== 終了 $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') 実行せず ==="
        Share-Log
        exit 1
    }
    Run-Git "stash push -m ""agy-daily 自動退避 $stamp"" -- ichiji/data ichiji/state.json ichiji/latest.json ichiji/digest.md"
}
Run-Git "pull --rebase"
if ($LASTEXITCODE -ne 0) { Run-Git "rebase --abort" }  # ぶつかったら元に戻す（衝突の印が入った記事のファイルを、このあとの処理に読ませない）
Run-Git "log -1 --oneline"
$headBefore = (& cmd.exe /c "git rev-parse HEAD") -join ''

Write-Log '--- 本体（ichiji/daily.py） ---'
$body = (& cmd.exe /c "python ichiji/daily.py --agy ""$agy"" --model $model --log ""$cliLog"" 2>&1") -join "`n"
$code = $LASTEXITCODE
Write-Log $body
Write-Log '--- 実行後の状態 ---'
Run-Git "status --short"
Run-Git "log -3 --oneline"
# 試験と、ドライブへの写し（ダイジェスト・検索用データベース）は、見直すものが無い日も必ず行う
Write-Log '> python -m unittest discover -s ichiji'
$testOut = @(& cmd.exe /c "python -m unittest discover -s ichiji -p ""test_*.py"" 2>&1")
$testCode = $LASTEXITCODE
# 試験の途中の表示は多いので、件数と合否の行だけを残す（標準出力とエラー出力の順が入れ替わるため、末尾の数行では拾えない）
Write-Log ((@($testOut | Where-Object { "$_" -match '^(Ran \d+ tests|OK|FAILED)' })) -join "`n")
$exportCode = $null
if ($env:ICHIJI_DRIVE_DIR) {
    Write-Log '> python ichiji/collect.py --export （ドライブ）'
    Write-Log ((& cmd.exe /c "python ichiji/collect.py --export ""$env:ICHIJI_DRIVE_DIR"" 2>&1") -join "`n")
    $exportCode = $LASTEXITCODE
}
# 見直し（規則で分類できなかった記事の判定）が何件残っているか。毎日増えていたら、agy が見直しまで進んでいない
# （コミットが無いだけでは、見直すものが無い日と見分けられない）
$pending = $null
if (((& cmd.exe /c "python ichiji/collect.py --review 2>&1 1>nul") -join "`n") -match '見直し対象 (\d+) 件') { $pending = [int]$Matches[1] }
# 結果の判定（途中で止まっても終了コードが 0 のことがあるため、git の状態で判定する）
# 数えるのはこの PC で作ったコミットだけ（本体の中の pull で届いた GitHub Actions などのコミットは数えない）
$mine = (& cmd.exe /c "git rev-list --count --fixed-strings --committer=""$gitMail"" $headBefore..HEAD") -join ''
$unpushed = (& cmd.exe /c "git rev-list --count @{u}..HEAD 2>nul") -join ''
$leftover = @(& cmd.exe /c "git status --porcelain -- ichiji .agents" | Where-Object { $_ })
if ($unpushed -and $unpushed -ne '0') { $verdict = "コミットあり・未push $unpushed 件" } elseif ($mine -and $mine -ne '0') { $verdict = 'コミット・push 済み' } else { $verdict = 'コミットなし' }
if ($leftover.Count -gt 0) { $verdict += "・未コミットの変更 $($leftover.Count) 件" }
if ($null -eq $pending) { $verdict += '・見直し残り 不明' } elseif ($pending -gt 0) { $verdict += "・見直し残り $pending 件" }
if ($testCode -ne 0) { $verdict += '・試験 不合格' }
if ($null -eq $exportCode) { $verdict += '・ドライブ なし' } elseif ($exportCode -ne 0) { $verdict += '・ドライブ書き出し 失敗' } else { $verdict += '・ドライブ更新 済み' }
# 規制改正の照合（daily.py が最後に行う。設定の無い PC では行われないので、何も付かない）
if ($body -match '(?m)^照合できなかった') { $verdict += '・照合 失敗' } elseif ($body -match '(?m)^前の一覧に無い行: (\d+) 件') { $verdict += "・照合 新しい $($Matches[1]) 件" }
Write-Log "判定: $verdict"
Write-Log "=== 終了 $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') 終了コード $code ==="

# 30日より古い記録は消す（このフォルダの agy-*.log だけ）
Get-ChildItem -Path $logDir -Filter 'agy-*.log' | Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-30) } | Remove-Item
Share-Log
