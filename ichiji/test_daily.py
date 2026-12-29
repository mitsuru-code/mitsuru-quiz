"""毎朝の実行の本体（daily.py）のオフライン試験。agy・git・収集スクリプトは偽物に差し替える。"""
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import daily  # noqa: E402

CONFIG = {"categories": {"policy": {"description": "法律の話"}, "stats": {"description": "統計の話"}},
          "review_rules": ["迷うものはそのまま"],
          "sources": [{"key": "estat", "name": "統計のページ", "type": "html", "default_category": "stats"},
                      {"key": "riken", "name": "研究のページ", "type": "html", "default_category": "science"},
                      {"key": "old", "name": "外したページ", "type": "browser", "default_category": "stats", "enabled": False}]}
A, B, C, D = IDS = [f"caa-{n:016x}" for n in range(4)]
PUBLISH = ["pull --rebase --autostash", "rev-parse", "apply", "test", "add", "commit", "push"]
DENIED = 'jetski: no output produced — a tool required the "command" permission, so it was auto-denied.'


def answer(ids, tail=""):
    return "\n".join(f"{i} policy{tail}" for i in ids)


class DailyTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "ichiji").mkdir()
        self.put("config.json", CONFIG)
        self.put("latest.json", {"sources": {"estat": {"ok": True}}})
        self.waiting, self.done = list(IDS), {}
        self.fail_first, self.tests, self.status, self.impact = [], 0, "", 0
        self.check = "回答あり・未処理 0 件\n集めたい情報: 変更なし"
        self.calls, self.prompts = [], []
        for target, value in (("ROOT", self.root), ("run", self.run_fake)):
            patch = mock.patch.object(daily, target, value)
            patch.start()
            self.addCleanup(patch.stop)

    def put(self, name, data):
        (self.root / "ichiji" / name).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def run_fake(self, *cmd, quiet=False, timeout=None):
        """daily.run の代わり。呼ばれた順番を calls に残す。"""
        out, code = "", 0
        if cmd[1].endswith("match.py"):
            self.calls.append("match")
            self.assertEqual((cmd[2:], timeout), (("--new", "--breakdown", "--unmatched"), 300))
            if self.impact == "timeout":
                raise subprocess.TimeoutExpired(cmd, timeout)
            code = self.impact
        elif cmd[0] == "agy":
            self.prompts.append(cmd[2])
            out = self.agy.pop(0)
        elif "--review" in cmd:
            out = json.dumps([{"id": i, "category": "policy", "title": f"見出し{i[-1]}", "source": "庁", "summary": ""}
                              for i in self.waiting if i not in self.done])
        elif "--check" in cmd:
            out = self.check
        else:
            name = "apply" if "--apply-review" in cmd else "test" if "unittest" in cmd else cmd[1]
            if name != "status":
                self.calls.append(" ".join(cmd[1:]) if name in ("pull", "rebase", "reset") else name)
            if name == "apply":
                self.done.update({d["id"]: d for d in json.loads((self.root / daily.REVIEW).read_text(encoding="utf-8"))})
            elif name == "test":
                code = self.tests
            elif name in self.fail_first:
                self.fail_first.remove(name)
                code = 1
            elif name == "reset":
                self.done = {}
            elif name in ("rev-parse", "status"):
                out = "BASE\n" if name == "rev-parse" else self.status
        return subprocess.CompletedProcess(cmd, code, out, "")

    def go(self, *agy):
        """agy: 呼ばれるたびに返す文章。戻り値は (終了コード, 画面の表示)。"""
        self.agy = list(agy)
        out = io.StringIO()
        with redirect_stdout(out), mock.patch.dict(os.environ, {"ICHIJI_DRIVE_DIR": "x"}):
            code = daily.main(["--agy", "agy", "--model", "m", "--log", str(self.root / "cli")])
        return code, out.getvalue()

    def test_nothing_waiting_does_not_call_agy(self):
        self.waiting = []
        self.assertEqual(self.go()[0], 0)
        self.assertEqual((self.prompts, self.calls), ([], []))

    def test_prompt_has_everything_and_only_exact_answers_are_used(self):
        """依頼文だけで判定でき、答えの形をした行だけを採る（書き写した記事の行・知らない id・無い分類は採らない）。"""
        text = "\n".join([f"{A} | policy | 庁 | 見出し0", f"| {B} | stats | important |", f"3. {C} other important", f"{D} sports",
                          "caa-ffffffffffffffff policy", "これで全部です"])
        code, out = self.go(text, answer([A, D]))
        for word in (f"{A} | policy | 庁 | 見出し0", "stats: 統計の話", "迷うものはそのまま", "4件"):
            self.assertIn(word, self.prompts[0])
        self.assertEqual([i in self.prompts[1] for i in IDS], [True, False, False, True])  # 2回目は、届かなかった分だけを頼む
        self.assertEqual((code, len(self.prompts), self.calls), (0, 2, PUBLISH * 2))
        self.assertEqual({i: (d["category"], d["important"]) for i, d in self.done.items()},
                         {A: ("policy", False), B: ("stats", True), C: ("other", True), D: ("policy", False)})
        self.assertIn("⭐重要と判定: 見出し1", out)
        self.assertNotIn("⭐重要と判定: 見出し2", out)  # 保存から外れるものは重要として知らせない

    def test_asks_again_when_agy_stops_midway(self):
        """途中経過の文章で終わっても、許可の無い操作で打ち切られても、頼み直して届いた判定を反映する。"""
        for bad in ("", "Nothing pending. Now the browser targets.", DENIED):
            with self.subTest(bad=bad):
                self.done, self.calls, self.prompts = {}, [], []
                (self.root / "cli-1.log").write_text("I start\nW permission request: Get-Content x\n", encoding="utf-8")
                code, out = self.go(bad, answer(IDS))
                self.assertEqual((code, len(self.prompts), self.calls), (0, 2, PUBLISH))
                self.assertEqual("Get-Content x" in out, bad == DENIED)  # どの操作で打ち切られたかを記録に残す
                self.assertNotIn("I start", out)

    def test_gives_up_after_three_tries(self):
        code, _ = self.go("", "", "", "")
        self.assertEqual((code, len(self.prompts), self.calls), (0, 3, []))

    def test_long_list_is_split(self):
        with mock.patch.object(daily, "MAX_ARTICLES", 100):  # 1件は約40字
            self.go(answer(IDS[:2]), answer(IDS[2:]))
        self.assertEqual([(A in p, D in p, "2件" in p) for p in self.prompts], [(True, False, True), (False, True, True)])

    def test_push_race_is_redone_on_the_latest(self):
        """GitHub Actions と同時に push したら、自分のコミットだけを取り消して反映し直す。agy には頼み直さない。"""
        self.fail_first = ["push"]
        self.assertEqual(self.go(answer(IDS))[0], 0)
        self.assertEqual((len(self.prompts), self.calls), (1, [*PUBLISH, "reset --keep BASE", *PUBLISH]))

    def test_failed_pull_is_undone_and_retried(self):
        self.fail_first = ["pull"]
        self.assertEqual(self.go(answer(IDS))[0], 0)
        self.assertEqual(self.calls, [PUBLISH[0], "rebase --abort", *PUBLISH])
        self.done, self.calls, self.prompts, self.fail_first = {}, [], [], ["pull"] * 3
        self.assertEqual(self.go(answer(IDS))[0], 1)  # 続けて失敗したら、頼み直さずに終わる
        self.assertEqual((len(self.prompts), self.calls.count("apply")), (1, 0))

    def test_failed_tests_are_not_committed(self):
        self.tests = 1
        self.assertEqual(self.go(answer(IDS))[0], 1)
        self.assertEqual((len(self.prompts), self.calls), (1, PUBLISH[:4]))

    def test_changes_made_by_agy_itself_are_put_aside(self):
        """頼んでいない反映を agy が済ませていても、コミットされないまま「見直し済み」に見えることが無いようにする。"""
        self.status = " M ichiji/data/policy.json"
        self.go("反映しました", answer(IDS))
        self.assertEqual(self.calls, ["stash", "stash", *PUBLISH])

    def test_result_without_changes_is_asked_again(self):
        self.fail_first = ["commit"]
        with mock.patch.object(self, "waiting", IDS[:1]):
            code, _ = self.go(answer([A]))
        self.assertEqual((code, self.calls), (0, PUBLISH[:-1]))

    def test_other_work_is_asked_only_when_needed(self):
        self.waiting = []
        self.put("latest.json", {"sources": {"estat": {"ok": False}, "riken": {"ok": False}}})
        self.check = "回答あり・未処理 0 件\nClaude からの指示・未処理 2 件"
        self.go("済み")
        self.assertIn("ichiji-escalate", self.prompts[0])
        self.assertIn("対象: 統計のページ）", self.prompts[0])  # 科学のページと、外した情報源は補わない
        self.put("latest.json", {"sources": {}})
        for check in ("回答あり・未処理 0 件\n回答待ち 3 件\n集めたい情報: 変更なし", "[error] アクセスできません"):
            self.prompts, self.check = [], check
            self.go()
            self.assertEqual(self.prompts, [])
        self.check = "集めたい情報: 更新あり・未反映  x"
        self.go("済み")
        self.assertEqual(len(self.prompts), 1)

    def test_impact_check_runs_last_and_never_changes_the_result(self):
        """規制改正の照合: 設定のある PC だけで、見直しのあとに行う。照合の失敗は記録に残し、見直しの結果（終了コード）は変えない。"""
        self.go(answer(IDS))
        self.assertNotIn("match", self.calls)
        (self.root / "ichiji/impact").mkdir()
        self.put("impact/local.json", {})
        for self.impact, bad in ((0, False), (1, True), ("timeout", True)):
            with self.subTest(impact=self.impact):
                self.done, self.calls, self.prompts = {}, [], []
                code, out = self.go(answer(IDS))
                self.assertEqual((code, self.calls), (0, [*PUBLISH, "match"]))
                self.assertEqual("\n照合できなかった" in out, bad)
        self.done, self.calls, self.prompts, self.tests, self.impact = {}, [], [], 1, 0
        self.assertEqual((self.go(answer(IDS))[0], self.calls[-1]), (1, "match"))   # 見直しが途中で止まった日も、照合は行う
        with mock.patch.object(daily, "waiting", side_effect=SystemExit("[error] 一覧を作れない")):
            self.calls = []
            with self.assertRaises(SystemExit):
                self.go()
            self.assertEqual(self.calls, ["match"])


if __name__ == "__main__":
    unittest.main()
