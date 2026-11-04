"""Minimal, safe Markdown → HTML for recap prose.

Supports headings, paragraphs, bullet/numbered/task lists (nested), block
quotes, fenced code, GFM tables, horizontal rules, and inline code, bold,
italic, strikethrough and links. Raw HTML is escaped, never passed through.
"""

from __future__ import annotations

import html
import re
from typing import Callable

from . import highlight

LIST_RE = re.compile(r"^(\s*)([-*+]|\d{1,3}[.)])\s+(.*)$")
FENCE_RE = re.compile(r"^\s*(```+|~~~+)\s*([\w+#.-]*)")
HEAD_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
HR_RE = re.compile(r"^\s{0,3}([-*_])(\s*\1){2,}\s*$")
TABLE_SEP_RE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")
ALERT_RE = re.compile(r"^\s*\[!(NOTE|TIP|IMPORTANT|WARNING|CAUTION|RISK|BREAKING|QUESTION|DANGER|INFO)\]\s*(.*)$", re.I)
ALERTS = {
    "NOTE": ("note", "Note"), "INFO": ("note", "Note"), "TIP": ("ok", "Tip"),
    "IMPORTANT": ("important", "Important"), "WARNING": ("risk", "Risk"), "RISK": ("risk", "Risk"),
    "CAUTION": ("breaking", "Breaking change"), "BREAKING": ("breaking", "Breaking change"),
    "DANGER": ("breaking", "Danger"), "QUESTION": ("question", "Open question"),
}
SAFE_URL_RE = re.compile(r"^(https?://|mailto:|#|/|\./|\.\./|[\w.-]+(/|$))", re.I)


def slugify(text: str) -> str:
    s = re.sub(r"<[^>]+>", "", text)
    s = re.sub(r"[^\w\s-]", "", s).strip().lower()
    return re.sub(r"[\s_]+", "-", s)[:60] or "section"


class MdContext:
    """Hooks the renderer passes in: heading collection and file-ref links."""

    def __init__(self, code_link: Callable[[str], str | None] | None = None):
        self.code_link = code_link
        self.headings: list[tuple[int, str, str]] = []  # (level, id, text)
        self._ids: set[str] = set()
        self._checks = 0

    def check_id(self, label: str) -> str:
        self._checks += 1
        return f"{self._checks}-{slugify(label)[:24]}"

    def heading_id(self, text: str) -> str:
        base = "s-" + slugify(text)
        hid, n = base, 2
        while hid in self._ids:
            hid, n = f"{base}-{n}", n + 1
        self._ids.add(hid)
        return hid


def code_html(code: str, lang: str) -> str:
    out = []
    for line in code.split("\n"):
        out.append("".join(
            f'<span class="tk-{c}">{html.escape(t)}</span>' if c else html.escape(t)
            for c, t in highlight.tokens(line, lang)
        ))
    return "\n".join(out)


def inline(text: str, ctx: MdContext | None = None) -> str:
    stash: list[str] = []

    def keep(h: str) -> str:
        stash.append(h)
        return f"\x00{len(stash) - 1}\x00"

    def code_span(m: re.Match) -> str:
        code = m.group(1)
        inner = f"<code>{html.escape(code)}</code>"
        href = ctx.code_link(code) if ctx and ctx.code_link else None
        if href:
            inner = f'<a class="ex-fileref" href="{html.escape(href)}">{inner}</a>'
        return keep(inner)

    s = re.sub(r"`([^`\n]+)`", code_span, text)
    s = html.escape(s, quote=False)

    def link(m: re.Match) -> str:
        label, url = m.group(1), html.unescape(m.group(2))
        if not SAFE_URL_RE.match(url) or url.lower().startswith("javascript:"):
            return m.group(0)
        ext = ' target="_blank" rel="noopener"' if url.startswith("http") else ""
        return keep(f'<a href="{html.escape(url)}"{ext}>{label}</a>')

    s = re.sub(r"\[([^\]\n]+)\]\(([^)\s]+)\)", link, s)
    s = re.sub(r"\*\*(?=\S)(.+?)(?<=\S)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"(?<![\w])__(?=\S)(.+?)(?<=\S)__(?![\w])", r"<strong>\1</strong>", s)
    s = re.sub(r"(?<![\w*])\*(?=[^\s*])(.+?)(?<=[^\s*])\*(?![\w*])", r"<em>\1</em>", s)
    s = re.sub(r"(?<![\w])_(?=[^\s_])(.+?)(?<=[^\s_])_(?![\w])", r"<em>\1</em>", s)
    s = re.sub(r"~~(?=\S)(.+?)(?<=\S)~~", r"<del>\1</del>", s)
    s = re.sub(r"  $|\\$", "<br>", s, flags=re.M)

    while "\x00" in s:
        new = re.sub(r"\x00(\d+)\x00", lambda m: stash[int(m.group(1))], s)
        if new == s:
            break
        s = new
    return s


def _split_row(line: str) -> list[str]:
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|") and not line.endswith("\\|"):
        line = line[:-1]
    cells, cur, esc = [], "", False
    for ch in line:
        if esc:
            cur += ch
            esc = False
        elif ch == "\\":
            esc = True
            cur += ch
        elif ch == "|":
            cells.append(cur.strip())
            cur = ""
        else:
            cur += ch
    cells.append(cur.strip())
    return [c.replace("\\|", "|") for c in cells]


def _cell(tag: str, text: str, align: str, ctx: MdContext) -> str:
    style = f' style="text-align:{align}"' if align else ""
    return f"<{tag}{style}>{inline(text, ctx)}</{tag}>"


def _is_block_start(line: str, nxt: str | None) -> bool:
    return bool(
        FENCE_RE.match(line)
        or HEAD_RE.match(line)
        or HR_RE.match(line)
        or line.lstrip().startswith(">")
        or LIST_RE.match(line)
        or ("|" in line and nxt is not None and TABLE_SEP_RE.match(nxt))
    )


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _parse_list(lines: list[str], i: int, ctx: MdContext) -> tuple[str, int]:
    m = LIST_RE.match(lines[i])
    assert m
    indent = len(m.group(1))
    ordered = m.group(2)[0].isdigit()
    start = int(m.group(2)[:-1]) if ordered else 1
    items: list[dict] = []
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            j = i + 1
            while j < len(lines) and not lines[j].strip():
                j += 1
            nm = LIST_RE.match(lines[j]) if j < len(lines) else None
            if nm and len(nm.group(1)) >= indent:
                i = j
                continue
            break
        m = LIST_RE.match(line)
        if not m:
            if items and _indent(line) > indent:
                items[-1]["text"] += " " + line.strip()
                i += 1
                continue
            break
        ind = len(m.group(1))
        if ind < indent:
            break
        if ind > indent:
            sub, i = _parse_list(lines, i, ctx)
            if items:
                items[-1]["children"] += sub
            continue
        if m.group(2)[0].isdigit() != ordered:
            break
        items.append({"text": m.group(3), "children": ""})
        i += 1
    out = []
    for it in items:
        text = it["text"]
        tm = re.match(r"^\[([ xX])\]\s+(.*)$", text)
        if tm:
            checked = " checked" if tm.group(1).lower() == "x" else ""
            cid = ctx.check_id(tm.group(2))
            body = f'<label><input type="checkbox" data-check="{cid}"{checked}> <span>{inline(tm.group(2), ctx)}</span></label>'
            out.append(f'<li class="task">{body}{it["children"]}</li>')
        else:
            out.append(f"<li>{inline(text, ctx)}{it['children']}</li>")
    tag = "ol" if ordered else "ul"
    start_attr = f' start="{start}"' if ordered and start != 1 else ""
    return f"<{tag}{start_attr}>{''.join(out)}</{tag}>", i


def render(md: str, ctx: MdContext | None = None, toc_levels: tuple[int, ...] = (2,)) -> str:
    ctx = ctx or MdContext()
    lines = md.replace("\r\n", "\n").replace("\t", "    ").split("\n")
    out: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        nxt = lines[i + 1] if i + 1 < len(lines) else None
        if not line.strip():
            i += 1
            continue
        fm = FENCE_RE.match(line)
        if fm:
            fence, lang = fm.group(1), fm.group(2)
            body = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith(fence[:3]):
                body.append(lines[i])
                i += 1
            i += 1
            lg = highlight.lang_for(None, lang) if lang else "text"
            out.append(f'<pre class="ex-pre"><code>{code_html(chr(10).join(body), lg)}</code></pre>')
            continue
        hm = HEAD_RE.match(line)
        if hm:
            level, text = len(hm.group(1)), hm.group(2)
            hid = ctx.heading_id(text)
            if level in toc_levels:
                ctx.headings.append((level, hid, re.sub(r"[`*_]", "", text)))
            out.append(f'<h{level} id="{hid}">{inline(text, ctx)}</h{level}>')
            i += 1
            continue
        if HR_RE.match(line):
            out.append("<hr>")
            i += 1
            continue
        if line.lstrip().startswith(">"):
            body = []
            while i < len(lines) and lines[i].lstrip().startswith(">"):
                body.append(re.sub(r"^\s*>\s?", "", lines[i]))
                i += 1
            am = ALERT_RE.match(body[0]) if body else None
            if am:
                kind = am.group(1).upper()
                tone, default_title = ALERTS[kind]
                title = am.group(2).strip() or default_title
                inner = render("\n".join(body[1:]), ctx, ())
                out.append(
                    f'<aside class="ex-callout tone-{tone}" role="note"><div class="ex-callout-title">'
                    f'<span class="ex-callout-icon" aria-hidden="true"></span>{inline(title, ctx)}</div>{inner}</aside>'
                )
            else:
                out.append(f"<blockquote>{render(chr(10).join(body), ctx, ())}</blockquote>")
            continue
        if "|" in line and nxt is not None and TABLE_SEP_RE.match(nxt):
            head = _split_row(line)
            aligns = []
            for c in _split_row(nxt):
                c = c.strip()
                aligns.append("center" if c.startswith(":") and c.endswith(":") else "right" if c.endswith(":") else "")
            i += 2
            rows = []
            while i < len(lines) and "|" in lines[i] and lines[i].strip():
                rows.append(_split_row(lines[i]))
                i += 1
            aligns += [""] * (len(head) - len(aligns))
            th = "".join(_cell("th", c, aligns[k], ctx) for k, c in enumerate(head))
            body_rows = "".join(
                "<tr>" + "".join(_cell("td", r[k] if k < len(r) else "", aligns[k], ctx) for k in range(len(head))) + "</tr>"
                for r in rows
            )
            out.append(f'<div class="ex-table-wrap"><table><thead><tr>{th}</tr></thead><tbody>{body_rows}</tbody></table></div>')
            continue
        if LIST_RE.match(line):
            h, i = _parse_list(lines, i, ctx)
            out.append(h)
            continue
        def keep_break(s: str) -> str:
            return s.strip() + ("  " if s.endswith("  ") else "")

        para = [keep_break(line)]
        i += 1
        while i < len(lines) and lines[i].strip():
            nx = lines[i + 1] if i + 1 < len(lines) else None
            if _is_block_start(lines[i], nx):
                break
            para.append(keep_break(lines[i]))
            i += 1
        out.append(f"<p>{inline(chr(10).join(para), ctx)}</p>")
    return "\n".join(out)
