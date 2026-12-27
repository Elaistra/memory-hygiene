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


def stamp_examples(key):
    field = f"{key}: {TODAY}"
    comment = "<!-- " + field + " -->"
    return {
        "memory/yaml.md": ("\ufeff---\r\ntitle: |\r\n  ---\r\n---\r\n正文\r\n",
                           "\ufeff---\r\ntitle: |\r\n  ---\r\n" + field + "\r\n---\r\n正文\r\n"),
        "memory/heading.md": ("\ufeff# Guide\r\n\r\nRules\r\n",
                              "\ufeff# Guide\r\n\r\n" + comment + "\r\n\r\nRules\r\n"),
        "memory/plain.txt": ("\ufeffKeep this.\rNext.", "\ufeff" + comment + "\r\rKeep this.\rNext."),
        "AGENTS.md": ("# Keep this\n- [ ] active work", "# Keep this\n\n" + comment + "\n\n- [ ] active work"),
        "memory/heading-only.md": ("# Title", "# Title\n\n" + comment),
        "memory/empty.md": ("", comment + "\n"),
        "rules/subheading.mdc": ("## Details\n", comment + "\n\n## Details\n"),
        "rules/mixed.md": ("---\ntitle: Guide\r\n---", "---\ntitle: Guide\r\n" + field + "\r\n---"),
        "rules/example.md": ("~~~\nverified: 2020-01-01\n~~~", comment + "\n\n~~~\nverified: 2020-01-01\n~~~"),
    }


def browser_engine(expression, **payload):
    scripts = page_scripts()
    runner = """
const fs = require('node:fs'), vm = require('node:vm');
const p = JSON.parse(fs.readFileSync(0, 'utf8'));
const sandbox = {TextEncoder, TextDecoder, document: {getElementById: () => ({textContent:p.policy})}, p};
const result = vm.runInNewContext(p.engine + '\\n' + p.expression, sandbox);
process.stdout.write(JSON.stringify(result));
"""
    payload.update(policy=scripts["policy"], engine=scripts["engine"], expression=expression)
    result = subprocess.run(["node", "-e", runner], input=json.dumps(payload),
                            capture_output=True, encoding="utf-8", check=True)
    return json.loads(result.stdout)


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

    def cli(self, *args, binary=False):
        return subprocess.run([sys.executable, str(ROOT / "memory_lint.py"), *map(str, args)],
                              cwd=self.root, capture_output=True, encoding=None if binary else "utf-8",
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

    def test_exports_protect_notes_outside_smart_scope_before_stamping(self):
        source = self.put("AGENTS.md", "# Keep unchanged")
        for flag, name in (("--out", "README.md"), ("--json", "docs/notes.txt"),
                           ("--fix-prompt", "archive/old.md")):
            with self.subTest(flag=flag, name=name):
                note = self.put(name, "# Original")
                result = self.cli(".", "--fix-dates", flag, note)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn(name.split("/")[-1], result.stderr)
                self.assertEqual(note.read_bytes(), b"# Original")
                self.assertEqual(source.read_bytes(), b"# Keep unchanged")

    def test_fix_prompt_cli_exports_groups_and_reuses_output(self):
        self.put("AGENTS.md", "# Rules\n- [ ] Read the source\n## Changelog\n")
        self.put("rules/other.md", "# Rules\nSee [source](absent.md)\n")
        for lang in ("en", "zh"):
            with self.subTest(lang=lang):
                args = [".", "--all-md", "--today", TODAY, "--lang", lang]
                report = self.scan(all_md=True, lang=lang)
                prompt = lint.fix_prompt(report, lang)
                self.assertIn(str(TODAY), prompt)
                self.assertIn(lint.summary(report, lang), prompt)
                for path in ("AGENTS.md", "rules/other.md"):
                    self.assertEqual(prompt.count("### " + lint.code_span(path) + "\n"), 1)
                for item in report["findings"]:
                    self.assertIn(lint.code_span(f"{item['file']}:{item['line']}") + " [" + item["rule_id"] + "]", prompt)
                    self.assertIn(lint.code_span(item["excerpt"]), prompt)
                    self.assertIn(item["fix"], prompt)
                self.assertIn("memory_lint.py", prompt)
                self.assertEqual(self.cli(*args, "--fix-prompt", binary=True).stdout, prompt.encode("utf-8"))
                result = self.cli(*args, "--fix-prompt", "repair.md")
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertEqual((self.root / "repair.md").read_bytes(), prompt.encode("utf-8"))
                self.assertEqual(self.scan(all_md=True, lang=lang), report)

    def test_fix_prompt_destinations_and_dry_run_guard_inputs(self):
        original = "# Keep me\n\n" + lint.REPORT_STAMP
        path = self.put("memory/decisions.md", original)
        for args in ([path, "--fix-prompt", path], [".", "--fix-prompt", path, "--fix-dates"],
                     [".", "--fix-prompt", "copy.md", "--out", "./copy.md"],
                     [".", "--fix-prompt", "copy.md", "--json", "copy.md"], [".", "--dry-run"],
                     [".", "--fix-dates", "--dry-run", "--fix-prompt", "copy.md"]):
            with self.subTest(args=args):
                self.assertEqual(self.cli(*args).returncode, 2)
                self.assertEqual(path.read_bytes(), original.encode("utf-8"))
                self.assertFalse((self.root / "copy.md").exists())

    def test_fix_dates_dry_run_then_write_and_rescan(self):
        cases = stamp_examples("verified")
        untouched = {
            "memory/valid.md": MARKER, "memory/expired.md": "last_verified: 2018-02-01",
            "memory/invalid.md": "reviewed: 2026-02-30", "memory/future.md": "核对日期：2026-05-01",
            "memory/malformed.md": '---\n"verified": yesterday\n---\n', "memory/blank.md": "verified:\n",
            "memory/mixed-dates.md": MARKER + "reviewed: 2026-2-1\n", "README.md": "Project",
            "archive/AGENTS.md": "Archived", "docs/guide.md": "Outside smart scope",
        }
        before = {**{name: pair[0] for name, pair in cases.items()}, **untouched}
        for name, content in before.items():
            self.put(name, content)
        args = [".", "--fix-dates", "--today", TODAY]
        original = self.scan()
        dry = self.cli(*args, "--dry-run")
        self.assertEqual(dry.returncode, 1, dry.stderr)  # The active task remains an error.
        self.assertEqual([s for s in dry.stdout.splitlines() if s.startswith("Would stamp")],
                         ["Would stamp  " + name for name in sorted(cases)])
        for name, content in before.items():
            self.assertEqual((self.root / name).read_bytes(), content.encode("utf-8"), name)

        result = self.cli(*args, "--json", "after.json", "--fix-prompt", "after.md")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual([s for s in result.stdout.splitlines() if s.startswith("Stamped")],
                         ["Stamped  " + name for name in sorted(cases)])
        for name, content in {**{n: pair[1] for n, pair in cases.items()}, **untouched}.items():
            self.assertEqual((self.root / name).read_bytes(), content.encode("utf-8"), name)
        after = self.scan()
        self.assertEqual(json.loads((self.root / "after.json").read_text("utf-8")), after)
        self.assertEqual((self.root / "after.md").read_bytes(), lint.fix_prompt(after).encode("utf-8"))
        self.assertFalse(any(f["reason"] == "missing" for f in after["findings"]))
        self.assertEqual(original["warnings"] - after["warnings"], len(cases))
        self.assertGreater(after["score"], original["score"])
        mtimes = {name: (self.root / name).stat().st_mtime_ns for name in before}
        again = self.cli(*args)
        self.assertIn("No missing dates to stamp.", again.stdout)
        self.assertEqual(mtimes, {name: (self.root / name).stat().st_mtime_ns for name in before})

    def test_fix_dates_chinese_hook_and_missing_date_suppression(self):
        path = self.put("rules/policy.md", "---\ncategory: preferences\n---\n")
        other = self.put("AGENTS.md", "# Other")
        args = [".", "--hook-file", path, "--fix-dates", "--lang", "zh", "--today", TODAY, "--strict"]
        self.assertEqual(self.scan(path)["score"], 95)
        self.assertEqual(self.cli(*args, "--no-missing-date").returncode, 0)
        self.assertNotIn("核对日期", path.read_text("utf-8"))
        self.assertEqual(self.cli(*args, "--dry-run").returncode, 1)
        done = self.cli(*args)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("检查通过", done.stdout)
        self.assertEqual(self.scan(path)["score"], 100)
        self.assertIn("已补齐  rules/policy.md", done.stdout)
        self.assertEqual(path.read_bytes(), "---\ncategory: preferences\n核对日期: 2026-04-01\n---\n".encode("utf-8"))
        self.assertEqual(other.read_bytes(), b"# Other")

    def test_date_stamp_refuses_a_concurrent_edit(self):
        path = self.put("AGENTS.md", "Updated by the author")
        with self.assertRaisesRegex(ValueError, "changed since the scan"):
            lint.write_utf8(path, "stamped older text", expected="older text")
        self.assertEqual(path.read_bytes(), b"Updated by the author")
        self.assertEqual(list(self.root.iterdir()), [path])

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

    @unittest.skipUnless(os.name == "nt", "Windows drop launcher")
    def test_windows_drop_shows_results_and_keeps_exit_code(self):
        launcher = ROOT / "memory_lint_drop.cmd"
        note = self.put("中文 & 备份^!/AGENTS.md", "- [ ] Ship the change")
        env = {**os.environ, "MEMORY_LINT_PYTHON": sys.executable}
        for args, expected in [([], 2), ([note], 1)]:
            result = subprocess.run([launcher, *args], input=b"\r\n", capture_output=True,
                                    cwd=self.root, env=env, timeout=20)
            self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
            self.assertIn(f"Exit code {expected}".encode(), result.stdout)
            if args:
                self.assertIn(b"MH001", result.stdout)
        self.assertEqual(note.read_bytes(), b"- [ ] Ship the change")
        detached = self.root / launcher.name
        shutil.copyfile(launcher, detached)
        result = subprocess.run([detached, note], input=b"\r\n", capture_output=True,
                                cwd=self.root, env=env, timeout=20)
        self.assertEqual(result.returncode, 2)
        self.assertIn(b"shortcut", result.stdout)

    def test_score_floor_and_equal_file_weight(self):
        self.put("AGENTS.md", MARKER + "- [ ] ship\n" * 10)
        self.put("GEMINI.md", MARKER)
        self.assertEqual(self.scan()["score"], 50)
        self.put("GEMINI.md", MARKER + "- [ ] ship\n" * 10)
        self.assertEqual(self.scan()["score"], 0)

    def test_embedded_policy_matches_standalone_cli(self):
        self.assertEqual(json.loads(page_scripts()["policy"]), lint.POLICY)

    @unittest.skipUnless(os.environ.get("CHROME_BIN"), "set CHROME_BIN for the optional browser UI test")
    def test_browser_scan_actions_and_filters(self):
        page = self.root / "scanner.html"
        source = (ROOT / "docs/index.html").read_text(encoding="utf-8")
        checks = (ROOT / "tests/browser_actions.js").read_text(encoding="utf-8")
        page.write_text(source.replace("</body>", f"<script>{checks}</script></body>"), encoding="utf-8")
        result = subprocess.run([
            os.environ["CHROME_BIN"], "--headless", "--no-first-run", "--no-default-browser-check",
            "--disable-extensions", "--disable-background-networking", "--disable-sync",
            f"--user-data-dir={self.root / 'profile'}", "--virtual-time-budget=2000", "--dump-dom", page.as_uri(),
        ], capture_output=True, encoding="utf-8", errors="replace", timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue('<body data-checks="passed">' in result.stdout,
                        result.stdout[-600:] + result.stderr[-600:])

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
    def test_browser_and_cli_produce_identical_reports_and_fix_prompts_in_both_languages(self):
        sources = {
            "AGENTS.md": "\ufeff# Release policy\r\n核对日期：2025-01-01\r\n- [ ] ship\r\n[absent](missing.md)",
            "rules/旧.md": "## Ｒelease policy\n已迁移至 [source](<../assets/spec (1).txt>)",
            "rules/patch.mdc": MARKER + "### 2026-02 更新\n~~old~~ ~~older~~\n" + "字" * 1400,
            "memory/status.md": MARKER + "等待拍板\n~~~\n[phantom](fake.md)\n~~~",
            "flat.md": "reviewed: 2020-02-30",
            "memory/placeholder.md": "verified: YYYY-MM-DD\n",
            "docs/free.md": "Unmarked docs.",
        }
        for name, content in sources.items():
            self.put(name, content)
        self.put("assets/spec (1).txt", "outside lint scope")
        for lang in ["en", "zh"]:
            with self.subTest(lang=lang):
                browser, markdown, prompts = browser_engine("""
                    const r = engine.scan(p.notes, new Set(p.paths), p.opts);
                    [r, engine.markdown(r, p.opts.lang), ['en', 'zh'].map(lang => engine.fixPrompt(r, lang))]
                    """, notes=[{"path": name, "text": content} for name, content in sources.items()],
                    paths=["", *sources, "assets/spec (1).txt"], opts={"today": str(TODAY), "lang": lang})
                cli = self.scan(lang=lang)
                self.assertEqual({f["rule_id"] for f in cli["findings"]}, set(lint.POLICY["rules"]))
                self.assertEqual(browser, cli)
                self.assertEqual(markdown, lint.markdown_report(cli, lang))
                for output_lang, prompt in zip(("en", "zh"), prompts):
                    self.assertEqual(prompt, lint.fix_prompt(cli, output_lang))
                    self.assertEqual(prompt, self.cli(".", "--today", TODAY, "--lang", output_lang, "--fix-prompt").stdout)

    @unittest.skipUnless(shutil.which("node"), "optional cross-runtime comparison requires Node.js")
    def test_clean_empty_and_rounded_scores_in_fix_prompts(self):
        empty = self.scan()
        self.put("AGENTS.md", MARKER)
        clean = self.scan()
        for i in range(10):
            self.put(f"rules/{i}.md", MARKER)
        self.put("AGENTS.md", "# Verify this note")
        rounded = self.scan()
        self.assertEqual((rounded["score"], rounded["warnings"]), (100, 1))
        for lang in ("en", "zh"):
            reports = [empty, clean, rounded]
            prompts = browser_engine("p.reports.map(r => engine.fixPrompt(r, p.lang))", reports=reports, lang=lang)
            self.assertEqual(prompts, [lint.fix_prompt(r, lang) for r in reports])
            self.assertNotIn("100/100", prompts[0])
            self.assertIn("无需修复" if lang == "zh" else "No fixes needed", prompts[1])
            self.assertIn("[MH005]", prompts[2])

    @unittest.skipUnless(shutil.which("node"), "optional cross-runtime comparison requires Node.js")
    def test_browser_date_previews_match_the_cli_bytes(self):
        for lang, key in (("en", "verified"), ("zh", "核对日期")):
            with self.subTest(lang=lang):
                cases = stamp_examples(key)
                sources = {name: before for name, (before, _) in cases.items()}
                sources.update({"rules/expired.md": "verified: 2020-01-01", "rules/invalid.md": "核对日期：未知",
                                "rules/valid.md": MARKER, "rules/future.md": "reviewed: 2099-04-01"})
                for name, content in sources.items():
                    self.put(name, content)
                previews = browser_engine("""
                    const r = engine.scan(p.notes, new Set(), p.opts);
                    const paths = new Set(r.findings.filter(f => f.rule_id === 'MH005' && f.reason === 'missing').map(f => f.file));
                    Object.fromEntries(p.notes.filter(n => paths.has(n.path)).map(n =>
                      [n.path, engine.stampMissingDate(n.text, r.today, p.opts.lang)]))
                    """, notes=[{"path": n, "text": s} for n, s in sources.items()], opts={"today": str(TODAY), "lang": lang})
                self.assertEqual(previews, {name: after for name, (_, after) in cases.items()})
                texts = [previews.get(name, text) for name, text in sources.items()]
                self.assertEqual([lint.stamp_missing_date(text, TODAY, lang) for text in texts], texts)
                self.assertEqual(browser_engine("p.texts.map(s => engine.stampMissingDate(s, p.today, p.lang))",
                                                texts=texts, today=str(TODAY), lang=lang), texts)
                result = self.cli(".", "--today", TODAY, "--lang", lang, "--fix-dates")
                self.assertEqual(result.returncode, 1, result.stderr)
                for path, text in sources.items():
                    self.assertEqual((self.root / path).read_bytes(), previews.get(path, text).encode("utf-8"))


if __name__ == "__main__":
    unittest.main()
