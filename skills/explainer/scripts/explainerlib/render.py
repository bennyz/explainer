"""Render parsed explainer blocks into one self-contained HTML page.

Every code-bearing block is grounded in git: the renderer pulls the real
hunks/lines itself and verifies that every note points at a line that is
actually shown. Problems are reported with the source line in explainer.md and
a concrete fix.
"""

from __future__ import annotations

import datetime as _dt
import difflib
import html
import json
import os
import re

from . import highlight, icons, markdown
from .gitdiff import FileChange, Hunk, Line, Range, Repo, file_hunks, parse_hunks, read_blob
from .parse import Doc, Problem

ASSETS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")
MAX_LINES = 150


def esc(s: object) -> str:
    return html.escape("" if s is None else str(s), quote=True)


def _asset(name: str) -> str:
    with open(os.path.join(ASSETS, name), encoding="utf-8") as f:
        return f.read()


def _ranges(nums: list[int]) -> str:
    nums = sorted(set(n for n in nums if n is not None))
    if not nums:
        return "none"
    out, start, prev = [], nums[0], nums[0]
    for n in nums[1:]:
        if n == prev + 1:
            prev = n
            continue
        out.append(f"{start}-{prev}" if start != prev else str(start))
        start = prev = n
    out.append(f"{start}-{prev}" if start != prev else str(start))
    return ", ".join(out)




class Ctx:
    def __init__(self, doc: Doc, repo: Repo | None, rng: Range | None, changes: list[FileChange], src_name: str):
        self.doc = doc
        self.repo = repo
        self.rng = rng
        self.changes = changes
        self.by_path = {c.path: c for c in changes}
        self.by_old = {c.old_path: c for c in changes if c.old_path}
        self.problems: list[Problem] = []
        self.src_name = src_name
        self.ids: set[str] = set()
        self.file_targets: dict[str, str] = {}
        self.toc: list[tuple[str, str]] = []
        self.md = markdown.MdContext(self.code_link)
        self.counts = {"wireframe": 0, "model": 0, "api": 0, "diagram": 0, "files": 0, "keytabs": 0, "diff": 0, "code": 0}
        self._hcache: dict[tuple, list[Hunk]] = {}

    # -- problems ---------------------------------------------------------
    def error(self, line: int, msg: str) -> None:
        self.problems.append(Problem(line, "error", msg))

    def warn(self, line: int, msg: str) -> None:
        self.problems.append(Problem(line, "warning", msg))

    # -- ids and links ------------------------------------------------------
    def new_id(self, base: str) -> str:
        base = re.sub(r"[^\w-]+", "-", base).strip("-").lower()[:48] or "block"
        bid, n = base, 2
        while bid in self.ids:
            bid, n = f"{base}-{n}", n + 1
        self.ids.add(bid)
        return bid

    def code_link(self, code: str) -> str | None:
        path = re.sub(r"(:\d+(-\d+)?|#L\d+.*)$", "", code.strip())
        if path in self.file_targets:
            return "#" + self.file_targets[path]
        if path in self.by_path:
            return "#f-" + markdown.slugify(path)
        return None

    def change_for(self, path: str | None) -> FileChange | None:
        if not path:
            return None
        p = path.strip().removeprefix("./")
        return self.by_path.get(p) or self.by_old.get(p)

    def suggest_paths(self, path: str) -> str:
        names = [c.path for c in self.changes]
        close = difflib.get_close_matches(path, names, n=3, cutoff=0.4)
        if not close:
            base = os.path.basename(path)
            close = [n for n in names if os.path.basename(n) == base][:3]
        if close:
            return " Did you mean: " + ", ".join(f"`{c}`" for c in close) + "?"
        if names:
            return " Changed files: " + ", ".join(f"`{n}`" for n in names[:8]) + ("…" if len(names) > 8 else "")
        return ""

    def hunks(self, fc: FileChange, context, ignore_ws: bool) -> list[Hunk]:
        key = (fc.path, str(context), ignore_ws)
        if key not in self._hcache:
            assert self.repo and self.rng
            if context == "function":
                h = file_hunks(self.repo, self.rng, fc, 3, function_context=True, ignore_ws=ignore_ws)
            elif context in ("all", "full"):
                h = file_hunks(self.repo, self.rng, fc, 100000, ignore_ws=ignore_ws)
            else:
                h = file_hunks(self.repo, self.rng, fc, int(context), ignore_ws=ignore_ws)
            self._hcache[key] = h
        return self._hcache[key]



# --------------------------------------------------------------------------
# code rendering helpers
# --------------------------------------------------------------------------


def code_html(text: str, lang: str, marks: list[tuple[int, int]] | None = None) -> str:
    toks = highlight.tokens(text, lang)
    if not marks:
        return "".join(f'<span class="tk-{c}">{esc(t)}</span>' if c else esc(t) for c, t in toks)
    flags = [False] * len(text)
    for a, b in marks:
        for k in range(max(a, 0), min(b, len(text))):
            flags[k] = True
    out = []
    pos = 0
    for c, t in toks:
        k = 0
        while k < len(t):
            f = flags[pos + k]
            e = k
            while e < len(t) and flags[pos + e] == f:
                e += 1
            piece = esc(t[k:e])
            if c:
                piece = f'<span class="tk-{c}">{piece}</span>'
            out.append(f"<mark>{piece}</mark>" if f else piece)
            k = e
        pos += len(t)
    return "".join(out)


_TOK = re.compile(r"\w+|\s+|[^\w\s]")


def intraline(a: str, b: str) -> tuple[list[tuple[int, int]] | None, list[tuple[int, int]] | None]:
    ta, tb = _TOK.findall(a), _TOK.findall(b)
    sm = difflib.SequenceMatcher(None, ta, tb, autojunk=False)
    if sm.ratio() < 0.35:
        return None, None
    oa, ob = [0], [0]
    for t in ta:
        oa.append(oa[-1] + len(t))
    for t in tb:
        ob.append(ob[-1] + len(t))
    ma, mb = [], []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        if i2 > i1 and "".join(ta[i1:i2]).strip():
            ma.append((oa[i1], oa[i2]))
        if j2 > j1 and "".join(tb[j1:j2]).strip():
            mb.append((ob[j1], ob[j2]))
    return ma or None, mb or None


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def resolve_notes(ctx: Ctx, notes: list[dict], lines: list[Line], fname: str):
    """Map notes onto shown lines. Returns ({(side, no): [(pin, text)]}, [general notes])."""
    anchored: dict[tuple[str, int], list[tuple[int, str]]] = {}
    general: list[str] = []
    pin = 0
    after_nums = [ln.new for ln in lines if ln.new is not None]
    for n in notes:
        text = n.get("text", "")
        nl = n.get("_line", 0)
        if text.strip().upper().startswith("TODO") or str(n.get("match", "")).upper().startswith("TODO"):
            ctx.error(nl, f"note still says TODO in `{fname}`: quote a short exact piece of a changed line, "
                          f"then say what it does (note \"code\": explanation), or delete the note")
            continue
        if "line" not in n and "match" not in n:
            general.append(text)
            continue
        side = n.get("side")
        target = None
        if "line" in n:
            no = n["line"]
            side = side or "after"
            hits = [ln for ln in lines if (ln.new == no if side == "after" else ln.old == no)]
            if hits:
                target = (side, no)
            else:
                shown = _ranges(after_nums if side == "after" else [ln.old for ln in lines if ln.old is not None])
                ctx.error(nl, f"note L{no} ({side}) is not in the shown part of `{fname}` (shown {side} lines: {shown}). "
                              f"Quote the code instead: note \"exact text\": ...")
                continue
        else:
            want = _norm(n["match"])
            if not want:
                general.append(text)
                continue
            order: list[tuple[str, Line]] = []
            if side in (None, "after"):
                order += [("after", ln) for ln in lines if ln.kind == "+"]
                order += [("after", ln) for ln in lines if ln.kind == " "]
            if side in (None, "before"):
                order += [("before", ln) for ln in lines if ln.kind == "-"]
            for cmp in (lambda a, b: a in b, lambda a, b: a.lower() in b.lower()):
                for sd, ln in order:
                    if cmp(want, _norm(ln.text)):
                        target = (sd, ln.new if sd == "after" else ln.old)
                        break
                if target:
                    break
            if not target:
                cands = {_norm(ln.text): ln for _, ln in order if ln.text.strip()}
                close = difflib.get_close_matches(want, list(cands), n=2, cutoff=0.5)
                hint = ""
                if close:
                    hint = " Closest shown lines: " + "; ".join(
                        f"\"{c[:70]}\" (L{cands[c].new or cands[c].old})" for c in close)
                ctx.error(nl, f"note text {n['match']!r} was not found in the shown lines of `{fname}`.{hint} "
                              "Copy a short exact piece of one changed line.")
                continue
        pin += 1
        anchored.setdefault(target, []).append((pin, text))
    return anchored, general


def _note_row(items: list[tuple[int, str]], ctx: Ctx, colspan: int) -> str:
    inner = "".join(
        f'<div class="ex-note"><span class="ex-pin">{p}</span><div class="ex-note-text">{markdown.inline(t, ctx.md)}</div></div>'
        for p, t in items
    )
    return f'<tr class="r-note"><td colspan="{colspan}">{inner}</td></tr>'


def _ln_cell(side: str, no: int | None, kind: str, pins: list[tuple[int, str]] | None, fname: str) -> str:
    if no is None:
        return f'<td class="ln {kind}"></td>'
    pin_html = "".join(f'<span class="ex-pin sm">{p}</span>' for p, _ in (pins or []))
    return f'<td class="ln {kind}" data-side="{side}" data-line="{no}" data-file="{esc(fname)}">{pin_html}{no}</td>'


def render_hunk_tables(ctx: Ctx, hunks: list[Hunk], lang: str, fname: str, anchored) -> tuple[str, str]:
    """Return (split_table_html, unified_table_html)."""
    marks: dict[int, list[tuple[int, int]] | None] = {}
    split_rows: list[str] = []
    uni_rows: list[str] = []
    run_d: list[Line] = []  # current run of removed lines
    run_a: list[Line] = []  # current run of added lines

    def pins(side: str, no: int | None):
        if no is None:
            return None
        return anchored.get((side, no))

    def note_rows(keys: list[tuple[str, int | None]], colspan: int) -> str:
        return "".join(_note_row(anchored[k], ctx, colspan) for k in keys if k in anchored)

    prev: Hunk | None = None
    for h in hunks:
        hidden = (h.new_start - prev.new_end - 1) if prev else (h.new_start - 1)
        if hidden > 0 or h.section:
            label = f"⋯ {hidden} unchanged line{'s' if hidden != 1 else ''}" if hidden > 0 else "⋯"
            sec = f' <span class="sec">{esc(h.section)}</span>' if h.section else ""
            split_rows.append(f'<tr class="r-gap"><td colspan="4">{label}{sec}</td></tr>')
            uni_rows.append(f'<tr class="r-gap"><td colspan="3">{label}{sec}</td></tr>')
        prev = h

        def flush():
            """Pair a run of -/+ lines side by side and mark the changed words."""
            for k in range(max(len(run_d), len(run_a))):
                d = run_d[k] if k < len(run_d) else None
                a = run_a[k] if k < len(run_a) else None
                if d and a:
                    md, ma = intraline(d.text, a.text)
                    marks[id(d)], marks[id(a)] = md, ma
                left = (_ln_cell("before", d.old, "del", pins("before", d.old), fname)
                        + f'<td class="cd del">{code_html(d.text, lang, marks.get(id(d)))}</td>') if d else '<td class="ln empty"></td><td class="cd empty"></td>'
                right = (_ln_cell("after", a.new, "add", pins("after", a.new), fname)
                         + f'<td class="cd add">{code_html(a.text, lang, marks.get(id(a)))}</td>') if a else '<td class="ln empty"></td><td class="cd empty"></td>'
                split_rows.append(f'<tr class="r-chg">{left}{right}</tr>')
                split_rows.append(note_rows([("before", d.old if d else None), ("after", a.new if a else None)], 4))
            for d in run_d:
                uni_rows.append(
                    f'<tr class="r-del">{_ln_cell("before", d.old, "del", pins("before", d.old), fname)}<td class="ln del"></td>'
                    f'<td class="cd del">{code_html(d.text, lang, marks.get(id(d)))}</td></tr>'
                )
                uni_rows.append(note_rows([("before", d.old)], 3))
            for a in run_a:
                uni_rows.append(
                    f'<tr class="r-add"><td class="ln add"></td>{_ln_cell("after", a.new, "add", pins("after", a.new), fname)}'
                    f'<td class="cd add">{code_html(a.text, lang, marks.get(id(a)))}</td></tr>'
                )
                uni_rows.append(note_rows([("after", a.new)], 3))
            run_d.clear()
            run_a.clear()

        for ln in h.lines:
            if ln.kind == " ":
                flush()
                code = code_html(ln.text, lang)
                p_after = pins("after", ln.new)
                split_rows.append(
                    f'<tr class="r-ctx">{_ln_cell("before", ln.old, "", None, fname)}<td class="cd">{code}</td>'
                    f'{_ln_cell("after", ln.new, "", p_after, fname)}<td class="cd">{code}</td></tr>'
                )
                split_rows.append(note_rows([("after", ln.new)], 4))
                uni_rows.append(
                    f'<tr class="r-ctx">{_ln_cell("before", ln.old, "", None, fname)}{_ln_cell("after", ln.new, "", p_after, fname)}'
                    f'<td class="cd">{code}</td></tr>'
                )
                uni_rows.append(note_rows([("after", ln.new)], 3))
            elif ln.kind == "-":
                if run_a:
                    flush()
                run_d.append(ln)
            else:
                run_a.append(ln)
        flush()

    split = ('<table class="ex-code ex-split"><colgroup><col class="c-ln"><col class="c-cd"><col class="c-ln"><col class="c-cd"></colgroup>'
             f'<tbody>{"".join(split_rows)}</tbody></table>')
    uni = ('<table class="ex-code ex-unified"><colgroup><col class="c-ln"><col class="c-ln"><col class="c-cd"></colgroup>'
           f'<tbody>{"".join(uni_rows)}</tbody></table>')
    return split, uni


def _file_head(fc: FileChange | None, path: str, extra: str = "") -> str:
    d, b = os.path.split(path)
    dir_html = f'<span class="dir">{esc(d)}/</span>' if d else ""
    badge = ""
    stat = ""
    ren = ""
    if fc:
        letter = {"added": "A", "removed": "D", "renamed": "R", "modified": "M"}[fc.change]
        badge = f'<span class="ex-badge ch-{fc.change}" title="{fc.change}">{letter}</span>'
        if fc.binary:
            stat = '<span class="ex-stat">binary</span>'
        else:
            stat = f'<span class="ex-stat"><span class="a">+{fc.added}</span> <span class="d">−{fc.deleted}</span></span>'
        if fc.old_path:
            ren = f'<span class="ex-renamed">from {esc(fc.old_path)}</span>'
    return (f'<div class="ex-filehead">{badge}<span class="ex-path">{dir_html}<b>{esc(b)}</b></span>{ren}{stat}'
            f'<span class="ex-spacer"></span>{extra}</div>')


# --------------------------------------------------------------------------
# block renderers
# --------------------------------------------------------------------------


def r_markdown(ctx: Ctx, b: dict, top: bool) -> str:
    text = b.get("md", "")
    for k, line in enumerate(str(text).split("\n")):
        if re.match(r"^\s*(?:[-*>]\s*)?TODO\b", line):
            ctx.error(b.get("_line", 0) + k, f"prose still has a TODO line: {line.strip()[:70]!r}. Replace it with real text or delete it")
    before = len(ctx.md.headings)
    out = markdown.render(text, ctx.md, (2,) if top else ())
    for _, hid, title in ctx.md.headings[before:]:
        ctx.toc.append((hid, title))
    return f'<div class="ex-md">{out}</div>'


def _stat_bar(a: int, d: int) -> str:
    total = a + d
    if total == 0:
        return '<span class="ex-bar"></span>'
    blocks = 5
    na = round(blocks * a / total)
    if a and na == 0:
        na = 1
    if d and na == blocks:
        na = blocks - 1
    return '<span class="ex-bar">' + '<i class="a"></i>' * na + '<i class="d"></i>' * (blocks - na) + "</span>"


def r_files(ctx: Ctx, b: dict, top: bool) -> str:
    ctx.counts["files"] += 1
    notes: dict[str, str] = b.get("notes", {})
    note_lines: dict[str, int] = b.get("_note_lines", {})
    for path, note in notes.items():
        if not ctx.change_for(path):
            ctx.error(note_lines.get(path, b["_line"]), f"```files lists `{path}` but it is not in this diff.{ctx.suggest_paths(path)}")
        if note.upper().startswith("TODO"):
            ctx.error(note_lines.get(path, b["_line"]), f"file note for `{path}` still says TODO; write a short note or remove the note text")
    files = ctx.changes
    if not files:
        ctx.warn(b["_line"], "no changed files found for this range")
    tree: dict = {}
    for fc in files:
        parts = fc.path.split("/")
        node = tree
        for p in parts[:-1]:
            node = node.setdefault(p + "/", {})
        node[parts[-1]] = fc

    def compress(name: str, node: dict) -> tuple[str, dict]:
        while len(node) == 1:
            (k, v), = node.items()
            if isinstance(v, dict):
                name, node = name + k, v
            else:
                break
        return name, node

    def stats(node: dict) -> tuple[int, int]:
        a = d = 0
        for v in node.values():
            if isinstance(v, dict):
                x, y = stats(v)
                a, d = a + x, d + y
            else:
                a, d = a + v.added, d + v.deleted
        return a, d

    def walk(node: dict) -> str:
        items = sorted(node.items(), key=lambda kv: (not isinstance(kv[1], dict), kv[0].lower()))
        out = []
        for name, v in items:
            if isinstance(v, dict):
                name, v = compress(name, v)
                a, d = stats(v)
                out.append(
                    f'<li class="dir"><details open><summary><span class="ex-ic-dir"></span><span class="nm">{esc(name)}</span>'
                    f'<span class="ex-stat sm"><span class="a">+{a}</span> <span class="d">−{d}</span></span></summary>'
                    f'<ul>{walk(v)}</ul></details></li>'
                )
            else:
                fc: FileChange = v
                letter = {"added": "A", "removed": "D", "renamed": "R", "modified": "M"}[fc.change]
                target = ctx.file_targets.get(fc.path)
                label = esc(name)
                nm = f'<a href="#{target}" class="nm has-target" title="Jump to the change">{label}</a>' if target else f'<span class="nm">{label}</span>'
                tags = ""
                if fc.generated:
                    tags += '<span class="ex-tag">generated</span>'
                if fc.binary:
                    tags += '<span class="ex-tag">binary</span>'
                if fc.untracked:
                    tags += '<span class="ex-tag" title="Not committed yet">uncommitted</span>'
                ren = f'<span class="ex-renamed">← {esc(fc.old_path)}</span>' if fc.old_path else ""
                note = notes.get(fc.path) or (notes.get(fc.old_path) if fc.old_path else "")
                note_html = f'<span class="ex-fnote">{markdown.inline(note, ctx.md)}</span>' if note else ""
                stat = "" if fc.binary else f'<span class="ex-stat sm"><span class="a">+{fc.added}</span> <span class="d">−{fc.deleted}</span></span>{_stat_bar(fc.added, fc.deleted)}'
                out.append(
                    f'<li class="file{" gen" if fc.generated else ""}" id="f-{markdown.slugify(fc.path)}">'
                    f'<span class="ex-badge ch-{fc.change}" title="{fc.change}">{letter}</span>{nm}{ren}{tags}'
                    f'<span class="ex-spacer"></span>{stat}{note_html}</li>'
                )
        return "".join(out)

    ta = sum(c.added for c in files)
    td = sum(c.deleted for c in files)
    title = b.get("title") or "Files changed"
    hid = "files"
    if top:
        ctx.toc.append((b["_dom"], title))
    return (f'<div class="ex-tree-head"><h3 id="{hid}">{esc(title)}</h3><span class="ex-muted">{len(files)} files · '
            f'<span class="a">+{ta}</span> <span class="d">−{td}</span></span>'
            f'<span class="ex-spacer"></span><span class="ex-legend"><span class="ex-badge ch-added">A</span>added '
            f'<span class="ex-badge ch-modified">M</span>modified <span class="ex-badge ch-removed">D</span>deleted '
            f'<span class="ex-badge ch-renamed">R</span>renamed</span></div>'
            f'<ul class="ex-tree">{walk(tree)}</ul>')


def _select_hunks(ctx: Ctx, b: dict, hunks: list[Hunk], fname: str) -> list[Hunk]:
    sel = hunks
    if b.get("hunks"):
        bad = [n for n in b["hunks"] if n < 1 or n > len(hunks)]
        if bad:
            ctx.error(b["_line"], f"hunks {bad} do not exist in `{fname}` (it has {len(hunks)} hunk{'s' if len(hunks) != 1 else ''}; "
                                  f"run `explainer show {fname}` to see them)")
        sel = [h for h in hunks if h.index in b["hunks"]]
    if b.get("lines"):
        s, e = b["lines"]
        sel = [h for h in sel if h.new_end >= s and h.new_start <= e]
        if not sel:
            ctx.error(b["_line"], f"lines {s}-{e} do not overlap any change in `{fname}` (changed new-side lines: "
                                  f"{', '.join(f'{h.new_start}-{h.new_end}' for h in hunks) or 'none'})")
    return sel


def r_diff(ctx: Ctx, b: dict, top: bool) -> str:
    ctx.counts["diff"] += 1
    fname = b.get("file") or "patch"
    summary = b.get("summary", "")
    if not summary:
        ctx.warn(b["_line"], f"```diff for `{fname}` has no `summary:` line; add one sentence saying what this change does and why")
    elif summary.upper().startswith("TODO"):
        ctx.error(b["_line"], f"summary for `{fname}` still says TODO; write one sentence about what this change does and why")
    lang = highlight.lang_for(fname, b.get("language"))
    fc = ctx.change_for(b.get("file"))
    if b.get("raw_patch"):
        hunks = parse_hunks(b["raw_patch"])
        if not hunks:
            # pasted +/- lines without @@ headers
            lines, o, n = [], 1, 1
            for raw in b["raw_patch"].split("\n"):
                if raw.startswith("+"):
                    lines.append(Line("+", None, n, raw[1:]))
                    n += 1
                elif raw.startswith("-"):
                    lines.append(Line("-", o, None, raw[1:]))
                    o += 1
                else:
                    t = raw[1:] if raw.startswith(" ") else raw
                    lines.append(Line(" ", o, n, t))
                    o, n = o + 1, n + 1
            hunks = [Hunk(1, 1, o - 1, 1, n - 1, "", lines)]
        if fc is None and b.get("file"):
            ctx.warn(b["_line"], f"`{fname}` is not in this diff; showing the pasted patch as-is (not verified against git)")
    elif fc is None:
        ctx.error(b["_line"], f"```diff file `{fname}` is not in this diff.{ctx.suggest_paths(fname)}")
        return f'<div class="ex-error">Unknown file {esc(fname)}</div>'
    elif fc.binary:
        return _file_head(fc, fc.path) + '<div class="ex-binary">Binary file changed.</div>'
    else:
        hunks = ctx.hunks(fc, b.get("context", 3), b.get("ignore_ws", False))
        if not hunks:
            return _file_head(fc, fc.path) + '<div class="ex-binary">No textual changes (mode or rename only).</div>'
    shown = _select_hunks(ctx, b, hunks, fname)
    lines = [ln for h in shown for ln in h.lines]
    n_lines = len(lines)
    if n_lines > MAX_LINES:
        ctx.warn(b["_line"], f"diff for `{fname}` shows {n_lines} lines (budget ~{MAX_LINES}); add `hunks: 1, 2` or `lines: 40-90` "
                             f"to focus on what matters")
    anchored, general = resolve_notes(ctx, b.get("notes", []), lines, fname)
    split, uni = render_hunk_tables(ctx, shown, lang, fc.path if fc else fname, anchored)
    mode = b.get("mode", "split")
    seg = ('<div class="ex-seg" role="group" aria-label="Diff layout">'
           f'<button type="button" data-mode="split" aria-pressed="{str(mode == "split").lower()}">Split</button>'
           f'<button type="button" data-mode="unified" aria-pressed="{str(mode == "unified").lower()}">Unified</button></div>')
    head = _file_head(fc, fc.path if fc else fname, seg)
    title = f'<h4 class="ex-block-title">{esc(b["title"])}</h4>' if b.get("title") else ""
    summ = f'<p class="ex-summary">{markdown.inline(summary, ctx.md)}</p>' if summary else ""
    gen = "".join(f'<li>{markdown.inline(t, ctx.md)}</li>' for t in general)
    gen = f'<ul class="ex-general-notes">{gen}</ul>' if gen else ""
    n_hidden = len(hunks) - len(shown)
    more = f'<div class="ex-more">{n_hidden} more hunk{"s" if n_hidden != 1 else ""} in this file not shown</div>' if n_hidden > 0 else ""
    return (f'{title}{summ}{gen}<div class="ex-diff" data-mode="{mode}">{head}'
            f'<div class="ex-scroll">{split}{uni}</div>{more}</div>')


def r_code(ctx: Ctx, b: dict, top: bool) -> str:
    ctx.counts["code"] += 1
    fname = b.get("file") or "snippet"
    summary = b.get("summary", "")
    if summary.upper().startswith("TODO"):
        ctx.error(b["_line"], f"summary for `{fname}` still says TODO; write one sentence about what this code does")
    elif not summary:
        ctx.warn(b["_line"], f"```code for `{fname}` has no `summary:` line")
    lang = highlight.lang_for(fname, b.get("language"))
    fc = ctx.change_for(b.get("file"))
    side = b.get("side", "after")
    start = 1
    if b.get("raw_code") is not None:
        content = b["raw_code"]
        start = b.get("start", 1)
        if b.get("file") and fc is None:
            ctx.warn(b["_line"], f"`{fname}` is not in this diff; showing the pasted code as-is (not verified against git)")
    else:
        if fc is None:
            # allow unchanged files that exist in the repo, for context
            content = read_blob(ctx.repo, ctx.rng, None, fname, side) if ctx.repo and ctx.rng else None
            if content is None:
                ctx.error(b["_line"], f"```code file `{fname}` was not found.{ctx.suggest_paths(fname)}")
                return f'<div class="ex-error">Unknown file {esc(fname)}</div>'
        else:
            content = read_blob(ctx.repo, ctx.rng, fc, fc.path, side) if ctx.repo and ctx.rng else None
            if content is None:
                ctx.error(b["_line"], f"`{fname}` has no {side} version (it was {fc.change}); use side: {'before' if side == 'after' else 'after'}")
                return f'<div class="ex-error">No {side} version of {esc(fname)}</div>'
    all_lines = content.split("\n")
    if all_lines and all_lines[-1] == "":
        all_lines = all_lines[:-1]
    if b.get("lines") and b.get("raw_code") is None:
        s, e = b["lines"]
        if s > len(all_lines):
            ctx.error(b["_line"], f"lines {s}-{e} are past the end of `{fname}` ({len(all_lines)} lines)")
            s, e = 1, min(len(all_lines), MAX_LINES)
        e = min(e, len(all_lines))
    else:
        s, e = start, start + len(all_lines) - 1
        if b.get("raw_code") is None and len(all_lines) > MAX_LINES:
            ctx.warn(b["_line"], f"```code `{fname}` has {len(all_lines)} lines; showing 1-{MAX_LINES}. Add `lines: 10-60` to pick the important part")
            e = MAX_LINES
    offset = start - 1 if b.get("raw_code") is not None else 0
    shown = [Line(" ", None, no, all_lines[no - 1 - offset]) for no in range(s, e + 1) if 0 <= no - 1 - offset < len(all_lines)]
    if e - s + 1 > MAX_LINES:
        ctx.warn(b["_line"], f"```code `{fname}` shows {e - s + 1} lines (budget ~{MAX_LINES}); narrow `lines:`")
    # A code block has a single side: anchor every note to the shown file lines.
    notes = [dict(n, side="after") for n in b.get("notes", [])]
    anchored, general = resolve_notes(ctx, notes, [Line(" ", ln.new, ln.new, ln.text) for ln in shown], fname)
    added_new: set[int] = set()
    if fc and fc.status in ("M", "R") and side == "after" and b.get("raw_code") is None and ctx.repo:
        for h in ctx.hunks(fc, 0, False):
            added_new.update(ln.new for ln in h.lines if ln.kind == "+")
    rows = []
    for ln in shown:
        cls = "add" if ln.new in added_new else ""
        p = anchored.get(("after", ln.new))
        rows.append(f'<tr class="r-ctx">{_ln_cell("after", ln.new, cls, p, fname)}<td class="cd {cls}">{code_html(ln.text, lang)}</td></tr>')
        if p:
            rows.append(_note_row(p, ctx, 2))
    head = _file_head(fc, fname, f'<span class="ex-muted sm">lines {s}–{e}</span>')
    title = f'<h4 class="ex-block-title">{esc(b["title"])}</h4>' if b.get("title") else ""
    summ = f'<p class="ex-summary">{markdown.inline(summary, ctx.md)}</p>' if summary else ""
    gen = "".join(f'<li>{markdown.inline(t, ctx.md)}</li>' for t in general)
    gen = f'<ul class="ex-general-notes">{gen}</ul>' if gen else ""
    table = ('<table class="ex-code ex-annot"><colgroup><col class="c-ln"><col class="c-cd"></colgroup>'
             f'<tbody>{"".join(rows)}</tbody></table>')
    return f'{title}{summ}{gen}<div class="ex-diff ex-codeblock">{head}<div class="ex-scroll">{table}</div></div>'


CHIP = {"added": "new", "removed": "removed", "modified": "changed", "renamed": "renamed", "unchanged": ""}


def _chip(change: str | None) -> str:
    if not change or change == "unchanged":
        return ""
    return f'<span class="ex-chip ch-{change}">{CHIP[change]}</span>'


def r_model(ctx: Ctx, b: dict, top: bool) -> str:
    ctx.counts["model"] += 1
    cards = [_entity_card(ctx, ent) for ent in b.get("entities", [])]
    rel_html = _relations(ctx, b.get("relations", []))
    title = f'<h4 class="ex-block-title">{esc(b["title"])}</h4>' if b.get("title") else ""
    return f'{title}<div class="ex-model"><div class="ex-entities">{"".join(cards)}</div>{rel_html}</div>'


def _relations(ctx: Ctx, relations: list[dict]) -> str:
    rels = [r for r in relations if not r.get("_implicit")]
    if not rels:
        return ""
    items = "".join(
        f'<li class="{"ch-" + r["change"] if r.get("change") else ""}"><code>{esc(r["from"])}</code> <span class="arrow">→</span> '
        f'<code>{esc(r["to"])}</code>{(" <span class=ex-muted>" + esc(r["kind"]) + "</span>") if r.get("kind") else ""}'
        f'{(" — " + markdown.inline(r["label"], ctx.md)) if r.get("label") else ""} {_chip(r.get("change"))}</li>'
        for r in rels
    )
    return f'<ul class="ex-relations">{items}</ul>'


def _infer_model_changes(before: list[dict], after: list[dict]) -> list[dict]:
    """Fill in change flags the author left out, from the before/after lists."""
    bmap = {e["name"]: e for e in before}
    out = []
    for src in after:
        ent: dict = dict(src)
        ent["fields"] = [dict(f) for f in src.get("fields", [])]
        old = bmap.get(ent["name"]) or (bmap.get(ent["was"]) if ent.get("was") else None)
        if old is None:
            ent.setdefault("change", "added")
        else:
            ofields = {f["name"]: f for f in old.get("fields", [])}
            names = {f["name"] for f in ent["fields"]}
            for f in ent["fields"]:
                of = ofields.get(f["name"]) or (ofields.get(f["was"]) if f.get("was") else None)
                if of is None:
                    if not f.get("change"):
                        f["change"] = "added"
                elif of.get("type") != f.get("type") and not f.get("was") and not f.get("change"):
                    f["was"] = of.get("type")
                    f["change"] = "modified"
            for name, of in ofields.items():
                if name not in names and not any(f.get("was") == name for f in ent["fields"]):
                    ent["fields"].append(dict(of, change="removed"))
            if not ent.get("change") and any(f.get("change") for f in ent["fields"]):
                ent["change"] = "modified"
        out.append(ent)
    return out


def _model_compare(ctx: Ctx, cols: list[dict]) -> str:
    ctx.counts["model"] += 2
    before, after = cols[0]["block"], cols[1]["block"]
    b_ents = before.get("entities", [])
    a_ents = _infer_model_changes(b_ents, after.get("entities", []))
    a_names = {e["name"] for e in a_ents} | {e.get("was") for e in a_ents if e.get("was")}
    rows = []
    bmap = {e["name"]: e for e in b_ents}
    for ent in a_ents:
        old = bmap.get(ent["name"]) or (bmap.get(ent["was"]) if ent.get("was") else None)
        left = _entity_card(ctx, old) if old else '<div class="ex-entity-empty">not present before</div>'
        rows.append(f'<div class="ex-mcmp-row"><div class="ex-mcmp-cell">{left}</div><div class="ex-mcmp-arrow" aria-hidden="true">→</div>'
                    f'<div class="ex-mcmp-cell">{_entity_card(ctx, ent)}</div></div>')
    for ent in b_ents:
        if ent["name"] not in a_names:
            rows.append(f'<div class="ex-mcmp-row"><div class="ex-mcmp-cell">{_entity_card(ctx, ent)}</div><div class="ex-mcmp-arrow" aria-hidden="true">→</div>'
                        f'<div class="ex-mcmp-cell"><div class="ex-entity-empty removed">removed</div></div></div>')
    lb = esc(cols[0].get("label") or "Before")
    la = esc(cols[1].get("label") or "After")
    head = (f'<div class="ex-mcmp-row head"><h4 class="ex-col-label">{lb}</h4><div></div>'
            f'<h4 class="ex-col-label after">{la}</h4></div>')
    rel_html = _relations(ctx, after.get("relations", []))
    title = after.get("title") or before.get("title")
    title_html = f'<h4 class="ex-block-title">{esc(title)}</h4>' if title else ""
    return f'{title_html}<div class="ex-model ex-mcmp">{head}{"".join(rows)}{rel_html}</div>'


def _entity_card(ctx: Ctx, ent: dict) -> str:
    rows = []
    for f in ent.get("fields", []):
        ch = f.get("change") or ("added" if ent.get("change") == "added" else "removed" if ent.get("change") == "removed" else None)
        keys = ""
        if f.get("pk"):
            keys += '<span class="ex-key">PK</span>'
        if f.get("fk"):
            keys += '<span class="ex-key fk">FK</span>'
        tags = "".join(f'<span class="ex-tag">{esc(t)}</span>' for t in f.get("tags", []))
        typ = esc(f.get("type", ""))
        if f.get("nullable"):
            typ += '<span class="ex-muted">?</span>'
        was = f.get("was")
        if was:
            typ = f'<s class="ex-was" title="before">{esc(was)}</s> <span class="arrow">→</span> {typ}'
        ref = f'<span class="ex-ref">→ {esc(f["ref"])}</span>' if f.get("ref") else ""
        note = f'<div class="ex-fieldnote">{markdown.inline(f["note"], ctx.md)}</div>' if f.get("note") else ""
        rows.append(
            f'<tr class="{"ch-" + ch if ch else ""}"><td class="f-name"><span>{esc(f["name"])}</span>{keys}</td>'
            f'<td class="f-type">{typ}{ref}{tags}{note}</td><td class="f-ch">{_chip(f.get("change"))}</td></tr>'
        )
    was = f'<span class="ex-was-name">was <s>{esc(ent["was"])}</s></span>' if ent.get("was") else ""
    note = f'<p class="ex-entity-note">{markdown.inline(ent["note"], ctx.md)}</p>' if ent.get("note") else ""
    ch = ent.get("change") or ""
    return (
        f'<div class="ex-entity {"ch-" + ch if ch else ""}"><div class="ex-entity-head"><span class="ex-ic-table"></span>'
        f'<span class="ex-entity-name">{esc(ent["name"])}</span>{was}<span class="ex-spacer"></span>{_chip(ent.get("change"))}</div>'
        f'{note}<table class="ex-fields"><tbody>{"".join(rows)}</tbody></table></div>'
    )


def json_html(v, depth: int = 0) -> str:
    if isinstance(v, dict):
        if not v:
            return '<span class="j-p">{}</span>'
        items = "".join(f'<li><span class="j-k">"{esc(k)}"</span><span class="j-p">: </span>{json_html(x, depth + 1)}</li>' for k, x in v.items())
        op = " open" if depth < 3 else ""
        return f'<details class="j"{op}><summary><span class="j-p">{{</span><span class="j-n">{len(v)} key{"s" if len(v) != 1 else ""}</span></summary><ul>{items}</ul><span class="j-p">}}</span></details>'
    if isinstance(v, list):
        if not v:
            return '<span class="j-p">[]</span>'
        items = "".join(f"<li>{json_html(x, depth + 1)}</li>" for x in v)
        op = " open" if depth < 3 else ""
        return f'<details class="j"{op}><summary><span class="j-p">[</span><span class="j-n">{len(v)} item{"s" if len(v) != 1 else ""}</span></summary><ul>{items}</ul><span class="j-p">]</span></details>'
    if isinstance(v, str):
        return f'<span class="j-s">"{esc(v)}"</span>'
    if isinstance(v, bool) or v is None:
        return f'<span class="j-l">{esc(json.dumps(v))}</span>'
    return f'<span class="j-num">{esc(v)}</span>'


def _example(text: str | None) -> str:
    if not text:
        return ""
    try:
        val = json.loads(text)
    except json.JSONDecodeError:
        return f'<pre class="ex-pre"><code>{esc(text)}</code></pre>'
    return f'<div class="ex-json">{json_html(val)}</div>'


def r_json(ctx: Ctx, b: dict, top: bool) -> str:
    title = f'<h4 class="ex-block-title">{esc(b["title"])}</h4>' if b.get("title") else ""
    return f'{title}<div class="ex-json">{json_html(b.get("value"))}</div>'


def _path_html(path: str) -> str:
    return re.sub(r"(\{[^}]+\}|:[A-Za-z_]\w*|&lt;[^&]+&gt;)", r'<b class="ex-pparam">\1</b>', esc(path))


def r_api(ctx: Ctx, b: dict, top: bool) -> str:
    ctx.counts["api"] += 1
    out = []
    for ep in b.get("endpoints", []):
        m = ep["method"]
        ch = ep.get("change")
        dep = '<span class="ex-chip ch-removed">deprecated</span>' if ep.get("deprecated") else ""
        desc = f'<div class="ex-md">{markdown.render(ep["md"], ctx.md, ())}</div>' if ep.get("md") else ""
        auth = f'<div class="ex-kv"><span class="k">Auth</span> {markdown.inline(ep["auth"], ctx.md)}</div>' if ep.get("auth") else ""
        params = ""
        if ep.get("params"):
            row_list = []
            for p in ep["params"]:
                cls = "ch-" + p["change"] if p.get("change") else ""
                req_html = '<span class="ex-req">required</span>' if p.get("required") else ""
                was_html = f'<s class="ex-was">{esc(p["was"])}</s> → ' if p.get("was") else ""
                row_list.append(
                    f'<tr class="{cls}"><td><code>{esc(p["name"])}</code>{req_html}</td><td class="ex-muted">{esc(p["in"])}</td>'
                    f'<td>{was_html}<code class="t">{esc(p["type"])}</code></td>'
                    f'<td>{markdown.inline(p.get("note", ""), ctx.md)}</td><td class="f-ch">{_chip(p.get("change"))}</td></tr>'
                )
            rows = "".join(row_list)
            params = f'<table class="ex-params"><thead><tr><th>Parameter</th><th>In</th><th>Type</th><th>Notes</th><th></th></tr></thead><tbody>{rows}</tbody></table>'
        req = ""
        if ep.get("request"):
            r = ep["request"]
            ct = f' <code>{esc(r["contentType"])}</code>' if r.get("contentType") else ""
            d = f' <span class="ex-muted">{markdown.inline(r["description"], ctx.md)}</span>' if r.get("description") else ""
            req = f'<details class="ex-io" open><summary>Request{ct}{d}</summary>{_example(r.get("example"))}</details>'
        resps = []
        for r in ep.get("responses", []):
            st = r["status"]
            cls = "s-" + (st[0] + "xx" if st[:1].isdigit() else "other")
            body = _example(r.get("example"))
            summary = (f'<span class="ex-status {cls}">{esc(st)}</span> {markdown.inline(r.get("description", ""), ctx.md)} '
                       f'{_chip(r.get("change"))}')
            if body:
                resps.append(f'<details class="ex-io"{" open" if st.startswith("2") else ""}><summary>{summary}</summary>{body}</details>')
            else:
                resps.append(f'<div class="ex-io flat">{summary}</div>')
        resp_html = f'<div class="ex-responses"><div class="ex-sub">Responses</div>{"".join(resps)}</div>' if resps else ""
        out.append(
            f'<article class="ex-endpoint {"ch-" + ch if ch else ""}{" deprecated" if ep.get("deprecated") else ""}">'
            f'<header><span class="ex-method m-{m.lower()}">{esc(m)}</span><code class="ex-epath">{_path_html(ep["path"])}</code>'
            f'<span class="ex-spacer"></span>{_chip(ch)}{dep}</header>{desc}{auth}{params}{req}{resp_html}</article>'
        )
    title = f'<h4 class="ex-block-title">{esc(b["title"])}</h4>' if b.get("title") else ""
    return f'{title}<div class="ex-api">{"".join(out)}</div>'


def _ranks(nodes: dict, edges: list[dict]) -> dict[str, int]:
    rank = {n: 0 for n in nodes}
    for _ in range(len(nodes)):
        changed = False
        for e in edges:
            a, b = e["from"], e["to"]
            if a in rank and b in rank and a != b and rank[b] < rank[a] + 1 and rank[a] + 1 < len(nodes):
                rank[b] = rank[a] + 1
                changed = True
        if not changed:
            break
    return rank


def _drawn_lanes(nodes: dict, edges: list[dict], lanes: list[dict]) -> list[dict]:
    """The lanes a diagram is drawn as, in order, each with its nodes in the order they are stacked.

    Subgraphs keep the order they were written in, and stack their nodes in flow order. Nodes
    outside every subgraph get one lane per rank, placed among the subgraphs by rank.
    """
    rank = _ranks(nodes, edges)
    items = []
    at = 0  # never decreases over the subgraphs, so they sort in the order written
    for li, lane in enumerate(lanes):
        if lane.get("label"):
            at = max(at, min(rank[n] for n in lane["nodes"]))
            items.append((at, li, {**lane, "nodes": sorted(lane["nodes"], key=lambda n: rank[n])}))
        else:
            by_rank: dict[int, list[str]] = {}
            for n in lane["nodes"]:
                by_rank.setdefault(rank[n], []).append(n)
            for r, ns in by_rank.items():
                items.append((r, li, {"label": "", "nodes": ns}))
    items.sort(key=lambda t: (t[0], t[1]))
    return [lane for _, _, lane in items]


def _lane_name(lane: dict) -> str:
    if lane["label"]:
        return f'subgraph "{lane["label"]}"'
    return "the lane with " + ", ".join(f"`{n}`" for n in lane["nodes"])


def _lint_edges(ctx: Ctx, edges: list[dict], drawn: list[dict]) -> None:
    """Warn about edges whose line has to leave the straight path to get around other boxes."""
    where = {nid: (li, k) for li, lane in enumerate(drawn) for k, nid in enumerate(lane["nodes"])}
    for e in edges:
        a, b = e["from"], e["to"]
        (la, ka), (lb, kb) = where[a], where[b]
        if la == lb:
            skipped = drawn[la]["nodes"][min(ka, kb) + 1:max(ka, kb)]
            if skipped:
                names = ", ".join(f"`{n}`" for n in skipped)
                ctx.warn(e["_line"], f"diagram: `{a}` → `{b}` skips over {names} in {_lane_name(drawn[la])}, so its "
                         f"line has to detour around them; put `{a}` or `{b}` in another subgraph, or connect "
                         f"neighbours only")
        elif abs(la - lb) > 1:
            crossed = "; ".join(_lane_name(lane) for lane in drawn[min(la, lb) + 1:max(la, lb)])
            ctx.warn(e["_line"], f"diagram: `{a}` → `{b}` crosses over {crossed}, so its line has to find a gap "
                     f"between those boxes; put `{a}` or `{b}` in a subgraph next to the other's, or connect "
                     f"neighbours only")


def r_diagram(ctx: Ctx, b: dict, top: bool) -> str:
    ctx.counts["diagram"] += 1
    nodes: dict = b.get("nodes", {})
    edges: list = b.get("edges", [])
    drawn = _drawn_lanes(nodes, edges, b.get("lanes", []))
    _lint_edges(ctx, edges, drawn)
    lane_html = []
    for lane in drawn:
        node_html = []
        for nid in lane["nodes"]:
            n = nodes[nid]
            ch = n.get("change")
            detail = f'<small>{esc(n["detail"])}</small>' if n.get("detail") else ""
            node_html.append(
                f'<div class="ex-dg-node shape-{n.get("shape", "box")} {"ch-" + ch if ch else ""}" data-node="{esc(nid)}">'
                f'<b>{esc(n["label"])}</b>{detail}{_chip(ch)}</div>'
            )
        lab = f'<div class="ex-dg-lane-label">{esc(lane["label"])}{_chip(lane.get("change"))}</div>' if lane.get("label") else ""
        lane_html.append(f'<div class="ex-dg-lane{" labelled" if lane.get("label") else ""}">{lab}<div class="ex-dg-nodes">{"".join(node_html)}</div></div>')
    edge_data = [
        {"from": e["from"], "to": e["to"], "label": e.get("label", ""), "change": e.get("change"), "dashed": e.get("dashed", False),
         "thick": e.get("thick", False), "arrow": e.get("arrow", True), "both": e.get("both", False)}
        for e in edges if e["from"] in nodes and e["to"] in nodes
    ]
    fallback = "".join(
        f'<li>{esc(nodes[e["from"]]["label"])} → {esc(nodes[e["to"]]["label"])}{(": " + esc(e["label"])) if e["label"] else ""}</li>'
        for e in edge_data
    )
    title = f'<h4 class="ex-block-title">{esc(b["title"])}</h4>' if b.get("title") else ""
    legend = ""
    if any(n.get("change") for n in nodes.values()) or any(e.get("change") for e in edges):
        legend = ('<div class="ex-dg-legend"><span><i class="lg ch-added"></i>new</span><span><i class="lg ch-modified"></i>changed</span>'
                  '<span><i class="lg ch-removed"></i>removed</span></div>')
    return (f'{title}<figure class="ex-diagram dir-{b.get("direction", "TB")}" data-edges="{esc(json.dumps(edge_data))}">'
            f'<div class="ex-dg-canvas"><svg class="ex-dg-svg" aria-hidden="true"></svg><div class="ex-dg-lanes">{"".join(lane_html)}</div></div>'
            f'<ul class="ex-dg-fallback">{fallback}</ul>{legend}</figure>')


_BAD_TAGS = re.compile(r"<\s*(script|style|iframe|object|embed|link|meta|base)\b.*?(?:</\s*\1\s*>|/?>)", re.I | re.S)
_WRAPPER_TAGS = re.compile(r"</?\s*(html|head|body|!doctype)[^>]*>", re.I)
_ON_ATTR = re.compile(r"\s+on\w+\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s>]+)", re.I)
_JS_URL = re.compile(r"(href|src)\s*=\s*([\"'])\s*javascript:[^\"']*\2", re.I)


def r_wireframe(ctx: Ctx, b: dict, top: bool) -> str:
    ctx.counts["wireframe"] += 1
    src = b.get("html", "")
    hl = b.get("_html_line", b["_line"])
    if _BAD_TAGS.search(src):
        ctx.warn(hl, "wireframe: removed <script>/<style>/<iframe> tags; use inline style=\"\" and the wf- classes instead")
        src = _BAD_TAGS.sub("", src)
    src = _WRAPPER_TAGS.sub("", src)
    src = _ON_ATTR.sub("", src)
    src = _JS_URL.sub(r'\1="#"', src)
    if re.search(r"font-family\s*:", src, re.I):
        src = re.sub(r"font-family\s*:[^;\"']*;?", "", src, flags=re.I)
    if re.search(r"(?:color|background|border)[\w-]*\s*:[^;\"']*#[0-9a-fA-F]{3,8}\b", src):
        ctx.warn(hl, "wireframe uses hex colors; use var(--wf-ink), var(--wf-line), var(--wf-accent) etc. so it works in dark mode")
    unknown: list[str] = []
    src = icons.expand(src, unknown)
    for u in sorted(set(unknown)):
        ctx.warn(hl, f"wireframe icon {u!r} unknown; known icons: {', '.join(icons.NAMES[:30])}, …")
    pins_in_html = set(re.findall(r'data-pin=["\']?(\w+)', src))
    for n in b.get("notes", []):
        if n["text"].upper().startswith("TODO"):
            ctx.error(n["_line"], "wireframe note still says TODO")
        if n["pin"] not in pins_in_html:
            ctx.warn(n["_line"], f'wireframe note {n["pin"]} has no element with data-pin="{n["pin"]}" in the HTML; add it to the changed element')
    surface = b.get("surface", "browser")
    style = []
    if b.get("width"):
        style.append(f"--wf-w:{esc(b['width'])}{'px' if str(b['width']).isdigit() else ''}")
    if b.get("height"):
        style.append(f"--wf-h:{esc(b['height'])}{'px' if str(b['height']).isdigit() else ''}")
    chrome = ""
    if surface == "browser":
        url = esc(b.get("url") or "app.example.com")
        chrome = f'<div class="ex-wf-chrome"><span class="dots"><i></i><i></i><i></i></span><span class="url">{url}</span></div>'
    elif surface == "desktop":
        chrome = f'<div class="ex-wf-chrome"><span class="dots"><i></i><i></i><i></i></span><span class="ttl">{esc(b.get("title") or "")}</span></div>'
    elif surface == "mobile":
        chrome = '<div class="ex-wf-status"><span>9:41</span><span class="ex-spacer"></span><span class="sig"></span></div>'
    elif surface == "dialog" and b.get("title"):
        chrome = f'<div class="ex-wf-dlghead">{esc(b["title"])}</div>'
    wf_css = _asset("wireframe.css")
    skel = " skeleton" if b.get("skeleton") else ""
    notes = "".join(
        f'<li><span class="ex-pin">{esc(n["pin"])}</span><span>{markdown.inline(n["text"], ctx.md)}</span></li>' for n in b.get("notes", [])
    )
    cap = ""
    if notes or b.get("caption"):
        notes_html = f'<ol class="ex-wf-notes">{notes}</ol>' if notes else ""
        caption_html = f'<p>{markdown.inline(b["caption"], ctx.md)}</p>' if b.get("caption") else ""
        cap = f"<figcaption>{notes_html}{caption_html}</figcaption>"
    return (f'<figure class="ex-wf surface-{surface}" style="{";".join(style)}"><div class="ex-wf-frame">{chrome}'
            f'<div class="ex-wf-host"><template shadowrootmode="open"><style>{wf_css}</style>'
            f'<div class="screen{skel}">{src}</div></template></div></div>{cap}</figure>')


def r_columns(ctx: Ctx, b: dict, top: bool) -> str:
    if len(b.get("columns", [])) == 2 and all(c["block"]["type"] == "model" for c in b["columns"]):
        return _model_compare(ctx, b["columns"])
    cols = []
    for c in b.get("columns", []):
        inner = render_block(ctx, c["block"], top=False)
        lab = f'<h4 class="ex-col-label">{esc(c.get("label") or "")}</h4>' if c.get("label") else ""
        cols.append(f'<div class="ex-col">{lab}{inner}</div>')
    return f'<div class="ex-columns n-{len(cols)}">{"".join(cols)}</div>'


def _tab_label(b: dict) -> str:
    if b.get("label"):
        return esc(b["label"])
    f = b.get("file") or b.get("title") or b["type"]
    d, base = os.path.split(f)
    hint = f'<small>{esc(os.path.basename(d))}/</small>' if d else ""
    return f"{hint}{esc(base)}"


def r_tabs(ctx: Ctx, b: dict, top: bool) -> str:
    tabs = b.get("tabs", [])
    if any(t["block"]["type"] in ("diff", "code") for t in tabs):
        ctx.counts["keytabs"] += len(tabs)
    gid = b["_dom"]
    btns, panels = [], []
    for k, t in enumerate(tabs):
        blk = t["block"]
        pid = f"{gid}-p{k}"
        fc = ctx.change_for(blk.get("file"))
        stat = f'<span class="ex-stat sm"><span class="a">+{fc.added}</span> <span class="d">−{fc.deleted}</span></span>' if fc and not fc.binary else ""
        sel = "true" if k == 0 else "false"
        btns.append(f'<button type="button" role="tab" id="{pid}-t" aria-controls="{pid}" aria-selected="{sel}" tabindex="{0 if k == 0 else -1}">'
                    f'<span class="lbl">{t.get("label") and esc(t["label"]) or _tab_label(blk)}</span>{stat}</button>')
        panels.append(f'<div class="ex-tabpanel" role="tabpanel" id="{pid}" aria-labelledby="{pid}-t"{"" if k == 0 else " hidden"}>'
                      f'{render_block(ctx, blk, top=False)}</div>')
    return f'<div class="ex-tabs" data-tabs><div class="ex-tablist" role="tablist">{"".join(btns)}</div>{"".join(panels)}</div>'


RENDERERS = {
    "markdown": r_markdown, "files": r_files, "diff": r_diff, "code": r_code, "model": r_model,
    "api": r_api, "diagram": r_diagram, "wireframe": r_wireframe, "json": r_json,
    "columns": r_columns, "tabs": r_tabs,
}
WIDE = {"diff", "code", "tabs", "columns", "diagram", "wireframe"}
LABELS = {"markdown": "text", "files": "file list", "diff": "diff", "code": "code", "model": "data model", "api": "API",
          "diagram": "diagram", "wireframe": "wireframe", "json": "JSON", "columns": "comparison", "tabs": "tabs"}


def _assign(ctx: Ctx, b: dict) -> None:
    t = b["type"]
    base = t
    if b.get("file"):
        base = f"{t}-{os.path.basename(b['file'])}"
    elif b.get("title"):
        base = f"{t}-{b['title']}"
    elif t == "files":
        base = "files"
    b["_dom"] = "b-" + ctx.new_id(base)
    if t in ("diff", "code") and b.get("file"):
        fc = ctx.change_for(b["file"])
        key = fc.path if fc else b["file"]
        ctx.file_targets.setdefault(key, b["_dom"])
    for c in b.get("columns", []):
        _assign(ctx, c["block"])
    for c in b.get("tabs", []):
        _assign(ctx, c["block"])


def _block_label(b: dict) -> str:
    t = b["type"]
    if b.get("file"):
        return f"{LABELS[t]} · {b['file']}"
    if t == "markdown":
        m = re.search(r"^#{1,6}\s+(.+)$", str(b.get("md", "")), re.M)
        first = m.group(1) if m else re.sub(r"\s+", " ", str(b.get("md", "")))[:50]
        return f"text · {first.strip()}"
    if t == "model":
        names = ", ".join(e["name"] for e in b.get("entities", [])[:3])
        return f"data model · {names}{' (' + b['state'] + ')' if b.get('state') else ''}"
    if t == "api":
        eps = ", ".join(f"{e['method']} {e['path']}" for e in b.get("endpoints", [])[:2])
        return f"API · {eps}{' (' + b['state'] + ')' if b.get('state') else ''}"
    if t == "wireframe":
        return f"wireframe · {b.get('surface')}{' (' + b.get('state', '') + ')' if b.get('state') else ''}{' ' + b['label'] if b.get('label') else ''}"
    if b.get("title"):
        return f"{LABELS[t]} · {b['title']}"
    return LABELS.get(t, t)


def render_block(ctx: Ctx, b: dict, top: bool) -> str:
    t = b["type"]
    fn = RENDERERS.get(t)
    if not fn:
        ctx.error(b.get("_line", 0), f"unknown block type {t!r}")
        return ""
    inner = fn(ctx, b, top)
    container = t in ("tabs", "columns")
    attrs = f'data-block-id="{b["_dom"][2:]}" data-block-type="{t}" data-block-label="{esc(_block_label(b))}" data-src-line="{b.get("_line", 0)}"'
    if container:
        attrs = f'data-container="1" data-src-line="{b.get("_line", 0)}"'
    wide = " wide" if t in WIDE and top else ""
    return f'<section class="ex-block ex-b-{t}{wide}" id="{b["_dom"]}" {attrs}>{inner}</section>'


def _walk(blocks: list[dict]):
    for b in blocks:
        yield b
        for c in b.get("columns", []):
            yield from _walk([c["block"]])
        for t in b.get("tabs", []):
            yield from _walk([t["block"]])


def final_checks(ctx: Ctx) -> None:
    doc = ctx.doc
    for b in _walk(doc.blocks):
        if b["type"] in ("model", "api", "diagram", "wireframe"):
            for k, line in enumerate(b.get("_raw", "").split("\n")):
                if re.search(r"\bTODO", line) and not re.match(r"^\s*note\b", line):
                    ctx.error(b["_line"] + k + 1, f"```{b['type']} block still has a TODO: {line.strip()[:70]!r}. "
                                                  "Fill it in, or delete the whole block if it does not apply")
                    break
    if doc.title.upper().startswith("TODO"):
        ctx.error(doc.title_line, "the title still says TODO; write a short title (under 70 characters)")
    elif len(doc.title) > 90:
        ctx.warn(doc.title_line, f"title is {len(doc.title)} characters; keep it under 70")
    if not doc.brief:
        ctx.warn(doc.title_line, "add a one-to-three sentence brief paragraph right under the title")
    elif doc.brief.upper().startswith("TODO"):
        ctx.error(doc.brief_line, "the brief (paragraph under the title) still says TODO")
    real = [c for c in ctx.changes if not c.generated]
    if ctx.counts["files"] == 0 and ctx.changes:
        ctx.warn(1, "add a ```files block (it can be empty) so reviewers see every changed file")
    ui = [c.path for c in real if c.category == "ui"]
    if ui and ctx.counts["wireframe"] == 0:
        ctx.warn(1, f"UI files changed ({', '.join(ui[:3])}{'…' if len(ui) > 3 else ''}) but there is no ```wireframe block. "
                    "Show what the user sees: add ```wireframe before / ```wireframe after blocks (templates in references/wireframes.md)")
    schema = [c.path for c in real if c.category == "schema"]
    if schema and ctx.counts["model"] == 0:
        ctx.warn(1, f"schema files changed ({', '.join(schema[:3])}) but there is no ```model block showing the tables/fields")
    api = [c.path for c in real if c.category == "api"]
    if api and ctx.counts["api"] == 0:
        ctx.warn(1, f"API files changed ({', '.join(api[:3])}); if a route, command or contract changed, add an ```api block")
    if len(real) >= 6 and ctx.counts["diff"] + ctx.counts["code"] < 3:
        ctx.warn(1, f"{len(real)} files changed but only {ctx.counts['diff'] + ctx.counts['code']} diff/code blocks; show 3-8 key files")
    if ctx.counts["keytabs"] > 8:
        ctx.warn(1, f"{ctx.counts['keytabs']} key-change tabs; keep it to the 3-8 most important files")


def render_page(doc: Doc, repo: Repo | None, rng: Range | None, changes: list[FileChange],
                meta: dict, src_name: str = "explainer.md") -> tuple[str, list[Problem]]:
    ctx = Ctx(doc, repo, rng, changes, src_name)
    for b in doc.blocks:
        _assign(ctx, b)
    body = "\n".join(render_block(ctx, b, top=True) for b in doc.blocks)
    final_checks(ctx)

    commits = meta.get("commits", [])
    repo_name = os.path.basename(repo.root) if repo else ""
    ta = sum(c.added for c in changes)
    td = sum(c.deleted for c in changes)
    chips = []
    if repo_name:
        chips.append(f'<span class="ex-meta-chip"><span class="k">repo</span>{esc(repo_name)}</span>')
    if rng:
        base_s = rng.base[:8] if rng.base and len(rng.base) >= 8 else rng.base
        head_s = "" if rng.worktree else f' <span class="ex-muted">{esc(rng.head[:8])}</span>'
        chips.append(f'<span class="ex-meta-chip mono" title="{esc(rng.base)} → {esc(rng.head)}">{esc(rng.base_label)} <span class="ex-muted">{esc(base_s)}</span>'
                     f' → {esc(rng.head_label)}{head_s}</span>')
    if changes:
        chips.append(f'<a class="ex-meta-chip" href="#files">{len(changes)} files · <span class="a">+{ta}</span> <span class="d">−{td}</span></a>')
    commit_html = ""
    if commits:
        lis = "".join(f'<li><code>{esc(c["sha"])}</code> {esc(c["subject"])} <span class="ex-muted">{esc(c["author"])} · {esc(c["date"])}</span></li>' for c in commits)
        commit_html = f'<details class="ex-commits"><summary>{len(commits)} commit{"s" if len(commits) != 1 else ""}</summary><ul>{lis}</ul></details>'
    toc = "".join(f'<a href="#{esc(h)}">{esc(t)}</a>' for h, t in ctx.toc)
    generated = _dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    brief = f'<p class="ex-brief">{markdown.inline(doc.brief, ctx.md)}</p>' if doc.brief else ""
    page_data = {"id": meta.get("id") or markdown.slugify(doc.title), "title": doc.title, "generated": generated,
                 "source": src_name, "range": rng.to_json() if rng else None}
    data_json = json.dumps(page_data).replace("</", "<\\/")
    css = _asset("explainer.css")
    js = _asset("explainer.js").replace("</script", "<\\/script")
    page = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="generator" content="explainer">
<title>{esc(doc.title)}</title>
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' rx='8' fill='%234f46e5'/%3E%3Cpath d='M9 11h14M9 16h9M9 21h12' stroke='white' stroke-width='2.6' stroke-linecap='round'/%3E%3C/svg%3E">
<script>try{{var t=localStorage.getItem('ex-theme');if(t)document.documentElement.dataset.theme=t}}catch(e){{}}</script>
<style>{css}</style>
</head>
<body>
<svg width="0" height="0" style="position:absolute" aria-hidden="true"><filter id="ex-sketch"><feTurbulence type="fractalNoise" baseFrequency="0.02" numOctaves="2" seed="3"/><feDisplacementMap in="SourceGraphic" scale="2.2"/></filter></svg>
<header class="ex-top"><div class="ex-top-inner">
  <a class="ex-brand" href="#top" title="{esc(doc.title)}"><span class="ex-logo" aria-hidden="true"></span><span class="ex-brand-t">{esc(doc.title)}</span></a>
  <nav class="ex-toc" aria-label="Sections">{toc}</nav>
  <div class="ex-actions">
    <button type="button" class="ex-btn" data-sketch-toggle aria-pressed="false" title="Toggle sketchy wireframes">Sketch</button>
    <button type="button" class="ex-btn icon" data-theme-toggle title="Toggle light/dark" aria-label="Toggle light or dark theme"><span class="ex-ic-theme"></span></button>
    <button type="button" class="ex-btn primary" data-feedback-open>Feedback <span class="ex-count" data-feedback-count>0</span></button>
  </div>
</div></header>
<main class="ex-main" id="top">
  <div class="ex-hero">
    <div class="ex-kicker">Change explainer</div>
    <h1>{esc(doc.title)}</h1>
    {brief}
    <div class="ex-meta">{"".join(chips)}</div>
    {commit_html}
  </div>
  {body}
  <footer class="ex-foot">Generated {esc(generated)} from <code>{esc(src_name)}</code> · code excerpts come straight from git · click a line number or the 💬 on any block to leave feedback</footer>
</main>
<aside class="ex-drawer" data-drawer hidden aria-label="Feedback">
  <div class="ex-drawer-head"><strong>Feedback</strong><span class="ex-muted" data-sync-status></span><span class="ex-spacer"></span><button type="button" class="ex-btn icon" data-drawer-close aria-label="Close">✕</button></div>
  <div class="ex-drawer-body" data-feedback-list></div>
  <div class="ex-drawer-foot">
    <button type="button" class="ex-btn primary" data-feedback-copy>Copy for the agent</button>
    <button type="button" class="ex-btn" data-feedback-clear>Clear</button>
  </div>
  <textarea class="ex-copybox" data-copybox readonly hidden></textarea>
</aside>
<div class="ex-composer" data-composer hidden>
  <div class="ex-composer-ctx" data-composer-ctx></div>
  <textarea data-composer-text rows="4" placeholder="What should change? (Ctrl+Enter to save)"></textarea>
  <div class="ex-composer-foot"><span class="ex-muted sm">Saved in this browser</span><span class="ex-spacer"></span><button type="button" class="ex-btn" data-composer-cancel>Cancel</button><button type="button" class="ex-btn primary" data-composer-save>Save</button></div>
</div>
<script type="application/json" id="ex-data">{data_json}</script>
<script>{js}</script>
</body>
</html>
"""
    return page, doc.problems + ctx.problems
