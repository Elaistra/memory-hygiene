# memory-hygiene

Find the parts of an AI memory library that have stopped being reliable. A release checklist in `CLAUDE.md`, a pointer to a moved file, and two copies of a rule each need a different fix. The linter gives you the file, line, excerpt and suggested edit for each finding.

检查混入长期记忆的任务进度、失效的路径、过期事实和重复规则。浏览器和命令行共用七条规则，均可离线运行。检查结果包含文件名、行号、原文和修改建议。

**[Open the web app / 打开在线体检工具](https://elaistra.github.io/memory-hygiene/)**

## Run locally / 本地使用

**Browser.** Open the HTML file directly in a modern browser. The scanner opens with a bilingual demo. Drop a folder, choose files, or paste a note to replace it. Copy the four-rule template in either language. Filter by rule, turn on **Errors only**, or combine both. The count shows how many findings are visible. The fix prompt and Markdown report include all findings, even those hidden by filters or pagination. Notes stay in browser memory for the session. [Offline app](docs/index.html)

**浏览器。** 双击 HTML 即可使用。扫描代码仓库时保留默认智能范围，扫描 Obsidian 知识库时开启「检查文件夹里全部笔记（.md）」。粘贴或单独选文件时，默认开启此项。右上角可切换语言，顶部「防蠢规则模板」可一键复制。结果区的「只看错误」可以和规则筛选一起用。页面显示可见条数与总数，修复指令和导出的报告仍包含全部问题，包括筛选隐藏和尚未展开的结果。

Selecting new files or editing pasted text clears the previous results immediately. Copy, download and date previews become available again once the current scan finishes and has applicable results. If a file cannot be read, check its encoding and select the files again.

重新选文件或编辑粘贴的文字时，上一份结果和预览会立即清空。新扫描完成后，可用的复制、下载和补日期操作才会恢复。如果文件读取失败，请检查文件编码后重新选择。

**CLI.** Python 3.10+ with the standard library. The single script can also be copied into another project. [CLI source](memory_lint.py)

```sh
python memory_lint.py .
python memory_lint.py ./vault --all-md --lang zh
python memory_lint.py . --today 2026-04-01 --out report.md --json report.json
python memory_lint.py ./rules --max-bytes 6000 --hard-bytes 18000 --max-age 60
python memory_lint.py . --ignore-dir archive,cold,.git,node_modules,vendor --no-missing-date
```

Use fresh output paths for reports and fix prompts. The CLI refuses to overwrite existing note files, even outside smart scope or in ignored folders. Previously generated Markdown reports and prompts can be refreshed in place.

导出报告和修复指令时请选新路径。即使笔记不在扫描范围内，命令行也会在补日期前拦下会覆盖笔记的导出。工具生成的 Markdown 报告和修复指令可原地更新。

On Windows, drag a note or folder onto [memory_lint_drop.cmd](memory_lint_drop.cmd) to keep the results visible until you press a key. For a terminal or hook, use [memory_lint.cmd](memory_lint.cmd) with the same arguments. It returns immediately after the scan. Both launchers check `py -3` and then `python` on PATH. Set `MEMORY_LINT_PYTHON` to choose an interpreter.

Windows 下把一份笔记或一个文件夹拖到 `memory_lint_drop.cmd`，看完结果按任意键关闭。终端和自动化脚本继续用 `memory_lint.cmd`，不会停下等按键。两个启动器和 `memory_lint.py` 请放在同一目录。

For literal paths containing `%NAME%`, run Python directly in PowerShell to avoid `cmd.exe` expanding environment variables. 路径含 `%NAME%` 这类成对的百分号时，请在 PowerShell 中直接运行 `python .\memory_lint.py '.\%NAME%\AGENTS.md'`。

## v1.1 fixes / 扫描后修复

**One-click AI Fix Prompt.** In Findings, open **Preview Fix Prompt** or choose **Copy AI Fix Prompt**. Paste the Markdown into Claude Code, Codex, Cursor or Antigravity. It groups every finding by file and includes the source lines, suggested edits and safeguards. The CLI can print the same prompt or save it to a file. Use `--lang zh` for Chinese. Folder scans skip exported prompts and reports.

**一键复制 AI 修复指令。** 在检查结果中可以先预览，再复制到 AI 编程工具。指令涵盖本次扫描的全部问题，即使页面上只筛选了一条规则。

```sh
python memory_lint.py ./vault --all-md --fix-prompt repair.md
python memory_lint.py ./vault --all-md --fix-prompt
python memory_lint.py ./vault --all-md --fix-dates --dry-run
python memory_lint.py ./vault --all-md --fix-dates
```

**Stamp Missing Dates.** After verifying the notes, preview the affected paths with `--fix-dates --dry-run`. Run `--fix-dates` to insert the scan date into YAML front matter or a Markdown comment and rescan. The default date is today. Use `--today YYYY-MM-DD` for a specific verification day. Every existing date field, including an empty, malformed, expired or future value, stays available for human review. In the browser, **Stamp Missing Dates** previews each updated note with **Copy** and **Download .md**.

**安全补齐核对日期。** 确认已在扫描日期核对过内容后，可用命令行批量补齐缺失字段。中文模式写入「核对日期」。网页只在本地生成可复制、可下载的副本。文件夹扫描会跳过本工具导出的修复指令和 Markdown 报告。

## File scope / 扫描范围

| Input | What the scanner reads as memory |
| --- | --- |
| Repository folder, default | `CLAUDE.md`, `AGENTS.md`, `GEMINI.md`, `.cursorrules`, `.windsurfrules`, `.github/copilot-instructions.md` and `*.mdc`. Also Markdown or text notes in `memory/`, `memories/`, `rules/`, `.claude/`, `.cursor/` and `.agents/`. |
| Other Markdown in a folder | A verification marker outside a code example opts the document in. |
| `--all-md` or **Scan all .md files** | Adds ordinary Markdown and conventional license documents. Useful for a vault of notes. |
| Explicit file or pasted text | Checks the supplied note. The browser starts loose-file and paste scans with all-Markdown scope enabled. |

Smart scope exempts `README.md`, `CONTRIBUTING.md` and `LICENSE` (also `LICENSE.md` and `LICENSE.txt`) from MH005, including direct CLI file scans. All-Markdown scope includes their freshness checks. The default ignored directories are `archive`, `cold`, `.git` and `node_modules`. Names are matched case-insensitively. The CLI reads UTF-8, including files with a BOM.

## Rules / 检查规则

| ID | Severity | Finding and suggested edit / 处理方式 |
| --- | --- | --- |
| MH001 | error / warn | Open checkbox tasks trigger an error. Progress markers such as `WIP` or `待验收` trigger a warning. Move them to a status note. 将进度移到状态页。 |
| MH002 | warn | Update headings, patch blocks or a second strikethrough indicate stacked revisions. Rewrite the original passage. 把修订合并回原段落。 |
| MH003 | error | A note under 600 UTF-8 bytes redirects readers elsewhere. Repair incoming links, then retire the stub. 更新引用后移除占位笔记。 |
| MH004 | warn / error | Over 4,000 bytes warns, over 16,000 errors. The result includes exact bytes and a rough token estimate, rounded up from bytes ÷ 4. 按主题拆分过大的文件。 |
| MH005 | warn | A verification date is missing, invalid, in the future or past its TTL. Recheck the source and record the real date. 回到来源核对事实并更新日期。 |
| MH006 | error | A relative Markdown link has a missing target or leaves the scan root. Fix the path or include the target. 核对路径及目标文件。 |
| MH007 | warn | A normalized Markdown heading repeats in the same file or across files. The finding points to its first occurrence. 对照两处规则后合并或细化标题。 |

Fenced examples are excluded from content checks and still count towards file size. Inline code examples are masked for text and link matching. MH001 exempts dedicated status, to-do and changelog files, including `项目状态.md`. MH002 exempts dedicated changelogs. MH007 compares hash-prefixed headings, underlined headings and explicit `Rule:` or `规则：` titles using normalized Unicode, case, spacing and punctuation. A repeated title is a prompt to review the sections.

### Verification dates / 核对日期

Front matter and inline metadata both work. Use an actual calendar date in `YYYY-MM-DD` form.

```markdown
---
category: preferences
verified: 2026-04-01
ttl: 180d
---
# Writing preferences
Prefer a short example next to each rule.
```

Accepted date keys are `verified`, `last_verified`, `reviewed` and `核对日期`. Chinese metadata such as `类别：偏好` and `有效期：180天` also works. An explicit TTL wins. Otherwise the scanner uses a category, or recognizable words in the path or first heading, to infer 30 days for temporary facts, 90 for pointers/paths and 180 for preferences. The fallback is `--max-age` (90 days). Each recorded date is checked against the file’s TTL. A fact is due once its age **exceeds** the TTL. `--no-missing-date` suppresses only absent dates.

### Local links / 相对链接

The CLI and browser folder scan resolve `[label](relative/path.md)` from the containing note. Targets may be ordinary documents, images or directories outside the lint scope. Paths must match the spelling and case on disk. Fragments and query strings are stripped for existence checks. URL schemes, absolute paths, anchor-only links and links in code examples are skipped. Link checks use the supplied tree, including its archived targets.

Loose browser selections expose filenames only. Selecting multiple files checks links against those names as one folder. A missing target is reported as unavailable in the selection. Pick the containing folder to verify nested paths. A single loose file or pasted note has no browser link check. 浏览器需要目录结构才能完整验证链接，整库检查请直接选文件夹。

## Single-file gate / 单文件门禁

```sh
python memory_lint.py --hook-file AGENTS.md
python memory_lint.py . --hook-file memory/preferences.md --strict
```

Run this command from a pre-write or pre-commit hook for each candidate file. It reads the on-disk content, checks only that file, and prints the blocking findings with their fixes. Pass the project directory as the positional argument to set the link boundary. For a direct file without an explicit root, the CLI uses the current directory when it contains the file, or the file’s parent otherwise. Run a folder scan to catch cross-file heading drift.

| Exit | Meaning |
| --- | --- |
| `0` | No errors. Warnings pass in normal mode. |
| `1` | At least one error, or at least one warning under `--strict`. |
| `2` | Invalid arguments, a read/write failure or a note changed during stamping. |

Each scanned file starts at 100 points. An error costs 15 and a warning costs 5, with a floor of zero per file. The overall score is the rounded mean of file scores. Empty scans report zero files and a JSON `null` score. JSON includes the scan date, counts and ordered findings. Filters in the browser affect the view only, so an export always includes every finding.

## Checks and upkeep / 维护

```sh
python -m unittest discover -s tests -v
```

Tests use `unittest` and run offline. They verify that the embedded browser policy matches the standalone CLI. With Node.js on PATH the suite compares reports, repair prompts and stamped previews from both engines in English and Chinese. [Test suite](tests/test_memory_lint.py)

Set `CHROME_BIN` to a Chrome or Chromium executable to include the optional offline browser regression in the same command. It uses a temporary profile, synthetic notes and simulated copy/download actions. 设置 `CHROME_BIN` 为 Chrome 或 Chromium 可执行文件路径后，同一命令还会验证筛选、导入失败、切换来源和粘贴时的操作状态。该测试使用临时配置和模拟笔记，不读写系统剪贴板。

Keep upkeep small. When a check flags a useful note, keep a tiny example and tune the rule against it. 遇到误报时，留一小段能复现的样例就够了。 MIT licensed. [License](LICENSE)
