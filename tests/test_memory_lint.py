import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import date, timedelta
from html.parser import HTMLParser
from pathlib import Path

import memory_lint as lint


ROOT = Path(__file__).resolve().parents[1]
TODAY = date(2026, 4, 1)
MARKER = "verified: 2026-04-01\n"


class Scripts(HTMLParser):
    def __init__(self):
        super().__init__()
        self.current = None
        self.scripts = {}

    def handle_starttag(self, tag, attrs):
        if tag == "script":
            self.current = dict(attrs)["id"]
            self.scripts[self.current] = ""

    def handle_data(self, data):
        if self.current:
            self.scripts[self.current] += data

    def handle_endtag(self, tag):
        if tag == "script":
            self.current = None


def page_scripts():
    parser = Scripts()
    parser.feed((ROOT / "docs/index.html").read_text(encoding="utf-8"))
    return parser.scripts


class MemoryLintTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "project"
        self.root.mkdir()

    def put(self, name, content):
        path = self.root / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
        return path

    def scan(self, path=None, **options):
        return lint.scan(path or self.root, lint.Options(today=TODAY, **options))

    def issues(self, rule, path=None, **options):
        return [f for f in self.scan(path, **options)["findings"] if f["rule_id"] == rule]

    def cli(self, *args):
        return subprocess.run([sys.executable, str(ROOT / "memory_lint.py"), *map(str, args)],
                              cwd=self.root, capture_output=True, text=True, encoding="utf-8",
                              env={**os.environ, "PYTHONIOENCODING": "utf-8"}, check=False)

    def test_clean_tree_scores_100(self):
        self.put("AGENTS.md", MARKER + "# Editorial policy\nRead [preferences](memory/preferences.md).\n")
        self.put("memory/preferences.md", "核对日期：2026-04-01\n## 配色偏好\n优先使用绿色。\n")
        report = self.scan()
        self.assertEqual((report["files_scanned"], report["score"], report["findings"]), (2, 100, []))
        self.assertEqual(self.cli(".", "--today", TODAY).returncode, 0)

    def test_smart_scope_and_project_doc_exemptions(self):
        selected = ["CLAUDE.md", "AGENTS.md", "GEMINI.md", ".cursorrules", ".windsurfrules",
                    ".github/copilot-instructions.md", "a/note.mdc", "memory/fact.md",
                    "memories/fact.txt", "nested/rules/policy.txt", ".claude/rule.md",
                    ".cursor/guide.md", ".agents/deep/rule.md"]
        for name in selected:
            self.put(name, "Keep a source for every fact.")
        self.put("specs/dated.md", "Checked manually · reviewed: 2020-01-01")
        self.put("guides/examples.md", "`verified: 2020-01-01`")
        for name in ["README.md", "CONTRIBUTING.md", "LICENSE", "notes/free.md", "notes/free.txt"]:
            self.put(name, "Ordinary documentation.")
        issues = self.issues("MH005")
        self.assertEqual({i["file"] for i in issues}, set(selected + ["specs/dated.md"]))
        for name in ["README.md", "CONTRIBUTING.md", "LICENSE"]:
            self.assertFalse(self.issues("MH005", self.root / name))
        all_docs = self.issues("MH005", all_md=True)
        self.assertEqual({i["file"] for i in all_docs} - {i["file"] for i in issues},
                         {"guides/examples.md", "README.md", "CONTRIBUTING.md", "LICENSE", "notes/free.md"})
        self.assertEqual(len(self.issues("MH005", self.root / "notes/free.md")), 1)

    def test_scan_memory_dir_as_root_and_no_matches(self):
        self.put("guide.md", "# Implementation")
        self.assertIsNone(self.scan()["score"])
        self.put("memory/guide.md", "# Decision")
        self.assertEqual(self.scan(self.root / "memory")["files_scanned"], 1)
        self.put(".github/copilot-instructions.md", "# Copilot")
        self.assertEqual(self.scan(self.root / ".github")["files_scanned"], 1)

    def test_status_markers_lines_and_word_boundaries(self):
        markers = ["待上线", "待验收", "进行中", "待处理", "尚未完成", "下周上线", "等待拍板",
                   "WIP", "in progress", "pending deployment", "waiting for approval", "TODO: review", "FIXME: repair"]
        self.put("AGENTS.md", MARKER + "- [ ] ship\n" + "\n".join(markers)
                 + "\n- [x] shipped\nSWIPE the card\n`WIP`\n")
        findings = self.issues("MH001")
        self.assertEqual([f["line"] for f in findings], list(range(2, 3 + len(markers))))
        self.assertEqual(findings[0]["severity"], "error")
        self.assertTrue(all(f["severity"] == "warn" for f in findings[1:]))
        self.assertEqual(findings[0]["excerpt"], "- [ ] ship")
        self.assertTrue(all(f["fix"] for f in findings))

    def test_status_logs_and_cold_folders(self):
        for name in ["项目状态.md", "STATUS.md", "todo.md", "Changelog.md"]:
            self.put("memory/" + name, MARKER + "# Changelog\n- [ ] 等待拍板\n")
        for name in ["archive", "cold", ".git", "node_modules"]:
            self.put(name + "/AGENTS.md", MARKER + "- [ ] pending deployment")
        self.assertFalse(self.issues("MH001"))
        self.assertEqual(self.scan()["files_scanned"], 4)
        self.assertFalse(self.issues("MH002", self.root / "memory/Changelog.md"))
        report = self.scan(ignore=(".git", "node_modules"))
        self.assertEqual(report["files_scanned"], 6)
        self.assertFalse([f for f in report["findings"] if f["rule_id"] == "MH001"])
        nested = self.put("cold/old-release/AGENTS.md", MARKER + "- [ ] historical task")
        self.assertFalse(self.issues("MH001", nested))

    def test_fences_of_both_kinds_and_lengths(self):
        self.put("rules/fences.md", MARKER + "````markdown\n```\n- [ ] task\n### 更新说明\n"
                 + "moved to [missing](gone.md)\nverified: 2020-01-01\n````\n"
                 + "   ~~~js\n# Repeated\n# Repeated\n~~a~~ ~~b~~\n   ~~~\n"
                 + "`[missing](missing.md)` and ``TODO: `example``\n")
        self.assertEqual(self.scan()["findings"], [])
        self.put("plain.md", "~~~\nverified: 2020-01-01\n")
        self.assertEqual(self.scan()["files_scanned"], 1)

    def test_patch_labels_and_repeated_strikes(self):
        self.put("CLAUDE.md", MARKER + "## 更新说明\n### 2026-03 更新\nUpdate (2026-03-12)\n"
                 + "**补充说明**：保留当前值\n修正记录：切换索引\n## Changelog\n"
                 + "Current ~~red~~ green.\nOld ~~small~~ large.\nAnother ~~old~~ detail.\n"
                 + "Changelog entries must link to the original decision.\n")
        self.assertEqual([f["line"] for f in self.issues("MH002")], [2, 3, 4, 5, 6, 7, 9])

    def test_fences_in_quotes_and_list_items(self):
        self.put("AGENTS.md", MARKER + "> ```md\n> - [ ] quoted example\n> ```\n"
                 + "10. ~~~\n    TODO: list example\n    ~~~\n"
                 + "> ```\n> FIXME: quoted example\n\n- [ ] real task")
        self.assertEqual([(f["rule_id"], f["line"]) for f in self.scan()["findings"]], [("MH001", 11)])

    def test_redirect_size_is_strictly_less_than_600_bytes(self):
        for size in (599, 600):
            text = MARKER + "已迁移至 notes.md\n"
            self.put(f"memory/{size}.md", text + "a" * (size - len(text.encode("utf-8"))))
        self.assertEqual([(f["file"], f["line"]) for f in self.issues("MH003")], [("memory/599.md", 2)])
        for phrase in ["搬到了", "见新路径", "已归档至", "Moved to", "Migrated to", "See new location", "Deprecated, use"]:
            with self.subTest(phrase=phrase):
                path = self.put("redirect.md", phrase + " reference.md")
                self.assertEqual(len(self.issues("MH003", path)), 1)

    def test_exact_bytes_include_bom_crlf_and_multibyte_text(self):
        for size, severity in [(4000, None), (4001, "warn"), (16000, "warn"), (16001, "error")]:
            with self.subTest(size=size):
                data = ("\ufeff" + MARKER.strip() + "\r\n路径\r\n").encode("utf-8")
                path = self.put("AGENTS.md", data + b"x" * (size - len(data)))
                issues = self.issues("MH004", path)
                self.assertEqual([f["severity"] for f in issues], [severity] if severity else [])
                if issues:
                    self.assertIn(str(size), issues[0]["message"])
                    self.assertIn(str((size + 3) // 4), issues[0]["message"])
                self.assertFalse(self.issues("MH005", path))
        self.assertEqual(len(self.issues("MH004", max_bytes=1, hard_bytes=5)), 1)

    def test_expiry_uses_today_and_inclusive_ttl(self):
        path = self.put("memory/topic.md", "# Rules\nchecked · last_verified: 2026-01-01 · ttl: 90d\n")
        self.assertFalse(self.issues("MH005", path))
        result = self.cli(path, "--today", "2026-04-02", "--strict")
        self.assertEqual(result.returncode, 1)
        self.assertIn("91 days ago (TTL 90 days)", result.stdout)
        self.assertIn("topic.md:2", result.stdout)

    def test_category_path_fallback_and_explicit_ttl(self):
        checks = [
            ("a.md", "category: temporary facts", 30),
            ("b.md", "分类：偏好", 180),
            ("c.md", "类别：路径", 90),
            ("preferences/editor.md", "", 180),
            ("d.md", "# Temporary facts", 30),
            ("e.md", "The prototype mentions temporary facts.", 12),
            ("f.md", "category: preferences\nttl: 30d", 30),
        ]
        for name, metadata, ttl in checks:
            with self.subTest(name=name):
                day = TODAY - timedelta(days=ttl + 1)
                path = self.put(name, f"{metadata}\nreviewed: {day}")
                issue, = self.issues("MH005", path, max_age=12)
                self.assertIn(f"TTL {ttl} days", issue["message"])

    def test_missing_invalid_future_and_project_date_exemption(self):
        path = self.put("free.md", "# Plain")
        self.assertFalse(self.issues("MH005", path, missing_date=False))
        self.put("free.md", "核对日期：2026-02-30\n**verified:** 2026-04-02")
        self.assertEqual([f["line"] for f in self.issues("MH005", path, missing_date=False)], [1, 2])
        self.put("README.md", "reviewed: 2018-01-01")
        self.assertFalse(self.issues("MH005", self.root / "README.md"))
        self.assertEqual(len(self.issues("MH005", self.root / "README.md", all_md=True)), 1)

    def test_relative_links_resolve_non_sources_fragments_and_titles(self):
        self.put("assets/file (1).png", b"\xff\x00")
        self.put("docs/嵌套(说明).md", "non-memory doc")
        self.put("archive/old.md", "ignored content")
        self.put("memory/note.md", MARKER +
                 '[图](<../assets/file (1).png> "title") [笔记](../docs/嵌套(说明).md#章)\n'
                 "[encoded](../assets/file%20%281%29.png?raw=1) [archived](../archive/old.md)\n"
                 "[folder](../assets/) [mail](mailto:hello@example.org) [site](https://example.org)\n"
                 "[anchor](#x) [absolute](/root.md) [network](//example.org/doc) [other](obsidian://open)\n"
                 "[gone](missing.md) [escape](../../outside.md)\n"
                 "`[code](fake)` [another](also-gone.md 'optional title')\n")
        issues = self.issues("MH006")
        self.assertEqual([f["line"] for f in issues], [6, 6, 7])
        self.assertIn("missing.md", issues[0]["message"])
        self.assertIn("../../outside.md", issues[1]["message"])
        self.assertEqual(self.scan()["files_scanned"], 1)

    def test_directory_link_to_outside_cannot_satisfy_local_link(self):
        target = self.root.parent / "outside"
        target.mkdir()
        (target / "note.md").write_bytes(b"outside")
        alias = self.root / "linked"
        try:
            alias.symlink_to(target, target_is_directory=True)
            self.addCleanup(alias.unlink)
        except OSError:
            if os.name != "nt":
                raise
            # NTFS junctions exercise real path resolution without symlink privileges.
            import _winapi
            _winapi.CreateJunction(str(target), str(alias))
            self.addCleanup(alias.rmdir)
        self.put("AGENTS.md", MARKER + "[outside](linked/note.md)")
        self.assertEqual(len(self.issues("MH006")), 1)
        self.assertEqual(self.scan(all_md=True)["files_scanned"], 1)

    def test_duplicate_headings_are_normalized_and_stably_located(self):
        self.put("rules/b.md", MARKER + "## Ｒelease policy!\n# XML\n### XML\n")
        self.put("AGENTS.md", MARKER + "## **Release   policy**\n")
        issues = self.issues("MH007")
        self.assertEqual([(f["file"], f["line"]) for f in issues], [("rules/b.md", 2), ("rules/b.md", 4)])
        self.assertIn("AGENTS.md, line 2", issues[0]["message"])
        self.assertIn("rules/b.md, line 3", issues[1]["message"])

    def test_code_identifiers_in_headings_remain_distinct(self):
        self.put("AGENTS.md", MARKER + "## Use `fast`\n## Use `safe`\n## Use `fast`\n")
        self.assertEqual([f["line"] for f in self.issues("MH007")], [4])

    def test_underlined_and_explicit_rule_titles_exclude_front_matter(self):
        header = "---\n" + MARKER + "ttl: 90d\n---\n"
        self.put("AGENTS.md", header + "Keep one source\n===============\n")
        self.put("CLAUDE.md", header + "**Rule: Keep one source**\n规则：保留出处\n")
        self.put("rules/zh.md", header + "## 保留出处\n")
        issues = self.issues("MH007")
        self.assertEqual([(f["file"], f["line"]) for f in issues], [("CLAUDE.md", 5), ("rules/zh.md", 5)])

    def test_link_case_matches_the_published_tree(self):
        self.put("assets/Icon.png", b"png")
        self.put("AGENTS.md", MARKER + "[ok](assets/Icon.png)\n[wrong case](Assets/icon.png)")
        self.assertEqual([f["line"] for f in self.issues("MH006")], [3])

    def test_hook_blocks_errors_and_only_strict_blocks_warnings(self):
        path = self.put("memory/one.md", MARKER + "[source](../docs/source.md)")
        self.put("docs/source.md", "ordinary docs")
        self.put("CLAUDE.md", "- [ ] unrelated error")
        self.assertEqual(self.cli(".", "--hook-file", path, "--today", TODAY).returncode, 0)
        self.put("memory/one.md", "waiting for approval\n")
        self.assertEqual(self.cli("--hook-file", path).returncode, 0)
        rejected = self.cli("--hook-file", path, "--strict")
        self.assertEqual(rejected.returncode, 1)
        self.assertIn("MH001", rejected.stdout)
        self.put("memory/one.md", "- [ ] Release the dashboard")
        rejected = self.cli("--hook-file", path)
        self.assertEqual(rejected.returncode, 1)
        self.assertIn("Move the task", rejected.stdout)
        self.assertNotIn("MH005", rejected.stdout)

    def test_report_outputs_localization_and_rescanning(self):
        self.put("memory/task.md", "核对日期：2026-04-01\n- [ ] 等待拍板")
        args = [".", "--today", TODAY, "--out", "report.md", "--json", "report.json", "--lang", "zh", "--all-md"]
        for _ in range(2):
            result = self.cli(*args)
            self.assertEqual(result.returncode, 1, result.stderr)
            data = json.loads((self.root / "report.json").read_text("utf-8"))
            self.assertEqual((data["score"], data["files_scanned"], data["errors"]), (85, 1, 1))
            self.assertIn("MH001", (self.root / "report.md").read_text("utf-8"))
            self.assertIn("健康评分", result.stdout)
            self.assertEqual(data["findings"][0]["fix"], lint.POLICY["rules"]["MH001"]["fix"][1])

    def test_runtime_errors_and_flags(self):
        path = self.put("AGENTS.md", MARKER)
        for args in [[], ["absent"], ["--hook-file", "."], [".", "--today", "2026-02-30"],
                     [".", "--today", "20260401"], [".", "--max-bytes", "9", "--hard-bytes", "8"],
                     [".", "--max-age", "-1"], [path, "--out", path], [".", "--json", "r", "--out", "r"],
                     [".", "--out", "missing-dir/report.md"]]:
            with self.subTest(args=args):
                self.assertEqual(self.cli(*args).returncode, 2)
        self.assertEqual(path.read_text("utf-8"), MARKER)
        self.put("AGENTS.md", b"\xff")
        self.assertEqual(self.cli(".").returncode, 2)
        self.assertIn("invalid UTF-8", self.cli(".").stderr)

    def test_ignore_dirs_and_configured_gate_limits(self):
        self.put("backup/AGENTS.md", "- [ ] ship")
        self.put("memory/a.md", "A small note.")
        args = [".", "--ignore-dir", "backup", "--no-missing-date", "--max-bytes", "5", "--hard-bytes", "20"]
        self.assertEqual(self.cli(*args).returncode, 0)
        result = self.cli(*args, "--strict")
        self.assertEqual(result.returncode, 1)
        self.assertIn("MH004", result.stdout)
        self.assertNotIn("MH001", result.stdout)
        self.assertNotIn("MH005", result.stdout)

    def test_report_destinations_cannot_overwrite_scanned_notes(self):
        path = self.put("memory/decisions.md", MARKER + "# Decisions")
        result = self.cli(".", "--out", path)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(path.read_text("utf-8"), MARKER + "# Decisions")

    @unittest.skipUnless(os.name == "nt", "Windows batch launcher")
    def test_windows_launcher_preserves_paths_and_exit_codes(self):
        path = self.put("notes with spaces/rule.md", "- [ ] Ship the change")
        env = os.environ.copy()
        env.pop("MEMORY_LINT_PYTHON", None)
        env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env["PATH"]
        for configured in (False, True):
            if configured:
                env["MEMORY_LINT_PYTHON"] = sys.executable
            result = subprocess.run([str(ROOT / "memory_lint.cmd"), "--hook-file", str(path)],
                                    env=env, cwd=self.root, capture_output=True, encoding="utf-8")
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn("MH001", result.stdout)

    def test_score_floor_and_equal_file_weight(self):
        self.put("AGENTS.md", MARKER + "- [ ] ship\n" * 10)
        self.put("GEMINI.md", MARKER)
        self.assertEqual(self.scan()["score"], 50)
        self.put("GEMINI.md", MARKER + "- [ ] ship\n" * 10)
        self.assertEqual(self.scan()["score"], 0)

    def test_embedded_policy_matches_standalone_cli(self):
        self.assertEqual(json.loads(page_scripts()["policy"]), lint.POLICY)

    @unittest.skipUnless(shutil.which("node"), "optional browser directory API test requires Node.js")
    def test_browser_folder_drop_handles_and_legacy_batches(self):
        runner = """
const fs = require('node:fs'), vm = require('node:vm'), assert = require('node:assert/strict');
const context = vm.createContext({});
const api = vm.runInContext(fs.readFileSync(0, 'utf8') + '\\n({pickedSelection, droppedSelection})', context);
async function check() {
  const loose = api.pickedSelection([{name:'AGENTS.md', webkitRelativePath:''}]);
  assert.equal(loose.isFolder, false);
  const handle = {kind:'directory', name:'vault', async *values() {
    yield {kind:'file', name:'AGENTS.md', getFile:async ()=>'modern note'};
  }};
  const legacy = {isDirectory:true, name:'vault', createReader() {
    let count = 0;
    return {readEntries(ok) {
      const files = Array.from({length:count===0 ? 100 : count===1 ? 1 : 0}, (_,i) => ({
        isFile:true, name:String(count*100+i)+'.md', file:done=>done('legacy note')
      }));
      count++; ok(files);
    }};
  }};
  const modern = await api.droppedSelection([Promise.resolve(handle)], [legacy], loose);
  assert.equal(modern.rootName, 'vault');
  assert.equal(await modern.records[1].read(), 'modern note');
  const old = await api.droppedSelection([], [legacy], loose);
  assert.equal(old.records.length, 102); // Root plus both batches of files.
  assert.equal(old.records[101].path, 'vault/100.md');
  assert.equal(await old.records[101].read(), 'legacy note');
  assert.equal(await api.droppedSelection([], [], loose), loose);
}
check().catch(err => {console.error(err); process.exitCode=1;});
"""
        result = subprocess.run(["node", "-e", runner], input=page_scripts()["file-input"],
                                capture_output=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(shutil.which("node"), "optional cross-runtime comparison requires Node.js")
    def test_browser_and_cli_produce_identical_reports_in_both_languages(self):
        scripts = page_scripts()
        sources = {
            "AGENTS.md": "\ufeff# Release policy\r\n核对日期：2025-01-01\r\n- [ ] ship\r\n[absent](missing.md)",
            "rules/旧.md": "## Ｒelease policy\n已迁移至 [source](<../assets/spec (1).txt>)",
            "rules/patch.mdc": MARKER + "### 2026-02 更新\n~~old~~ ~~older~~\n" + "字" * 1400,
            "memory/status.md": MARKER + "等待拍板\n~~~\n[phantom](fake.md)\n~~~",
            "flat.md": "reviewed: 2020-02-30",
            "docs/free.md": "Unmarked docs.",
        }
        for name, content in sources.items():
            self.put(name, content)
        self.put("assets/spec (1).txt", "outside lint scope")
        runner = """
const fs = require('node:fs'), vm = require('node:vm');
const p = JSON.parse(fs.readFileSync(0, 'utf8'));
const sandbox = {TextEncoder, TextDecoder, document: {getElementById: () => ({textContent:p.policy})}, p};
const result = vm.runInNewContext(p.engine + '\\n' +
  'const r = engine.scan(p.notes, new Set(p.paths), p.opts); [r, engine.markdown(r,p.opts.lang)]', sandbox);
process.stdout.write(JSON.stringify(result));
"""
        for lang in ["en", "zh"]:
            with self.subTest(lang=lang):
                payload = {"policy": scripts["policy"], "engine": scripts["engine"],
                           "notes": [{"path": name, "text": content} for name, content in sources.items()],
                           "paths": ["", *sources, "assets/spec (1).txt"],
                           "opts": {"today": str(TODAY), "lang": lang}}
                result = subprocess.run(["node", "-e", runner], input=json.dumps(payload), encoding="utf-8",
                                        capture_output=True, check=True)
                browser, markdown = json.loads(result.stdout)
                cli = self.scan(lang=lang)
                self.assertEqual({f["rule_id"] for f in cli["findings"]}, set(lint.POLICY["rules"]))
                self.assertEqual(browser, cli)
                self.assertEqual(markdown, lint.markdown_report(cli, lang))


if __name__ == "__main__":
    unittest.main()
