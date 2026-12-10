#!/usr/bin/env python3
"""Offline hygiene checks for AI instructions and long-term memory notes."""

from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
import json
import os
from pathlib import Path, PurePosixPath
import re
import sys
import tempfile
import unicodedata
from urllib.parse import unquote


# The offline page embeds a snapshot of this policy. The tests check equality.
POLICY = {
    "defaults": {"max_bytes": 4000, "hard_bytes": 16000, "max_age": 90,
                 "stub_bytes": 600, "error_cost": 15, "warn_cost": 5},
    "ignore": ["archive", "cold", ".git", "node_modules"],
    "cold": ["archive", "cold"],
    "directories": ["memory", "memories", "rules", ".claude", ".cursor", ".agents"],
    "names": ["claude.md", "agents.md", "gemini.md", ".cursorrules", ".windsurfrules"],
    "project_docs": ["readme.md", "contributing.md", "license", "license.md", "license.txt"],
    "status_docs": ["status", "project-status", "project_status", "todo", "changelog",
                    "项目状态", "待办", "待办事项", "变更日志", "更新日志"],
    "logs": ["changelog", "变更日志", "更新日志"],
    "patterns": {
        "checkbox": r"^\s*(?:>\s*)*(?:[-+*]|[0-9]+[.)])[ \t]+\[ \](?:[ \t]|$)",
        "status": (r"待上线|待验收|进行中|待处理|尚未完成|下周上线|等待拍板|"
                   r"(?<![a-z0-9_])(?:wip|in progress|pending deployment|waiting for approval)"
                   r"(?![a-z0-9_])|(?<![a-z0-9_])(?:todo|fixme)[ \t]*[:：]"),
        "patch": (r"^(?:(?:更新说明|补充说明|修正记录|更新日志|变更日志|changelog)"
                  r"(?:$|[ \t]*[:：（(—–]|[ \t]+(?:-|[0-9]{4}))|(?:更新|updates?)[ \t:：（(\[-]*[0-9]{4}[-/.][0-9]{1,2}"
                  r"|[0-9]{4}(?:[-/.年][0-9]{1,2}){1,2}日?[ \t:：—-]*(?:更新|补充|修正|updates?))"),
        "stub": (r"已迁移至|搬到了|见新路径|已归档至|(?<![a-z0-9_])"
                 r"(?:moved to|migrated to|see new location|deprecated,[ \t]*use)(?![a-z0-9_])"),
        "verified": (r"(?<![a-z0-9_])(?:last_verified|verified|reviewed|核对日期)"
                     r"[ \t]*[*_]{0,2}[:：][ \t]*[*_]{0,2}[ \t]*['\"]?"
                     r"([0-9]{4}-[0-9]{2}-[0-9]{2})(?![a-z0-9_-])"),
        "ttl": r"(?<![a-z0-9_])(?:ttl|有效期)[ \t]*[:：][ \t]*['\"]?([0-9]{1,6})[ \t]*(?:days?(?![a-z])|d(?![a-z])|天)",
        "category": r"(?<![a-z0-9_])(?:category|类别|分类)[ \t]*[:：][ \t]*['\"]?([a-zA-Z\u3400-\u9fff]+)",
        "heading": r"^ {0,3}#{1,6}[ \t]+(.+?)\s*$",
        "setext": r"^ {0,3}(?:={3,}|-{3,})[ \t]*$",
        "rule_title": r"^(?:[-*+][ \t]+)?(?:\*\*|__)?(?:rule|规则)[ \t]*(?:[0-9]+[ \t]*)?[:：][ \t]*(.+?)(?:\*\*|__)?[ \t]*$",
        "strike": r"~~[^~\r\n]+?~~",
        "link": r"(?<!\\)\[(?:\\.|[^\[\]\\]|\[[^\[\]]*\])*\]\([ \t]*",
        "title": r"""^[ \t]+(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|\((?:\\.|[^)\\])*\))[ \t]*\)""",
    },
    "categories": [
        [30, ["temp", "temporary", "transient", "临时", "临时事实", "短期"]],
        [90, ["pointer", "pointers", "path", "paths", "指针", "路径", "索引"]],
        [180, ["preference", "preferences", "偏好", "用户偏好"]],
    ],
    # Each pair is [English, Chinese].
    "rules": {
        "MH001": {
            "title": ["Status leakage", "长期记忆混入任务状态"],
            "fix": ["Move the task to a status or to-do note. Keep the durable decision here.",
                    "把任务移到状态或待办笔记，这里只保留长期有效的决定。"],
        },
        "MH002": {
            "title": ["Append-only patches", "追加补丁堆积"],
            "fix": ["Rewrite the original passage with the current rule. Keep its history in a changelog.",
                    "把现行规则写回原段落，将变更历史移到更新日志。"],
        },
        "MH003": {
            "title": ["Redirect stub", "迁移后遗留的空指针"],
            "fix": ["Update incoming links to the destination, then retire the stub.",
                    "将引用改到新位置，确认后移除占位笔记。"],
        },
        "MH004": {
            "title": ["Oversized context", "上下文文件过大"],
            "fix": ["Split independent topics into focused notes and link them from a short index.",
                    "按独立主题拆分笔记，并用简短索引链接到各篇。"],
        },
        "MH005": {
            "title": ["Verification date", "核对日期缺失或过期"],
            "fix": ["Check the source, then record the actual verification date and a suitable TTL.",
                    "查证原始来源，再写下实际核对日期及合适的有效期。"],
        },
        "MH006": {
            "title": ["Broken relative link", "本地相对链接失效"],
            "fix": ["Correct the relative path or include its target in the scanned tree.",
                    "修正相对路径，或将目标文件纳入扫描目录。"],
        },
        "MH007": {
            "title": ["Duplicate rule heading", "规则标题重复"],
            "fix": ["Compare the two sections. Merge shared rules or give distinct rules specific titles.",
                    "对照两处内容，合并共同规则，或给不同规则起更具体的标题。"],
        },
    },
    "messages": {
        "task": ["An open task appears in long-term instructions.", "长期指令中出现未完成的任务。"],
        "status": ["This line records work in progress.", "这行记录了会随进度变化的状态。"],
        "patch": ["An update block appends a revision to the note.", "这段更新将修订追加在笔记里。"],
        "strike": ["Multiple struck-out passages retain superseded text.", "多处删除线保留了已失效的内容。"],
        "stub": ["This short note redirects to a new location.", "这篇短笔记指向了迁移后的位置。"],
        "bytes": ["{size} UTF-8 bytes (≈{tokens} tokens), above the {limit}-byte limit.",
                  "共 {size} 个 UTF-8 字节（约 {tokens} 个 token），超过 {limit} 字节阈值。"],
        "missing": ["This note has no verification date.", "这篇笔记缺少核对日期。"],
        "expired": ["Last checked {date}, {age} days ago (TTL {ttl} days).",
                    "上次核对为 {date}，距今 {age} 天，有效期为 {ttl} 天。"],
        "invalid": ["{date} is not a valid calendar date.", "{date} 不是有效的日历日期。"],
        "future": ["{date} is later than the scan date.", "{date} 晚于扫描日期。"],
        "link": ["Target missing or outside the scan root: {target}", "目标缺失或超出扫描根目录：{target}"],
        "selection": ["Target unavailable in the selected files: {target}", "所选文件中找不到目标：{target}"],
        "heading": ["First occurrence at {source}, line {line_ref}.", "首次出现于 {source} 第 {line_ref} 行。"],
    },
}

RX = {key: re.compile(pattern, re.IGNORECASE | re.ASCII)
      for key, pattern in POLICY["patterns"].items()}
DEFAULTS = POLICY["defaults"]
REPORT_STAMP = "<!-- Generated by memory-hygiene -->"


@dataclass
class Options:
    today: date = field(default_factory=date.today)
    max_bytes: int = DEFAULTS["max_bytes"]
    hard_bytes: int = DEFAULTS["hard_bytes"]
    max_age: int = DEFAULTS["max_age"]
    missing_date: bool = True
    all_md: bool = False
    lang: str = "en"
    ignore: tuple[str, ...] = tuple(POLICY["ignore"])


def candidate(path: str) -> bool:
    name = path.rsplit("/", 1)[-1].lower()
    return (name.endswith((".md", ".mdc", ".txt")) or name in POLICY["names"]
            or name in POLICY["project_docs"])


def scoped(path, root_name, lines, explicit, all_md):
    parts = [root_name.lower(), *path.lower().split("/")]
    name = parts[-1]
    return (explicit or name in POLICY["names"] or name.endswith(".mdc")
            or name == "copilot-instructions.md" and parts[-2] == ".github"
            or any(p in POLICY["directories"] for p in parts[:-1])
            or all_md and (name.endswith(".md") or name in POLICY["project_docs"])
            or name.endswith(".md") and any(RX["verified"].search(line) for line in lines))


def visible_lines(text):
    """Mask code for matching while preserving source line numbers and headings."""
    original = re.split(r"\r\n|\r|\n", text.removeprefix("\ufeff"))
    visible = []
    fence = ""
    fence_depth = list_indent = 0
    for line in original:
        quote = re.match(r"^(?: {0,3}>[ \t]?)+", line)
        depth = quote[0].count(">") if quote else 0
        body = line[quote.end():] if quote else line
        if depth < fence_depth:
            fence = ""
        if fence:
            if body.startswith(" " * list_indent):
                body = body[list_indent:]
        else:
            item = re.match(r"^ {0,3}(?:[-+*]|[0-9]{1,9}[.)])[ \t]+(?=[`~]{3})", body)
            list_indent = item.end() if item else 0
            body = body[list_indent:]
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", body)
        if fence:
            if depth == fence_depth and marker and marker[1].startswith(fence) and not marker[2].strip():
                fence = ""
            visible.append("")
        elif marker and (marker[1][0] == "~" or "`" not in marker[2]):
            fence = marker[1]
            fence_depth = depth
            visible.append("")
        else:
            visible.append(re.sub(r"(?<!`)(`+)(?!`).*?(?<!`)\1(?!`)", " ", line))
    return original, visible


def heading_key(title):
    title = unicodedata.normalize("NFKC", title).lower()
    return "".join(c if c.isalnum() else " " for c in title).split()


def note_titles(original, lines):
    titles = {}
    front_end = -1
    if lines[0].strip() == "---":
        front_end = next((i for i in range(1, len(lines)) if lines[i].strip() in ("---", "...")), -1)
    for i, line in enumerate(lines):
        if not line.strip() or i <= front_end:
            continue
        atx = RX["heading"].match(original[i])
        if atx:
            title = atx[1]
        elif (i + 1 < len(lines) and RX["setext"].match(lines[i + 1])
              and not re.match(r"^(?: {4}|\t|\s*[-*+>#<]|\s*[0-9]+[.)]\s)", line)):
            title = original[i].strip()
        else:
            rule = RX["rule_title"].match(line.strip())
            if not rule:
                continue
            title = original[i].strip()
        rule = RX["rule_title"].match(title)
        titles[i + 1] = rule[1] if rule else title
    return titles


def ttl_for(path, lines, title, fallback):
    metadata = "\n".join(lines)
    explicit = RX["ttl"].search(metadata)
    if explicit:
        return int(explicit[1])
    category = RX["category"].search(metadata)
    # Infer only from whole path/title words, never incidental prose.
    clues = [category[1].lower()] if category else heading_key(path + " " + title)
    for days, names in POLICY["categories"]:
        if any(word in names for word in clues):
            return days
    return fallback


def link_destinations(line):
    """Yield inline Markdown destinations, balancing parentheses and optional titles."""
    end = 0
    for match in RX["link"].finditer(line):
        if match.start() < end:
            continue
        start = i = match.end()
        angled = line[i:i + 1] == "<"
        if angled:
            start = i = i + 1
        depth = 0
        while i < len(line):
            char = line[i]
            if char == "\\" and i + 1 < len(line):
                i += 2
                continue
            if angled:
                if char == ">":
                    break
            elif char == "(":
                depth += 1
            elif char == ")" and depth:
                depth -= 1
            elif char == ")" or char.isspace():
                break
            i += 1
        if i == len(line) or depth:
            continue
        tail = line[i + int(angled):]
        close = re.match(r"^[ \t]*\)", tail) or RX["title"].match(tail)
        if close:
            end = i + int(angled) + close.end()
            yield re.sub(r"\\([\\()\[\] <>#])", r"\1", line[start:i])


def relative_key(source, target):
    """None denotes a non-local URL, False denotes an escape from the scan root."""
    local = re.split(r"[?#]", target, maxsplit=1)[0]
    if not local or re.match(r"^(?:[a-zA-Z][a-zA-Z0-9+.-]*:|[/\\])", local):
        return None
    decoded = unquote(local).replace("\\", "/")
    if decoded.startswith("/") or "\0" in decoded:
        return False
    parts = source.split("/")[:-1]
    for part in decoded.split("/"):
        if part == "..":
            if not parts:
                return False
            parts.pop()
        elif part not in ("", "."):
            parts.append(part)
    return "/".join(parts)


def scan_note(path, size, options, original, lines, headings, exists, root_name, cold_root):
    findings = []
    language = int(options.lang == "zh")

    def add(rule, severity, line, key, **values):
        info = POLICY["rules"][rule]
        findings.append({
            "rule_id": rule, "severity": severity, "file": path, "line": line,
            "title": info["title"][language],
            "excerpt": original[line - 1].strip()[:180],
            "message": POLICY["messages"][key][language].format(**values),
            "fix": info["fix"][language],
        })

    name = path.rsplit("/", 1)[-1].lower()
    stem = name.rsplit(".", 1)[0]
    cold = cold_root or any(p.lower() in POLICY["cold"] for p in PurePosixPath(path).parts[:-1])
    status_exempt = cold or stem in POLICY["status_docs"]
    check_date = options.all_md or name not in POLICY["project_docs"]
    limit = options.hard_bytes if size > options.hard_bytes else options.max_bytes
    if size > limit:
        severity = "error" if size > options.hard_bytes else "warn"
        add("MH004", severity, 1, "bytes", size=size, tokens=(size + 3) // 4, limit=limit)

    strikes = 0
    stub_found = False
    has_date = False
    titles = note_titles(original, lines)
    ttl = ttl_for(root_name + "/" + path, lines, next(iter(titles.values()), ""), options.max_age)
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        if not status_exempt:
            if RX["checkbox"].search(line):
                add("MH001", "error", number, "task")
            elif RX["status"].search(line):
                add("MH001", "warn", number, "status")

        heading = RX["heading"].match(line)
        label = (heading[1] if heading else line).strip()
        label = re.sub(r"^(?:>\s*|[-*+]\s+)", "", label)
        label = re.sub(r"^(\*\*|__)(.+?)\1", r"\2", label).strip(" \t*#")
        count = len(RX["strike"].findall(line))
        if stem not in POLICY["logs"]:
            if RX["patch"].match(label):
                add("MH002", "warn", number, "patch")
            elif strikes < 2 <= strikes + count:
                add("MH002", "warn", number, "strike")
        strikes += count
        if size < DEFAULTS["stub_bytes"] and not stub_found and RX["stub"].search(line):
            add("MH003", "error", number, "stub")
            stub_found = True
        if check_date:
            for marker in RX["verified"].finditer(line):
                has_date = True
                value = marker[1]
                try:
                    age = (options.today - date.fromisoformat(value)).days
                except ValueError:
                    add("MH005", "warn", number, "invalid", date=value)
                    continue
                if age > ttl:
                    add("MH005", "warn", number, "expired", date=value, age=age, ttl=ttl)
                elif age < 0:
                    add("MH005", "warn", number, "future", date=value)

        if exists is not None:
            for target in link_destinations(line):
                key = relative_key(path, target)
                if key is False or (key is not None and not exists(key)):
                    add("MH006", "error", number, "link", target=target)
        if number in titles:
            key = " ".join(heading_key(titles[number]))
            if key:
                if key in headings:
                    first_path, first_line = headings[key]
                    add("MH007", "warn", number, "heading", source=first_path, line_ref=first_line)
                else:
                    headings[key] = (path, number)
    if check_date and not has_date and options.missing_date:
        add("MH005", "warn", 1, "missing")
    return sorted(findings, key=lambda f: (f["line"], f["rule_id"]))


def paths_under(root, ignore):
    def fail(exc):
        raise exc

    for base, dirs, files in os.walk(root, onerror=fail):
        base = Path(base)
        dirs[:] = [d for d in dirs if d.lower() not in ignore and not is_link(base / d)]
        for name in files:
            path = base / name
            if candidate(name) and not is_link(path) and path.is_file():
                yield path


def is_link(path):
    # Directory junctions on Windows can also leave the selected tree.
    return path.is_symlink() or bool(getattr(path.lstat(), "st_file_attributes", 0) & 0x400)


def scan(input_path, options, *, root=None, excluded=()):
    path = Path(input_path).resolve(strict=True)
    direct = path.is_file()
    if root is not None:
        root = Path(root).resolve(strict=True)
        if not root.is_dir() or not path.is_relative_to(root):
            raise ValueError("the hook file must be inside the specified root directory")
    elif direct:
        cwd = Path.cwd().resolve()
        root = cwd if path.is_relative_to(cwd) else path.parent
    else:
        root = path
    if not direct and not path.is_dir():
        raise ValueError("expected a regular file or a directory")
    excluded = {Path(p).resolve() for p in excluded}
    if path in excluded:
        raise ValueError("report paths must differ from the input path")
    if direct and not candidate(path.name):
        raise ValueError("expected a Markdown, text or supported instruction file")
    if direct:
        sources = [path]
    elif root.name.lower() in options.ignore:
        sources = []
    else:
        sources = sorted(paths_under(root, options.ignore),
                         key=lambda p: p.relative_to(root).as_posix())

    children = {}

    def exists(key):
        parent = root
        try:
            # Require portable spelling even on case-insensitive filesystems.
            for part in PurePosixPath(key).parts:
                if parent not in children:
                    children[parent] = {p.name for p in parent.iterdir()}
                if part not in children[parent]:
                    return False
                parent = (parent / part).resolve(strict=True)
                if not parent.is_relative_to(root):
                    return False
            return True
        except (FileNotFoundError, NotADirectoryError, RuntimeError, ValueError):
            return False

    findings = []
    headings = {}
    scores = []
    cold_root = any(p.lower() in POLICY["cold"] for p in root.parts)
    for source in sources:
        relative = source.relative_to(root).as_posix()
        known = scoped(relative, root.name, (), direct, options.all_md)
        if not known and not relative.lower().endswith(".md"):
            continue
        data = source.read_bytes()
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValueError(f"{relative}: invalid UTF-8 at byte {exc.start}") from exc
        if source in excluded and REPORT_STAMP in text.split("\n", 4)[:4]:
            continue
        original, lines = visible_lines(text)
        if not known and not scoped(relative, root.name, lines, direct, options.all_md):
            continue
        if source in excluded:
            raise ValueError(f"report destination would overwrite an input note: {relative}")
        issues = scan_note(relative, len(data), options, original, lines, headings, exists, root.name, cold_root)
        counts = Counter(item["severity"] for item in issues)
        scores.append(max(0, 100 - counts["error"] * DEFAULTS["error_cost"]
                          - counts["warn"] * DEFAULTS["warn_cost"]))
        findings.extend(issues)
    counts = Counter(item["severity"] for item in findings)
    n = len(scores)
    return {"today": options.today.isoformat(), "files_scanned": n,
            "score": (2 * sum(scores) + n) // (2 * n) if n else None,
            "errors": counts["error"], "warnings": counts["warn"], "findings": findings}


def summary(report, lang):
    n, score = report["files_scanned"], report["score"]
    if not n:
        return ("没有匹配的笔记。可启用 --all-md 扫描 Markdown 知识库。" if lang == "zh"
                else "No matching notes. Use --all-md to scan a Markdown vault.")
    errors, warnings = report["errors"], report["warnings"]
    if lang == "zh":
        return f"健康评分 {score}/100 · {n} 个文件 · {errors} 个错误 · {warnings} 个警告"
    return f"Hygiene Score {score}/100 · Files {n} · Errors {errors} · Warnings {warnings}"


def code_span(value):
    value = " ".join(value.splitlines())
    fence = "`" * (1 + max((len(s) for s in re.findall(r"`+", value)), default=0))
    return f"{fence} {value} {fence}"


def markdown_report(report, lang="en"):
    zh = lang == "zh"
    title = "记忆卫生检查报告" if zh else "Memory hygiene report"
    lines = [f"# {title}", "", REPORT_STAMP, "", report["today"], "", summary(report, lang), ""]
    for item in report["findings"]:
        severity = item["severity"]
        if zh:
            severity = "错误" if severity == "error" else "警告"
        lines.extend([f"## {item['rule_id']} · {item['title']} ({severity})", "",
                      code_span(f"{item['file']}:{item['line']}"), "",
                      code_span(item["message"]), ""])
        if item["excerpt"]:
            lines.extend([f"> {code_span(item['excerpt'])}", ""])
        lines.extend([item["fix"], ""])
    return "\n".join(lines)


def write_report(path, content):
    path = Path(path)
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
            temp_path = Path(temp.name)
            temp.write(content.encode("utf-8"))
        temp_path.replace(path)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def terminal(report, lang, hook, strict):
    zh = lang == "zh"
    issues = report["findings"]
    if hook:
        issues = [f for f in issues if strict or f["severity"] == "error"]
        if zh:
            print("检查未通过" if issues else "检查通过")
        else:
            print("Hook rejected" if issues else "Hook passed")
    else:
        print(summary(report, lang))
    for item in issues:
        severity = item["severity"]
        if zh:
            severity = "错误" if severity == "error" else "警告"
        print(f"{item['file']}:{item['line']}  {severity} {item['rule_id']}  {item['message']}")
        if not hook and item["excerpt"]:
            print("  |", item["excerpt"])
        print("  ", item["fix"])


def iso_day(value):
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise argparse.ArgumentTypeError("expected YYYY-MM-DD")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", nargs="?", type=Path, help="file or scan root")
    parser.add_argument("--hook-file", type=Path, metavar="FILE",
                        help="gate a single file, optionally under a positional root")
    parser.add_argument("--out", type=Path, metavar="REPORT.md", help="write a Markdown report")
    parser.add_argument("--json", type=Path, metavar="REPORT.json", help="write a JSON report")
    parser.add_argument("--all-md", action="store_true", help="include ordinary Markdown documents")
    parser.add_argument("--max-bytes", type=int, default=DEFAULTS["max_bytes"], help="size warning threshold")
    parser.add_argument("--hard-bytes", type=int, default=DEFAULTS["hard_bytes"], help="size error threshold")
    parser.add_argument("--max-age", type=int, default=DEFAULTS["max_age"], help="fallback TTL in days")
    parser.add_argument("--no-missing-date", action="store_true", help="suppress missing-date warnings")
    parser.add_argument("--today", type=iso_day, default=date.today(), help="scan date (YYYY-MM-DD)")
    parser.add_argument("--ignore-dir", default=",".join(POLICY["ignore"]), help="comma-separated directory names")
    parser.add_argument("--strict", action="store_true", help="fail on warnings too")
    parser.add_argument("--lang", choices=("en", "zh"), default="en", help="language for findings and reports")
    args = parser.parse_args(argv)
    if not (args.path or args.hook_file):
        parser.error("supply a path or --hook-file FILE")
    if not 0 <= args.max_bytes <= args.hard_bytes or args.max_age < 0:
        parser.error("require 0 <= max-bytes <= hard-bytes and max-age >= 0")
    options = Options(today=args.today, max_bytes=args.max_bytes, hard_bytes=args.hard_bytes,
                      max_age=args.max_age, missing_date=not args.no_missing_date, all_md=args.all_md,
                      lang=args.lang, ignore=tuple(s.strip().lower() for s in args.ignore_dir.split(",") if s.strip()))
    try:
        outputs = [p.resolve() for p in (args.out, args.json) if p]
        if len(set(outputs)) != len(outputs):
            raise ValueError("Markdown and JSON reports need distinct output paths")
        if args.hook_file and not args.hook_file.is_file():
            raise ValueError("--hook-file requires an existing regular file")
        report = scan(args.hook_file or args.path, options, root=args.path if args.hook_file else None,
                      excluded=outputs)
        if args.out:
            write_report(args.out, markdown_report(report, args.lang))
        if args.json:
            write_report(args.json, json.dumps(report, ensure_ascii=False, indent=2) + "\n")
        terminal(report, args.lang, bool(args.hook_file), args.strict)
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"memory-hygiene: {exc}", file=sys.stderr)
        return 2
    return int(bool(report["errors"] or args.strict and report["warnings"]))


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding=None if stream.isatty() else "utf-8", errors="backslashreplace")
    sys.exit(main())
