"""
Antigravity（メイン）と Claude（サブ）が Google ドライブ経由でやり取りするための相談スクリプト。

Antigravity のエージェントが ichiji の作業で行き詰まったら、状況（問題・試したこと・エラー）と ichiji の現在の
状態（直近の実行結果・失敗した情報源・試験結果・設定・関連ファイル）を1つの Markdown（依頼）にまとめ、
ドライブの連携フォルダに置く。Claude はそれを読んで回答をドライブに書き戻し、Antigravity が取り込んで直す。

  連携フォルダ（環境変数 ICHIJI_DRIVE_DIR。パソコン版 Google ドライブの同期フォルダ）
    依頼/  escalation-日時.md          Antigravity → Claude（相談）
    回答/  escalation-日時-answer.md   Claude → Antigravity（相談への回答）
    指示/  task-日時.md                Claude → Antigravity（作業の依頼。情報源の追加など）
    結果/  <ID>-result.md              Antigravity → Claude（相談・指示をどう処理したか）
    ダイジェスト/ 一次情報ダイジェスト.md  Antigravity → Claude（collect.py が更新のたびに置く）
    設定/  集めたい情報.md             人・Claude → Antigravity（いつでも書き換え可。変わったら config.json に反映）
    記録/  毎朝の実行.md               Antigravity → Claude（毎朝の実行の判定の一覧と、直近の記録。agy-daily.ps1 が置く）

  python ichiji/escalate.py --problem "統計局のページで新着欄が見つからない" \
      --tried "トップページを開いた / how の欄名で探した" --log ichiji/inbox/error.log --file ichiji/config.json
  python ichiji/escalate.py --check                      # 回答が届いた依頼・回答待ちの依頼を一覧
  python ichiji/escalate.py --share-logs                 # 毎朝の実行の記録をまとめて 記録/ に置く
  python ichiji/escalate.py --result escalation-20261205-120000 --status 解決 --note "URLを差し替えて合格"
  python ichiji/escalate.py --problem "..." --send       # 急ぎ: Claude Opus 5.5 に API で直接送る
  python ichiji/escalate.py --problem "..." --send --model claude-fable-5-2   # 設計判断が要るときだけ

作業ファイルは ichiji/inbox/（git の対象外）にも置く。APIキーやトークンらしき文字列は伏せ字にしてから書き出す。
"""
import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

BASE = Path(__file__).resolve().parent
ROOT = BASE.parent
INBOX = BASE / "inbox"
JST = timezone(timedelta(hours=9))

DEFAULT_MODEL = "claude-opus-5-5"     # 相談の既定。設計判断が要るときだけ claude-fable-5-2
ALLOWED_MODELS = ("claude-opus-5-5", "claude-fable-5-2")
MAX_FILE_CHARS = 40_000               # 添付1ファイルの上限（超えたら末尾を残して切る）
MAX_LOG_LINES = 200
DRIVE_ROOT_NAME = "一次情報コレクター（ichiji）"
SUBDIRS = {"request": "依頼", "answer": "回答", "task": "指示", "result": "結果", "settings": "設定", "log": "記録"}
ID_RE = r"(escalation|task|settings)-\d{8}-\d{6}"
SETTINGS_NAME = "集めたい情報.md"
APPLIED_NAME = ".反映済み"   # 最後に反映した「集めたい情報.md」のSHA-256
RUNS_NAME = "毎朝の実行.md"
RUNS_FULL = 5                # 全文を載せる回数（新しい順）。判定の一覧は残っている記録すべて

SECRET_PATTERNS = [
    re.compile(r"sk-ant-[A-Za-z0-9_\-]{10,}"),
    re.compile(r"AIza[0-9A-Za-z_\-]{30,}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"(?i)[A-Za-z0-9_\-]*(api[_-]?key|token|secret|password|authorization)\s*[:=]\s*[\"']?[^\s\"']{8,}"),
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-]{16,}"),
]

INSTRUCTIONS = """\
あなたは、Python製の一次情報コレクター「ichiji」の保守を手伝うシニアエンジニアです。
普段は Google Antigravity のエージェント（Antigravity CLI・アプリ）が運用していますが、下の問題で行き詰まったため相談します。

## ichiji の前提
- 政府機関・企業の発表元・適時開示から一次情報を集め、7分類（policy/product/corporate/stats/safety/trend/science）に振り分けて
  ichiji/data/ に蓄積する。RSSは GitHub Actions が毎時取得、RSSの無いサイトは Antigravity がブラウザで集めて
  `collect.py --import` で取り込む。規則で分類できない記事は `--review` / `--apply-review` でエージェントが判定する
- collect.py は標準ライブラリのみ（LLM判定の任意機能だけ anthropic / google-genai を使う）
- ニュースサイト等の二次情報、Tavily などの外部検索APIは使わない方針
- リポジトリは公開。取引先名などの実データは書かない

## お願い
次の形式で、日本語で答えてください。Antigravity のエージェントがそのまま実行できる粒度にしてください。
1. 結論（1〜2行）
2. 原因（根拠となる資料の箇所を示す。推測なら推測と書く）
3. 修正手順（番号付き。ファイルを直す場合は変更箇所を差分で。実行するコマンドはそのまま書く）
4. 確認方法（何を実行し、どうなれば直ったと言えるか）
5. 資料が足りず判断できない点（あれば、追加で集めるべき情報）
"""


def rel(path):
    try:
        return path.relative_to(ROOT)
    except ValueError:
        return path


def mask(text):
    for pat in SECRET_PATTERNS:
        text = pat.sub("［伏せ字］", text)
    return text


def sh(cmd, timeout=120):
    try:
        r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=timeout)
        return (r.stdout + r.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"（実行できず: {e}）"


def tail(text, limit_chars):
    if len(text) <= limit_chars:
        return text
    return "…（前半を省略）…\n" + text[-limit_chars:]


def fence(body, lang=""):
    tick = "````" if "```" in body else "```"
    return f"{tick}{lang}\n{body}\n{tick}"


def latest_summary():
    path = BASE / "latest.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "（latest.json がまだありません）"
    lines = [f"- 取得日時: {data.get('fetched_at')}", f"- 今回の新着: {data.get('new_counts')}"]
    failed = {k: v for k, v in data.get("sources", {}).items() if not v.get("ok")}
    if failed:
        lines.append("- 失敗した情報源:")
        lines += [f"  - {v.get('name')}（{k}）: {v.get('error')}" for k, v in failed.items()]
    else:
        lines.append("- 失敗した情報源: なし")
    return "\n".join(lines)


def build(args, now, stem="escalation"):
    parts = [
        f"# ichiji 相談資料（{now.strftime('%Y-%m-%d %H:%M')} JST）",
        "",
        f"- 依頼ID: `{stem}`",
        f"- 回答の置き場所: Google ドライブ「{DRIVE_ROOT_NAME}/連携/回答/」に、ファイル名 `{stem}-answer.md` で保存。"
        "Markdown のまま（Google ドキュメントに変換しない）。チャットで答える場合は、回答全文を Antigravity に貼り戻してもらう",
        "",
        INSTRUCTIONS,
        "---",
        "",
        "## 問題",
        "",
        args.problem.strip(),
        "",
        "## 試したこと",
        "",
        (args.tried or "（記載なし）").strip(),
        "",
    ]
    if args.expected:
        parts += ["## 期待している動き", "", args.expected.strip(), ""]

    if args.log:
        try:
            log = Path(args.log).read_text(encoding="utf-8", errors="replace").splitlines()
            parts += [f"## エラー・ログ（{args.log} の末尾{min(len(log), MAX_LOG_LINES)}行）", "",
                      fence("\n".join(log[-MAX_LOG_LINES:])), ""]
        except OSError as e:
            parts += ["## エラー・ログ", "", f"（{args.log} を読めず: {e}）", ""]

    parts += ["## 現在の状態（自動収集）", "", "### 直近の実行結果（ichiji/latest.json）", "", latest_summary(), ""]
    if not args.no_tests:
        result = sh([sys.executable, "-m", "unittest", "ichiji/test_collect.py"], timeout=300)
        verdict = "合格" if re.search(r"^OK", result, re.M) else "不合格あり"
        parts += [f"### 試験（python -m unittest ichiji/test_collect.py）: {verdict}", "",
                  fence(tail(result, 6000)), ""]
    parts += [
        "### git", "",
        fence("\n".join([
            "$ git rev-parse --short HEAD", sh(["git", "rev-parse", "--short", "HEAD"]),
            "$ git status --short -- ichiji .agents", sh(["git", "status", "--short", "--", "ichiji", ".agents"]) or "（変更なし）",
            "$ git log --oneline -8 -- ichiji .agents", sh(["git", "log", "--oneline", "-8", "--", "ichiji", ".agents"]),
        ])),
        "",
        "### 実行環境", "",
        f"- Python {platform.python_version()} / {platform.system()} {platform.release()}",
        "",
    ]

    files = ["ichiji/config.json"] + [f for f in (args.file or []) if f != "ichiji/config.json"]
    parts += ["## 関連ファイル", ""]
    for f in files:
        p = (ROOT / f) if not Path(f).is_absolute() else Path(f)
        try:
            body = p.read_text(encoding="utf-8", errors="replace")
        except OSError as e:
            parts += [f"### {f}", "", f"（読めず: {e}）", ""]
            continue
        lang = {".py": "python", ".json": "json", ".md": "markdown", ".yml": "yaml", ".yaml": "yaml"}.get(p.suffix, "")
        parts += [f"### {f}", "", fence(tail(body, MAX_FILE_CHARS), lang), ""]
    return mask("\n".join(parts))


def send(doc, model):
    """Claude の上位モデルに相談資料を送り、回答の本文を返す。"""
    try:
        import anthropic
    except ImportError:
        raise SystemExit("[error] anthropic パッケージがありません（pip install anthropic）")
    client = anthropic.Anthropic()
    try:
        resp = client.beta.messages.create(
            model=model,
            max_tokens=16000,
            output_config={"effort": "high"},
            # 安全側の判定で断られたときは、APIが自動で別モデルに引き継ぐ
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            messages=[{"role": "user", "content": doc}],
        )
    except anthropic.AuthenticationError:
        raise SystemExit("[error] ANTHROPIC_API_KEY が無効です")
    except anthropic.RateLimitError:
        raise SystemExit("[error] 利用上限に達しました。時間をおいて再実行してください")
    except anthropic.APIStatusError as e:
        raise SystemExit(f"[error] 送信に失敗しました（HTTP {e.status_code}）")
    except anthropic.APIConnectionError:
        raise SystemExit("[error] Anthropic API に接続できません")
    if resp.stop_reason == "refusal":
        raise SystemExit("[error] 回答を断られました。資料を見直して、人が claude.ai に貼って相談してください")
    text = "\n".join(b.text for b in resp.content if getattr(b, "type", "") == "text").strip()
    if resp.stop_reason == "max_tokens":
        text += "\n\n（回答が長さの上限で途中終了しています）"
    return text, getattr(resp, "model", model)


def drive_dir():
    target = os.environ.get("ICHIJI_DRIVE_DIR", "").strip()
    return Path(target).expanduser() if target else None


def copy_to_drive(path, kind="request"):
    """ICHIJI_DRIVE_DIR（連携フォルダ）が設定されていれば、依頼/回答/結果 の該当フォルダに写しを置く。
    失敗しても本体は止めない。"""
    base = drive_dir()
    if base is None:
        return None
    try:
        dest_dir = base / SUBDIRS[kind]
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / path.name
        shutil.copy2(path, dest)
        print(f"Google ドライブにも保存: {dest}")
        return dest
    except OSError as e:
        print(f"[warn] Google ドライブへの保存に失敗: {e}", file=sys.stderr)
        return None


def check():
    """連携フォルダを見て、回答が届いた依頼（未処理）・回答待ちの依頼・未処理の指示を一覧にする。"""
    base = drive_dir()
    if base is None:
        print("[error] ICHIJI_DRIVE_DIR（Google ドライブの連携フォルダ）が設定されていません", file=sys.stderr)
        return 1
    if not base.is_dir():
        # サンドボックス内などで見えないときに「0件」と誤報しない（エージェントが権限を切り替えて再実行できるように）
        print(f"[error] ICHIJI_DRIVE_DIR にアクセスできません: {base}", file=sys.stderr)
        return 1
    req_dir, ans_dir, res_dir = (base / SUBDIRS[k] for k in ("request", "answer", "result"))
    stems = sorted(p.stem for p in req_dir.glob("escalation-*.md")) if req_dir.exists() else []
    answered, waiting = [], []
    for stem in stems:
        if (res_dir / f"{stem}-result.md").exists():
            continue  # 処理済み
        ans = ans_dir / f"{stem}-answer.md"
        (answered if ans.exists() else waiting).append((stem, ans))
    print(f"回答あり・未処理 {len(answered)} 件")
    for stem, ans in answered:
        print(f"  {stem}  回答: {ans}")
    print(f"回答待ち {len(waiting)} 件")
    for stem, _ in waiting:
        print(f"  {stem}")
    task_dir = base / SUBDIRS["task"]
    tasks = [p for p in sorted(task_dir.glob("task-*.md")) if re.fullmatch(ID_RE, p.stem)] if task_dir.exists() else []
    todo = [p for p in tasks if not (res_dir / f"{p.stem}-result.md").exists()]
    print(f"Claude からの指示・未処理 {len(todo)} 件")
    for p in todo:
        print(f"  {p.stem}  指示: {p}")
    state, path = settings_state(base)
    if state == "none":
        print("集めたい情報: ファイルなし（設定/集めたい情報.md を置くといつでも設定を変えられる）")
    elif state == "changed":
        print(f"集めたい情報: 更新あり・未反映  {path}")
    else:
        print("集めたい情報: 変更なし")
    return 0


def settings_state(base):
    """設定/集めたい情報.md が前回反映した後に書き換えられたかを返す: none / changed / same"""
    import hashlib
    path = base / SUBDIRS["settings"] / SETTINGS_NAME
    if not path.exists():
        return "none", path
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    applied = path.with_name(APPLIED_NAME)
    if applied.exists() and applied.read_text(encoding="utf-8").strip() == digest:
        return "same", path
    return "changed", path


def mark_settings_applied():
    """集めたい情報.md を反映し終えたことを記録する（次回の --check で「変更なし」になる）。"""
    import hashlib
    base = drive_dir()
    if base is None:
        print("[error] ICHIJI_DRIVE_DIR が設定されていません", file=sys.stderr)
        return 1
    path = base / SUBDIRS["settings"] / SETTINGS_NAME
    if not path.exists():
        print(f"[error] {path} がありません", file=sys.stderr)
        return 1
    path.with_name(APPLIED_NAME).write_text(hashlib.sha256(path.read_bytes()).hexdigest() + "\n", encoding="utf-8")
    print("集めたい情報: 反映済みとして記録")
    return 0


def write_result(stem, status, note, now):
    """回答を取り込んだ結果を 結果/ に書く（Claude が追跡できるように）。"""
    if not re.fullmatch(ID_RE, stem or ""):
        print("[error] IDの形式が違います（例: escalation-20261205-120000 / task-… / settings-…）", file=sys.stderr)
        return 1
    INBOX.mkdir(exist_ok=True)
    path = INBOX / f"{stem}-result.md"
    body = (f"# 結果: {stem}\n\n- 日時: {now.strftime('%Y-%m-%d %H:%M')} JST\n- 状態: {status}\n\n"
            f"## 行ったことと確認結果\n\n{(note or '（記載なし）').strip()}\n")
    path.write_text(mask(body), encoding="utf-8")
    print(f"結果を記録: {rel(path)}")
    copy_to_drive(path, "result")
    return 0


def run_verdict(text):
    """1回分の記録から、結果を表す行を1つ選ぶ。"""
    for pattern in (r"^判定: (.+)$", r"^(\[停止\].+)$"):
        found = re.findall(pattern, text, re.M)
        if found:
            return found[-1].strip()
    return "途中で終わっている（判定の行が無い）"


def share_logs():
    """毎朝の実行（agy-daily.ps1）の記録を1つにまとめ、連携フォルダの 記録/ に置く。毎回書き直すのでファイルは増えない。
    agy 自身の詳細な記録（agy-cli-*.log）は載せない。"""
    logs = sorted((INBOX / "logs").glob("agy-[0-9]*.log"), reverse=True)
    if not logs:
        print("[error] 毎朝の実行の記録がありません（ichiji/inbox/logs/agy-日時.log）", file=sys.stderr)
        return 1
    texts = [(p.stem[4:], p.read_text(encoding="utf-8-sig", errors="replace").replace("\r\n", "\n").strip()) for p in logs]
    lines = ["# 毎朝の実行の記録", "", "agy-daily.ps1 が実行のたびに書き直す。新しい順。", "", "## 判定の一覧", ""]
    lines += [f"- {stamp}: {run_verdict(t)}" for stamp, t in texts]
    for stamp, t in texts[:RUNS_FULL]:
        lines += ["", f"## {stamp} の全文", "", "~~~", t, "~~~"]
    path = INBOX / RUNS_NAME
    path.write_text(mask("\n".join(lines)) + "\n", encoding="utf-8")
    print(f"記録をまとめた: {rel(path)}（{len(texts)} 回分）")
    if drive_dir() is None:
        print("[warn] ICHIJI_DRIVE_DIR が未設定のため、ドライブには置いていない", file=sys.stderr)
    return 0 if copy_to_drive(path, "log") else 1


def main(argv=None):
    p = argparse.ArgumentParser(description="Antigravity と Claude の相談連携（Google ドライブ経由）")
    p.add_argument("--problem", help="何が起きているか（1〜3行）。依頼を作るときに必須")
    p.add_argument("--tried", help="試したこととその結果")
    p.add_argument("--expected", help="期待している動き")
    p.add_argument("--log", help="エラー出力を保存したファイル")
    p.add_argument("--file", action="append", help="添付する関連ファイル（複数可）。config.json は常に添付")
    p.add_argument("--no-tests", action="store_true", help="試験を実行しない")
    p.add_argument("--send", action="store_true", help="Claude API に直接送って回答を保存（ANTHROPIC_API_KEY が必要・有料）")
    p.add_argument("--model", default=DEFAULT_MODEL, choices=ALLOWED_MODELS)
    p.add_argument("--check", action="store_true", help="連携フォルダの回答状況を一覧")
    p.add_argument("--result", metavar="ID", help="相談の回答・Claude からの指示をどう処理したかを記録する")
    p.add_argument("--status", choices=["解決", "未解決", "一部解決"], default="解決")
    p.add_argument("--note", help="--result と一緒に: 行ったことと確認結果")
    p.add_argument("--settings-applied", action="store_true", help="設定/集めたい情報.md を反映済みとして記録")
    p.add_argument("--share-logs", action="store_true", help="毎朝の実行の記録をまとめ、連携フォルダの 記録/ に置く")
    args = p.parse_args(argv)

    now = datetime.now(JST)
    if args.check:
        return check()
    if args.settings_applied:
        return mark_settings_applied()
    if args.share_logs:
        return share_logs()
    if args.result:
        return write_result(args.result, args.status, args.note, now)
    if not args.problem:
        p.error("--problem が必要です（または --check / --result）")

    INBOX.mkdir(exist_ok=True)
    stem = f"escalation-{now.strftime('%Y%m%d-%H%M%S')}"
    doc = build(args, now, stem)
    doc_path = INBOX / f"{stem}.md"
    doc_path.write_text(doc + "\n", encoding="utf-8")
    print(f"相談資料（依頼）を作成: {rel(doc_path)}（{len(doc):,}文字）")
    in_drive = copy_to_drive(doc_path, "request")

    if not args.send:
        if in_drive:
            print("→ Claude に「ichiji の連携フォルダの未回答の依頼に答えて」と頼んでください。回答は --check で確認")
        else:
            print("→ この内容を claude.ai または Claude Code に貼って相談してください（ICHIJI_DRIVE_DIR を設定するとドライブ経由になります）")
        return 0
    answer, served = send(doc, args.model)
    ans_path = INBOX / f"{stem}-answer.md"
    ans_path.write_text(f"# 回答（{served}、{now.strftime('%Y-%m-%d %H:%M')} JST）\n\n{answer}\n", encoding="utf-8")
    print(f"回答を保存: {rel(ans_path)}（回答したモデル: {served}）")
    copy_to_drive(ans_path, "answer")
    print()
    print(answer)
    return 0


if __name__ == "__main__":
    sys.exit(main())
