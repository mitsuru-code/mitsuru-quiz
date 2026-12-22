"""相談資料づくり（escalate.py）の試験。python -m unittest ichiji/test_escalate.py"""
import os
import sys
import tempfile
import types
import unittest
from argparse import Namespace
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import escalate  # noqa: E402


_SAVED_DRIVE = None


def setUpModule():
    """PC で ICHIJI_DRIVE_DIR が設定されたまま試験を流しても、本物のドライブに書き込まないように外しておく。"""
    global _SAVED_DRIVE
    _SAVED_DRIVE = os.environ.pop("ICHIJI_DRIVE_DIR", None)


def tearDownModule():
    if _SAVED_DRIVE is not None:
        os.environ["ICHIJI_DRIVE_DIR"] = _SAVED_DRIVE

NOW = datetime(2026, 12, 5, 12, 0, tzinfo=escalate.JST)


def args(**kw):
    base = {"problem": "統計局の新着欄が見つからない", "tried": "トップページを開いた", "expected": None,
            "log": None, "file": None, "no_tests": True}
    base.update(kw)
    return Namespace(**base)


class EscalateTest(unittest.TestCase):
    def test_mask_secrets(self):
        text = ("key sk-ant-api03-abcdefghijklmnopqrstuvwxyz AIzaSyA1234567890abcdefghijklmnopqrstu "
                "ghp_abcdefghijklmnopqrstuvwxyz0123 GEMINI_API_KEY=abcd1234efgh Authorization: Bearer abcdefghijklmnopqrstuv")
        out = escalate.mask(text)
        for s in ("sk-ant-api03", "AIzaSy", "ghp_", "abcd1234efgh", "abcdefghijklmnopqrstuv"):
            self.assertNotIn(s, out)
        self.assertIn("［伏せ字］", out)

    def test_build_contains_problem_state_and_files(self):
        with tempfile.TemporaryDirectory() as d:
            log = Path(d) / "err.log"
            log.write_text("\n".join(f"line{i}" for i in range(300)) + "\nTOKEN=supersecretvalue123", encoding="utf-8")
            doc = escalate.build(args(log=str(log), file=["ichiji/collect.py"]), NOW)
        self.assertIn("統計局の新着欄が見つからない", doc)
        self.assertIn("トップページを開いた", doc)
        self.assertIn("## お願い", doc)                 # 回答形式の指示
        self.assertIn("### ichiji/config.json", doc)    # 設定は常に添付
        self.assertIn("### ichiji/collect.py", doc)
        self.assertNotIn("line0\n", doc)                # ログは末尾200行だけ
        self.assertIn("line299", doc)
        self.assertNotIn("supersecretvalue123", doc)    # 伏せ字

    def test_send_uses_top_model_with_fallback(self):
        sent = {}

        class Beta:
            class messages:
                @staticmethod
                def create(**kw):
                    sent.update(kw)
                    return types.SimpleNamespace(stop_reason="end_turn", model=kw["model"],
                                                 content=[types.SimpleNamespace(type="text", text="1. 結論: URLが変わった")])

        fake = types.ModuleType("anthropic")
        fake.Anthropic = lambda: types.SimpleNamespace(beta=Beta())
        for name in ("AuthenticationError", "RateLimitError", "APIStatusError", "APIConnectionError"):
            setattr(fake, name, type(name, (Exception,), {}))
        sys.modules["anthropic"] = fake
        try:
            text, served = escalate.send("資料", "claude-opus-5-5")
        finally:
            del sys.modules["anthropic"]
        self.assertEqual(sent["model"], "claude-opus-5-5")
        self.assertEqual(sent["fallbacks"], "default")
        self.assertIn("server-side-fallback-2026-07-01", sent["betas"])
        self.assertNotIn("thinking", sent)  # Opus 5.5 は thinking 指定不可（常時オン）
        self.assertEqual(text, "1. 結論: URLが変わった")

    def test_drive_roundtrip(self):
        """依頼→（Claudeが回答を置く）→ --check で検出 → --result で処理済み、の一巡。"""
        import io
        import os
        from contextlib import redirect_stdout
        with tempfile.TemporaryDirectory() as d:
            drive = Path(d) / "連携"
            src = Path(d) / "escalation-20261205-120000.md"
            src.write_text("資料", encoding="utf-8")
            self.assertIsNone(escalate.copy_to_drive(src))  # 未設定なら何もしない
            os.environ["ICHIJI_DRIVE_DIR"] = str(drive)
            try:
                dest = escalate.copy_to_drive(src, "request")
                self.assertEqual(dest, drive / "依頼" / src.name)
                buf = io.StringIO()
                with redirect_stdout(buf):
                    escalate.check()
                self.assertIn("回答待ち 1 件", buf.getvalue())
                (drive / "回答").mkdir()
                (drive / "回答" / "escalation-20261205-120000-answer.md").write_text("1. 結論", encoding="utf-8")
                buf = io.StringIO()
                with redirect_stdout(buf):
                    escalate.check()
                self.assertIn("回答あり・未処理 1 件", buf.getvalue())
                orig_inbox = escalate.INBOX
                escalate.INBOX = Path(d) / "inbox"
                try:
                    self.assertEqual(escalate.write_result("escalation-20261205-120000", "解決", "合格", NOW), 0)
                    self.assertEqual(escalate.write_result("bad-id", "解決", "", NOW), 1)
                finally:
                    escalate.INBOX = orig_inbox
                self.assertTrue((drive / "結果" / "escalation-20261205-120000-result.md").exists())
                buf = io.StringIO()
                with redirect_stdout(buf):
                    escalate.check()
                self.assertIn("回答あり・未処理 0 件", buf.getvalue())
                self.assertIn("回答待ち 0 件", buf.getvalue())
                # Claude からの指示
                (drive / "指示").mkdir()
                (drive / "指示" / "task-20261206-090000.md").write_text("情報源を追加", encoding="utf-8")
                (drive / "指示" / "メモ.md").write_text("無関係", encoding="utf-8")
                buf = io.StringIO()
                with redirect_stdout(buf):
                    escalate.check()
                self.assertIn("Claude からの指示・未処理 1 件", buf.getvalue())
                escalate.INBOX = Path(d) / "inbox"
                try:
                    escalate.write_result("task-20261206-090000", "解決", "追加して試験合格", NOW)
                finally:
                    escalate.INBOX = orig_inbox
                buf = io.StringIO()
                with redirect_stdout(buf):
                    escalate.check()
                self.assertIn("Claude からの指示・未処理 0 件", buf.getvalue())
                self.assertIn("集めたい情報: ファイルなし", buf.getvalue())
                # 集めたい情報の書き換え → 未反映 → 反映済み → また書き換え
                (drive / "設定").mkdir()
                settings = drive / "設定" / "集めたい情報.md"
                settings.write_text("## 注目キーワード\n- 冷凍麺\n", encoding="utf-8")
                self.assertEqual(escalate.settings_state(drive)[0], "changed")
                self.assertEqual(escalate.mark_settings_applied(), 0)
                self.assertEqual(escalate.settings_state(drive)[0], "same")
                settings.write_text("## 注目キーワード\n- 冷凍麺\n- 中華麺\n", encoding="utf-8")
                self.assertEqual(escalate.settings_state(drive)[0], "changed")
            finally:
                del os.environ["ICHIJI_DRIVE_DIR"]

    def test_check_fails_when_drive_is_not_reachable(self):
        """ICHIJI_DRIVE_DIR が指す場所が見えないときは「0件」と誤報せず 1 を返す（サンドボックス内の空振り対策）。"""
        import io
        from contextlib import redirect_stderr
        with tempfile.TemporaryDirectory() as d:
            os.environ["ICHIJI_DRIVE_DIR"] = str(Path(d) / "無い")
            try:
                buf = io.StringIO()
                with redirect_stderr(buf):
                    self.assertEqual(escalate.check(), 1)
                self.assertIn("アクセスできません", buf.getvalue())
            finally:
                del os.environ["ICHIJI_DRIVE_DIR"]

    def test_share_logs_lists_verdicts_and_recent_logs(self):
        """毎朝の記録: 判定の一覧（止まった日・途中で終わった日も分かる）と直近の全文を1つにまとめ、記録/ に置く。"""
        import io
        from contextlib import redirect_stderr, redirect_stdout
        orig = escalate.INBOX
        with tempfile.TemporaryDirectory() as d:
            escalate.INBOX = Path(d) / "inbox"
            logs = escalate.INBOX / "logs"
            logs.mkdir(parents=True)
            os.environ["ICHIJI_DRIVE_DIR"] = str(Path(d) / "連携")
            try:
                with redirect_stderr(io.StringIO()):
                    self.assertEqual(escalate.main(["--share-logs"]), 1)  # 記録が無い
                for n in range(1, 8):
                    (logs / f"agy-2026120{n}-0713.log").write_bytes(  # PowerShell 5.1 と同じ BOM・CRLF
                        f"=== 開始 {n}日 ===\r\n判定: コミットなし・見直し残り {n} 件\r\n".encode("utf-8-sig"))
                (logs / "agy-20261208-0713.log").write_text("[停止] 未コミットの変更がある\nGEMINI_API_KEY=abcd1234efgh\n", encoding="utf-8")
                (logs / "agy-20261209-0713.log").write_text("=== 開始 9日 ===\n", encoding="utf-8")
                (logs / "agy-cli-20261209-0713.log").write_text("agy 自身の詳細", encoding="utf-8")
                with redirect_stdout(io.StringIO()):
                    self.assertEqual(escalate.main(["--share-logs"]), 0)
                text = (Path(d) / "連携" / "記録" / "毎朝の実行.md").read_text(encoding="utf-8")
            finally:
                del os.environ["ICHIJI_DRIVE_DIR"]
                escalate.INBOX = orig
        self.assertIn("- 20261209-0713: 途中で終わっている", text)
        self.assertIn("- 20261208-0713: [停止] 未コミットの変更がある", text)
        self.assertIn("- 20261201-0713: コミットなし・見直し残り 1 件", text)
        self.assertLess(text.index("- 20261209"), text.index("- 20261201"))    # 新しい順
        self.assertIn("=== 開始 5日 ===", text)
        self.assertNotIn("=== 開始 4日 ===", text)                             # 全文は直近5回分だけ
        self.assertNotIn("abcd1234efgh", text)                                 # 伏せ字
        self.assertNotIn("agy 自身の詳細", text)

    def test_request_tells_claude_where_to_answer(self):
        doc = escalate.build(args(), NOW, "escalation-20261205-120000")
        self.assertIn("escalation-20261205-120000-answer.md", doc)
        self.assertIn("連携/回答/", doc)

if __name__ == "__main__":
    unittest.main()
