"""Parse explainer.md (plain Markdown + a few fenced blocks) into block dicts.

The format is designed to be hard to get wrong:

* Title is the first `# heading`; the brief is the paragraph right after it.
* Special fences (```files, ```diff, ```code, ```model, ```api, ```diagram /
  ```mermaid, ```wireframe, ```json) become structured blocks. Every other
  fence is an ordinary code block.
* Fence bodies are line-based (`key: value`, one item per line). There is no
  escaping and no nesting.
* Layout is inferred: consecutive diff/code blocks become tabs; consecutive
  blocks marked `before` / `after` become side-by-side columns.
"""

from __future__ import annotations

import difflib
import json
import re
from dataclasses import dataclass, field

TYPES = {"files", "diff", "code", "model", "api", "diagram", "wireframe", "json"}
ALIASES = {
    "endpoint": "api", "endpoints": "api", "openapi": "api",
    "mermaid": "diagram", "flowchart": "diagram", "graph": "diagram",
    "ui": "wireframe", "mockup": "wireframe", "screen": "wireframe",
    "filetree": "files", "file-tree": "files", "tree": "files",
    "schema": "model", "data-model": "model", "datamodel": "model", "erd": "model", "db": "model",
    "annotated-code": "code", "snippet": "code",
}
# Fence words that are common code languages: never "did you mean" these.
LANGS = {
    "js", "ts", "tsx", "jsx", "py", "python", "go", "rust", "rs", "sh", "bash", "zsh", "sql", "yaml",
    "yml", "toml", "html", "css", "scss", "c", "cpp", "java", "kotlin", "ruby", "rb", "php", "text",
    "txt", "md", "markdown", "console", "shell", "xml", "ini", "dockerfile", "make", "lua", "swift",
    "javascript", "typescript", "patch", "jsonc", "json5", "nix", "hcl", "graphql",
}
SURFACES = {"browser", "desktop", "mobile", "popover", "panel", "dialog"}
CHANGES = {"added", "removed", "modified", "renamed", "unchanged"}
CHANGE_ALIASES = {
    "new": "added", "add": "added", "+": "added", "created": "added",
    "deleted": "removed", "delete": "removed", "dropped": "removed", "-": "removed", "gone": "removed",
    "changed": "modified", "updated": "modified", "mod": "modified", "~": "modified", "edited": "modified",
    "moved": "renamed", "rename": "renamed",
}

FENCE_RE = re.compile(r"^(\s{0,3})(`{3,}|~{3,})\s*([A-Za-z][\w-]*)?:?\s*(.*?)\s*$")
FLAGS_RE = re.compile(r"\[([^\[\]]*)\]\s*$")


@dataclass
class Problem:
    line: int
    level: str  # "error" | "warning"
    msg: str


@dataclass
class Doc:
    title: str = ""
    brief: str = ""
    blocks: list[dict] = field(default_factory=list)
    meta: dict = field(default_factory=dict)
    problems: list[Problem] = field(default_factory=list)
    title_line: int = 1
    brief_line: int = 1

    def error(self, line: int, msg: str) -> None:
        self.problems.append(Problem(line, "error", msg))

    def warn(self, line: int, msg: str) -> None:
        self.problems.append(Problem(line, "warning", msg))


# --------------------------------------------------------------------------
# small helpers
# --------------------------------------------------------------------------


def norm_change(word: str) -> str | None:
    w = word.strip().lower()
    if w in CHANGES:
        return w
    return CHANGE_ALIASES.get(w)


def split_flags(text: str) -> tuple[str, list[str]]:
    """'name text [added, was foo]' -> ('name text', ['added', 'was foo'])."""
    flags: list[str] = []
    text = text.rstrip()
    while True:
        m = FLAGS_RE.search(text)
        if not m:
            break
        flags = [f.strip() for f in re.split(r"[,;]", m.group(1)) if f.strip()] + flags
        text = text[: m.start()].rstrip()
    return text, flags


def split_note(text: str) -> tuple[str, str]:
    """'thing # note' or 'thing -- note' -> ('thing', 'note')."""
    m = re.search(r"\s+(?:#|--|//)\s+(.*)$", text)
    if m:
        return text[: m.start()].rstrip(), m.group(1).strip()
    return text, ""


def unquote(s: str) -> str:
    s = s.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'`":
        return s[1:-1]
    return s


def parse_kv_line(line: str) -> tuple[str, str, str] | None:
    """Parse `key qualifier: value` where the qualifier may be quoted.

    Returns (key, qualifier, value) or None. A quoted qualifier may contain
    colons: note "a: b": explanation. Callers decide which keys may carry a
    qualifier at all.
    """
    m = re.match(r"^\s*(?:[-*]\s+)?([A-Za-z][\w-]*)", line)
    if not m:
        return None
    key = m.group(1).lower()
    rest = line[m.end():]
    q = re.match(r"^\s*(?:(?:before|after|old|new)\s+)?([\"'`])", rest, re.I)
    if q:
        ch = q.group(1)
        end = rest.find(ch, q.end())
        while end != -1 and not rest[end + 1:].lstrip().startswith(":"):
            end = rest.find(ch, end + 1)
        if end == -1:
            return None
        qual = rest[: end + 1].strip()
        val = rest[end + 1:].lstrip()[1:].strip()
        return key, qual, val
    c = re.match(r"^([^:]*?):\s?(.*)$", rest)
    if not c:
        return None
    return key, c.group(1).strip(), c.group(2).strip()


# Keys that may carry a qualifier between the key and the colon.
QUAL_KEYS = {"note", "notes", "param", "query", "header", "response", "returns", "request"}


def parse_anchor(qual: str) -> dict:
    """Turn a note qualifier into an anchor dict."""
    q = qual.strip()
    side = None
    m = re.match(r"^(before|after|old|new|[+-])\s*(.*)$", q, re.I)
    if m and m.group(2):
        side = "before" if m.group(1).lower() in ("before", "old", "-") else "after"
        q = m.group(2).strip()
    if not q:
        return {"side": side} if side else {}
    if q[0] in "\"'`":
        return {"match": unquote(q), "side": side}
    m = re.match(r"^(?:L|line\s*)?(\d+)(?:\s*[-–]\s*(\d+))?$", q, re.I)
    if m:
        return {"line": int(m.group(1)), "side": side or "after"}
    return {"match": q, "side": side}


def parse_int_list(text: str) -> list[int] | None:
    out: list[int] = []
    for part in re.split(r"[,\s]+", text.strip()):
        if not part:
            continue
        m = re.match(r"^(\d+)(?:[-–](\d+))?$", part)
        if not m:
            return None
        a = int(m.group(1))
        b = int(m.group(2) or a)
        out.extend(range(a, b + 1))
    return out


def parse_range(text: str) -> tuple[int, int] | None:
    m = re.match(r"^\s*L?(\d+)\s*(?:[-–:]|\.\.|to)\s*L?(\d+)\s*$", text, re.I)
    if m:
        a, b = int(m.group(1)), int(m.group(2))
        return (min(a, b), max(a, b))
    m = re.match(r"^\s*L?(\d+)\s*$", text)
    if m:
        a = int(m.group(1))
        return (a, a)
    return None


def info_tokens(info: str) -> tuple[dict, list[str]]:
    """Split a fence info string into key=value attrs and bare words."""
    attrs: dict[str, str] = {}
    bare: list[str] = []
    for m in re.finditer(r'([\w-]+)=("[^"]*"|\'[^\']*\'|\S+)|("[^"]*"|\S+)', info):
        if m.group(1):
            attrs[m.group(1).lower()] = unquote(m.group(2))
        else:
            bare.append(unquote(m.group(3)))
    return attrs, bare


# --------------------------------------------------------------------------
# block parsers
# --------------------------------------------------------------------------

DIFF_KEYS = {"file", "path", "summary", "why", "description", "desc", "title", "label", "hunks", "hunk",
             "lines", "range", "mode", "view", "context", "whitespace", "note", "notes", "language", "lang"}
CODE_KEYS = DIFF_KEYS | {"side", "start"}
WF_KEYS = {"surface", "url", "title", "caption", "label", "state", "note", "notes", "width", "height", "skeleton", "summary"}


def _header_and_body(lines: list[str], keys: set[str]) -> tuple[list[tuple[int, str, str, str]], int]:
    """Read leading `key: value` lines whose key is in `keys`.

    Returns ([(offset, key, qualifier, value)], index of first body line).
    """
    out = []
    i = 0
    while i < len(lines):
        ln = lines[i]
        if not ln.strip():
            i += 1
            continue
        kv = parse_kv_line(ln)
        if not kv or kv[0] not in keys or (kv[1] and kv[0] not in QUAL_KEYS):
            break
        out.append((i, *kv))
        i += 1
    return out, i


def _common_diffish(doc: Doc, blk: dict, items, base_line: int) -> None:
    notes = []
    for off, key, qual, val in items:
        ln = base_line + off + 1
        if key in ("file", "path"):
            blk["file"] = unquote(val)
        elif key in ("summary", "why", "description", "desc"):
            blk["summary"] = (blk.get("summary", "") + " " + val).strip()
        elif key == "title":
            blk["title"] = val
        elif key == "label":
            blk["label"] = val
        elif key in ("hunks", "hunk"):
            v = parse_int_list(val)
            if v is None:
                doc.error(ln, f"hunks: expected numbers like `1, 3` (got {val!r})")
            else:
                blk["hunks"] = v
        elif key in ("lines", "range"):
            r = parse_range(val)
            if r is None:
                doc.error(ln, f"lines: expected a range like `40-80` (got {val!r})")
            else:
                blk["lines"] = r
        elif key in ("mode", "view"):
            v = val.lower()
            if v not in ("split", "unified"):
                doc.warn(ln, f"mode: use `split` or `unified` (got {val!r}); using split")
            else:
                blk["mode"] = v
        elif key == "context":
            v = val.lower()
            if v.isdigit():
                blk["context"] = int(v)
            elif v in ("function", "all", "full"):
                blk["context"] = v
            else:
                doc.warn(ln, "context: use a number, `function`, or `all`")
        elif key == "whitespace":
            blk["ignore_ws"] = val.lower() in ("ignore", "ignored", "off", "no", "false", "hide")
        elif key in ("language", "lang"):
            blk["language"] = val
        elif key == "side":
            blk["side"] = "before" if val.lower() in ("before", "old") else "after"
        elif key == "start":
            if val.isdigit():
                blk["start"] = int(val)
        elif key in ("note", "notes"):
            if not val:
                doc.warn(ln, "empty note")
                continue
            a = parse_anchor(qual) if qual else {}
            a.update({"text": val, "_line": ln})
            notes.append(a)
    blk["notes"] = notes


def parse_diff(doc: Doc, body: list[str], info: str, base_line: int) -> dict:
    blk: dict = {"type": "diff"}
    attrs, bare = info_tokens(info)
    for b in bare:
        if b.lower() in ("split", "unified"):
            blk["mode"] = b.lower()
        elif "/" in b or "." in b:
            blk["file"] = b
    items, i = _header_and_body(body, DIFF_KEYS)
    _common_diffish(doc, blk, items, base_line)
    for k, v in attrs.items():
        if k in ("file", "path"):
            blk.setdefault("file", v)
        elif k in ("mode", "label", "title"):
            blk.setdefault(k, v)
        elif k in ("hunks", "hunk"):
            blk.setdefault("hunks", parse_int_list(v) or [])
        elif k in ("lines", "range"):
            r = parse_range(v)
            if r:
                blk.setdefault("lines", r)
    rest = [ln for ln in body[i:]]
    if any(ln.strip() for ln in rest):
        looks_like_patch = any(re.match(r"^(@@ |diff --git|--- |\+\+\+ |[+\- ])", ln) for ln in rest if ln.strip())
        if looks_like_patch:
            blk["raw_patch"] = "\n".join(rest)
        else:
            first = next(k for k, ln in enumerate(rest) if ln.strip())
            doc.error(base_line + i + first + 1,
                      f"unexpected line in ```diff block: {rest[first].strip()[:60]!r}. "
                      "Lines must be `file:`, `summary:`, `note ...:`, `hunks:`, `lines:` or `mode:`")
    if "file" not in blk and "raw_patch" not in blk:
        doc.error(base_line, "```diff needs a `file: path/to/file` line")
    return blk


def parse_code(doc: Doc, body: list[str], info: str, base_line: int) -> dict:
    blk: dict = {"type": "code"}
    attrs, bare = info_tokens(info)
    for b in bare:
        if "/" in b or "." in b:
            blk["file"] = b
    items, i = _header_and_body(body, CODE_KEYS)
    _common_diffish(doc, blk, items, base_line)
    for k, v in attrs.items():
        if k in ("file", "path"):
            blk.setdefault("file", v)
        elif k in ("lines", "range"):
            r = parse_range(v)
            if r:
                blk.setdefault("lines", r)
        elif k in ("lang", "language"):
            blk.setdefault("language", v)
    rest = body[i:]
    if any(ln.strip() for ln in rest):
        while rest and not rest[-1].strip():
            rest = rest[:-1]
        blk["raw_code"] = "\n".join(rest)
    if "file" not in blk and "raw_code" not in blk:
        doc.error(base_line, "```code needs a `file: path/to/file` line (and usually `lines: 10-60`)")
    return blk


def parse_files(doc: Doc, body: list[str], info: str, base_line: int) -> dict:
    blk: dict = {"type": "files", "notes": {}, "_note_lines": {}}
    for off, raw in enumerate(body):
        ln = raw.strip()
        if not ln:
            continue
        ln = re.sub(r"^[-*]\s+", "", ln)
        if ln.lower().startswith("title:"):
            blk["title"] = ln.split(":", 1)[1].strip()
            continue
        m = re.match(r"^`?([^`:\s]+?)`?\s*(?::|—|–|\s-\s)\s*(.*)$", ln)
        if m:
            path, note = m.group(1), m.group(2).strip()
        else:
            path, note = ln.strip("`"), ""
        blk["notes"][path] = note
        blk["_note_lines"][path] = base_line + off + 1
    return blk


def parse_model(doc: Doc, body: list[str], info: str, base_line: int) -> dict:
    entities: list[dict] = []
    relations: list[dict] = []
    cur: dict | None = None
    title = None
    for off, raw in enumerate(body):
        ln_no = base_line + off + 1
        line = raw.rstrip()
        if not line.strip() or line.strip().startswith("//"):
            continue
        s = line.strip()
        if s.lower().startswith("title:"):
            title = s.split(":", 1)[1].strip()
            continue
        m = re.match(r"^(?:entity|table)\s+(.+)$", s, re.I)
        if not m and line == s:  # unindented: also accept a few more keywords
            m = re.match(r"^(?:model|struct|collection|enum|interface|class|message)\s+(.+)$", s, re.I)
        if m:
            text, note = split_note(m.group(1))
            text, flags = split_flags(text)
            text = text.rstrip(" {:")
            cur = {"name": text.strip("`\"'"), "fields": [], "note": note, "_line": ln_no}
            _apply_flags(cur, flags)
            entities.append(cur)
            continue
        m = re.match(r"^(?:relation|ref|rel|link)\s*:?\s+(.+)$", s, re.I)
        if m:
            text, note = split_note(m.group(1))
            text, flags = split_flags(text)
            rm = re.match(r"^(\S+)\s*(<?-+>?|[<>]|\*?-\*?)\s*(\S+)\s*(.*)$", text)
            if not rm:
                doc.error(ln_no, f"relation: expected `relation a.field -> b.field` (got {s!r})")
                continue
            rel = {"from": rm.group(1), "to": rm.group(3), "kind": rm.group(4).strip(), "label": note, "_line": ln_no}
            _apply_flags(rel, flags)
            relations.append(rel)
            continue
        if s in ("}", "{"):
            continue
        if cur is None:
            doc.error(ln_no, f"field line before any `entity Name` line: {s!r}")
            continue
        text, note = split_note(s)
        text, flags = split_flags(text)
        text = text.rstrip(",;")
        ref = None
        rm = re.search(r"\s*(?:->|references|refs?)\s+(\S+)\s*$", text)
        if rm:
            ref = rm.group(1)
            text = text[: rm.start()]
        parts = text.split(None, 1)
        if not parts:
            continue
        name = parts[0].rstrip(":").strip("`\"'")
        ftype = parts[1].strip() if len(parts) > 1 else ""
        fld = {"name": name, "type": ftype, "note": note, "ref": ref, "_line": ln_no}
        _apply_flags(fld, flags)
        if ref:
            fld.setdefault("fk", True)
            relations.append({"from": f"{cur['name']}.{name}", "to": ref, "kind": "", "label": "", "change": fld.get("change") if fld.get("change") == "added" else None, "_line": ln_no, "_implicit": True})
        cur["fields"].append(fld)
    if not entities:
        doc.error(base_line, "```model needs at least one `entity Name` line followed by field lines")
    return {"type": "model", "title": title, "entities": entities, "relations": relations}


def _apply_flags(target: dict, flags: list[str]) -> None:
    for f in flags:
        fl = f.strip()
        low = fl.lower()
        ch = norm_change(low)
        if ch:
            target["change"] = ch
        elif low.startswith(("was ", "was:", "from ", "renamed from ")):
            target["was"] = re.sub(r"^(renamed from|was:?|from)\s*", "", fl, flags=re.I).strip()
            target.setdefault("change", "modified")
        elif low in ("pk", "primary", "primary key", "id"):
            target["pk"] = True
        elif low in ("fk", "foreign", "foreign key"):
            target["fk"] = True
        elif low in ("null", "nullable", "optional", "?"):
            target["nullable"] = True
        elif low in ("not null", "required", "notnull", "!"):
            target["required"] = True
        elif low in ("unique", "uniq", "index", "indexed"):
            target.setdefault("tags", []).append(low)
        elif low in ("deprecated",):
            target["deprecated"] = True
        elif low.startswith("default"):
            target.setdefault("tags", []).append(fl)
        else:
            target.setdefault("tags", []).append(fl)


API_START_RE = re.compile(r"^(GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS|WS|WSS|WEBSOCKET|SSE|RPC|GRPC|QUERY|MUTATION|SUBSCRIPTION|EVENT|CLI|CMD|TOOL|HOOK|FN|FUNC)\s+(\S+)(.*)$", re.I)


def parse_api(doc: Doc, body: list[str], info: str, base_line: int) -> dict:
    eps: list[dict] = []
    cur: dict | None = None
    sink: list | None = None  # current example accumulator [lines, target dict]
    title = None

    def close_sink() -> None:
        nonlocal sink
        if sink is not None:
            lines, target = sink
            text = "\n".join(lines).strip()
            text = re.sub(r"^(```|~~~)\w*\n?|\n?(```|~~~)$", "", text).strip()
            if text:
                target["example"] = text
            sink = None

    for off, raw in enumerate(body):
        ln_no = base_line + off + 1
        s = raw.strip()
        m = API_START_RE.match(s)
        kv = parse_kv_line(s) if s else None
        if kv and kv[0] in ("response", "returns") and kv[1] and not re.match(r"^(\d{3}|\dxx|default|error|ok)\b", kv[1], re.I):
            kv = None  # prose like "Returns the token: ..." is not a response line
        if kv and kv[1] and kv[0] not in QUAL_KEYS:
            kv = None
        pm = re.match(r"^(param|query|header|arg|flag)\b\s*:?\s*(.+)$", s, re.I)
        is_kw = m or pm or (kv and kv[0] in ("param", "auth", "request", "response", "returns", "query", "header", "title", "note", "summary"))
        if sink is not None and not is_kw:
            sink[0].append(raw)
            continue
        if not s:
            continue
        if m:
            close_sink()
            text, flags = split_flags(m.group(3))
            cur = {"method": m.group(1).upper(), "path": m.group(2), "params": [], "responses": [], "md": [], "_line": ln_no}
            if text.strip():
                cur["md"].append(text.strip(" -—:"))
            _apply_flags(cur, flags)
            eps.append(cur)
            continue
        if cur is None:
            if kv and kv[0] == "title":
                title = kv[2]
                continue
            doc.error(ln_no, f"```api must start with a line like `POST /api/things` (got {s!r})")
            continue
        close_sink()
        if pm:
            # forms: `param body email string required`, `query limit int [added]: max items`,
            #        `param: email body string`
            kw = pm.group(1).lower()
            rest = pm.group(2).strip()
            spec, note = (rest.split(": ", 1) + [""])[:2] if ": " in rest else (rest, "")
            spec, flags = split_flags(spec)
            spec, n2 = split_note(spec)
            note = note or n2
            toks = spec.split()
            loc = {"query": "query", "header": "header", "arg": "arg", "flag": "flag"}.get(kw)
            if loc is None and toks and toks[0].lower() in ("path", "query", "header", "body", "cookie", "form", "arg", "flag", "env"):
                loc = toks.pop(0).lower()
            if not toks:
                doc.error(ln_no, "param: expected `param <in> <name> <type>: note`")
                continue
            p = {"in": loc or "body", "name": toks[0], "type": " ".join(toks[1:]), "note": note, "_line": ln_no}
            if "required" in [t.lower() for t in toks[1:]]:
                p["type"] = " ".join(t for t in toks[1:] if t.lower() != "required")
                p["required"] = True
            _apply_flags(p, flags)
            cur["params"].append(p)
        elif kv and kv[0] == "auth":
            cur["auth"] = kv[2]
        elif kv and kv[0] == "request":
            inline_json = kv[2].startswith(("{", "["))
            req = {"contentType": kv[1], "description": "" if inline_json else kv[2], "_line": ln_no}
            cur["request"] = req
            sink = [[kv[2]] if inline_json else [], req]
        elif kv and kv[0] in ("response", "returns"):
            st, flags = split_flags(kv[1] or "200")
            desc, f2 = split_flags(kv[2])
            resp = {"status": st.strip() or "200", "description": desc if not desc.startswith(("{", "[")) else "", "_line": ln_no}
            _apply_flags(resp, flags + f2)
            cur["responses"].append(resp)
            sink = [[desc] if desc.startswith(("{", "[")) else [], resp]
        elif kv and kv[0] in ("note", "summary"):
            cur["md"].append(kv[2])
        else:
            cur["md"].append(s)
    close_sink()
    if not eps:
        doc.error(base_line, "```api needs at least one line like `GET /api/things`")
    for e in eps:
        e["md"] = "\n".join(e["md"]).strip()
    return {"type": "api", "title": title, "endpoints": eps}


# ---- diagrams: a Mermaid flowchart subset --------------------------------

_OPENERS = [("[(", ")]", "db"), ("([", "])", "pill"), ("((", "))", "circle"), ("[[", "]]", "box"),
            ("[/", "/]", "box"), ("[\\", "\\]", "box"), ("{{", "}}", "hex"), ("[", "]", "box"),
            ("(", ")", "round"), ("{", "}", "decision"), (">", "]", "box")]
_NODE_ID = re.compile(r"\w+")


def _find_close(s: str, q: int, cl: str) -> int:
    """Find the closer for a node label, allowing nested [..] / (..) / {..}."""
    if len(cl) > 1:
        return s.find(cl, q)
    op = {"]": "[", ")": "(", "}": "{"}[cl]
    depth = 0
    for k in range(q, len(s)):
        c = s[k]
        if c == op:
            depth += 1
        elif c == cl:
            if depth == 0:
                return k
            depth -= 1
    return -1
_EDGE = re.compile(
    r"\s*(?:"
    r"(?P<l1><?(?:-{2,}|={2,}|-\.+-)[>ox]?)\s*\|(?P<lab1>[^|]*)\|"  # -->|label|
    r"|(?P<pre>--|==|-\.)\s+(?P<lab2>[^>|]+?)\s+(?P<l2>-{2,}>|={2,}>|\.+->|-{2,}|={2,})"  # -- label -->
    r"|(?P<l3><?(?:-{2,}|={2,}|-\.+-)[>ox]?)"  # -->
    r")\s*"
)


def _scan_node(s: str, pos: int):
    m = _NODE_ID.match(s, pos)
    if not m:
        return None
    nid = m.group(0)
    p = m.end()
    label, shape = None, None
    for op, cl, shp in _OPENERS:
        if s.startswith(op, p):
            q = p + len(op)
            if q < len(s) and s[q] == '"':
                end_q = s.find('"', q + 1)
                if end_q == -1:
                    return None
                label = s[q + 1:end_q]
                close = s.find(cl, end_q + 1)
                tail = s[end_q + 1:close].strip() if close != -1 else ""
                if tail:  # "Label" [added]
                    label = f"{label} {tail}"
            else:
                close = _find_close(s, q, cl)
                label = s[q:close] if close != -1 else None
            if close == -1:
                return None
            shape = shp
            p = close + len(cl)
            break
    cls = None
    cm = re.match(r":::([\w-]+)", s[p:])
    if cm:
        cls = cm.group(1)
        p += cm.end()
    return nid, label, shape, cls, p


def _statements(line: str) -> list[str]:
    """Split a diagram line on `;`, except inside [..] (..) {..} |..| and "..", where it is label text.

    Depth never goes below 0: a `>label]` node closes a bracket it never opened.
    """
    parts, start, depth, quote, pipe = [], 0, 0, False, False
    for k, c in enumerate(line):
        if quote:
            quote = c != '"'
        elif c == '"':
            quote = True
        elif pipe:
            pipe = c != "|"
        elif c in "[({":
            depth += 1
        elif c in "])}":
            depth = max(depth - 1, 0)
        elif c == "|" and depth == 0:
            pipe = True
        elif c == ";" and depth == 0:
            parts.append(line[start:k])
            start = k + 1
    parts.append(line[start:])
    return [p.strip() for p in parts if p.strip()]


def parse_diagram(doc: Doc, body: list[str], info: str, base_line: int) -> dict:
    direction = "TB"
    lanes: list[dict] = []
    lane_stack: list[dict] = []
    nodes: dict[str, dict] = {}
    edges: list[dict] = []
    default_lane = {"label": "", "nodes": [], "_line": base_line}
    title = None
    classes: dict[str, str] = {}

    def lane_now() -> dict:
        return lane_stack[-1] if lane_stack else default_lane

    def touch(nid, label, shape, cls, ln_no):
        n = nodes.get(nid)
        if n is None:
            n = {"id": nid, "label": nid, "detail": "", "shape": "box", "_line": ln_no}
            nodes[nid] = n
            lane_now()["nodes"].append(nid)
        if label is not None:
            lab, flags = split_flags(label.replace("\\n", "<br>"))
            parts = re.split(r"<br\s*/?>", lab, maxsplit=1)
            n["label"] = parts[0].strip()
            if len(parts) > 1:
                n["detail"] = re.sub(r"<br\s*/?>", " · ", parts[1]).strip()
            for f in flags:
                ch = norm_change(f)
                if ch:
                    n["change"] = ch
        if shape:
            n["shape"] = shape
        if cls:
            ch = norm_change(cls)
            if ch:
                n["change"] = ch
            else:
                classes.setdefault(nid, cls)
        return n

    statements: list[tuple[int, str]] = []
    for off, raw in enumerate(body):
        ln_no = base_line + off + 1
        line = re.sub(r"%%.*$", "", raw).strip()
        if not line:
            continue
        statements.extend((ln_no, part) for part in _statements(line))

    for ln_no, s in statements:
        low = s.lower()
        m = re.match(r"^(flowchart|graph)\s*(TB|TD|BT|LR|RL)?\s*$", s, re.I)
        if m:
            d = (m.group(2) or "TB").upper()
            direction = "LR" if d in ("LR", "RL") else "TB"
            continue
        m = re.match(r"^direction\s*:?\s*(TB|TD|BT|LR|RL)\s*$", s, re.I)
        if m:
            direction = "LR" if m.group(1).upper() in ("LR", "RL") else "TB"
            continue
        m = re.match(r"^title\s*:\s*(.*)$", s, re.I)
        if m:
            title = m.group(1).strip()
            continue
        m = re.match(r"^(?:subgraph|lane|group|layer)\s+(.*)$", s, re.I)
        if m:
            spec = m.group(1).strip()
            sm = re.match(r'^([\w.-]+)\s*\[\s*"?(.*?)"?\s*\]\s*$', spec)
            label = sm.group(2) if sm else unquote(spec)
            label, flags = split_flags(label)
            lane = {"label": label, "nodes": [], "_line": ln_no}
            for f in flags:
                ch = norm_change(f)
                if ch:
                    lane["change"] = ch
            lanes.append(lane)
            lane_stack.append(lane)
            continue
        if low == "end":
            if lane_stack:
                lane_stack.pop()
            continue
        if re.match(r"^(classDef|style|linkStyle|click|accTitle|accDescr)\b", s):
            continue
        m = re.match(r"^class\s+([\w.,\s-]+?)\s+([\w-]+)\s*$", s)
        if m:
            ch = norm_change(m.group(2))
            for nid in re.split(r"\s*,\s*", m.group(1).strip()):
                if ch and nid in nodes:
                    nodes[nid]["change"] = ch
                elif ch:
                    touch(nid, None, None, None, ln_no)["change"] = ch
            continue
        # node / edge chain
        pos = 0
        r = _scan_node(s, pos)
        if not r:
            doc.error(ln_no, f"diagram: could not read {s!r}; expected e.g. `api[API server] --> db[(Postgres)]`")
            continue
        nid, label, shape, cls, pos = r
        touch(nid, label, shape, cls, ln_no)
        prev = nid
        ok = True
        while pos < len(s):
            em = _EDGE.match(s, pos)
            if not em or em.end() == pos:
                ok = False
                break
            op = em.group("l1") or em.group("l2") or em.group("l3") or ""
            lab = em.group("lab1") or em.group("lab2") or ""
            pre = em.group("pre") or ""
            pos = em.end()
            r = _scan_node(s, pos)
            if not r:
                ok = False
                break
            nid, label, shape, cls, pos = r
            touch(nid, label, shape, cls, ln_no)
            lab, flags = split_flags(unquote(lab.strip()))
            e = {
                "from": prev, "to": nid, "label": lab,
                "dashed": "." in op or "." in pre,
                "thick": "=" in op or "=" in pre,
                "arrow": op.endswith(">"),
                "both": op.startswith("<"),
                "_line": ln_no,
            }
            for f in flags:
                ch = norm_change(f)
                if ch:
                    e["change"] = ch
            edges.append(e)
            prev = nid
        if not ok:
            doc.error(ln_no, f"diagram: could not read {s[pos:]!r} in {s!r}; write nodes like `db[(Postgres)]` and edges like `-->|label|`")

    # Edges touching an added/removed node inherit that change unless set.
    for e in edges:
        if "change" in e:
            continue
        chs = {nodes.get(e["from"], {}).get("change"), nodes.get(e["to"], {}).get("change")}
        if "removed" in chs:
            e["change"] = "removed"
        elif "added" in chs:
            e["change"] = "added"
    all_lanes = ([default_lane] if default_lane["nodes"] else []) + [ln for ln in lanes if ln["nodes"]]
    if not nodes:
        doc.error(base_line, "```diagram needs nodes and edges, e.g. `web[Web app] --> api[API]`")
    return {"type": "diagram", "title": title, "direction": direction, "lanes": all_lanes, "nodes": nodes, "edges": edges}


def parse_wireframe(doc: Doc, body: list[str], info: str, base_line: int) -> dict:
    blk: dict = {"type": "wireframe", "surface": "browser", "notes": []}
    attrs, bare = info_tokens(info)
    for b in bare:
        lb = b.lower()
        if lb in SURFACES:
            blk["surface"] = lb
        elif lb in ("before", "after"):
            blk["state"] = lb
        elif lb == "skeleton":
            blk["skeleton"] = True
    for k, v in attrs.items():
        if k in ("surface", "url", "title", "caption", "label", "state", "width", "height"):
            blk[k] = v
    items, i = _header_and_body(body, WF_KEYS)
    for off, key, qual, val in items:
        ln = base_line + off + 1
        if key in ("note", "notes"):
            num = re.sub(r"\D", "", qual) if qual else str(len(blk["notes"]) + 1)
            blk["notes"].append({"pin": num or str(len(blk["notes"]) + 1), "text": val, "_line": ln})
        elif key == "skeleton":
            blk["skeleton"] = val.lower() in ("true", "yes", "1", "on")
        elif key == "summary":
            blk["caption"] = val
        else:
            blk[key] = val
    if blk.get("surface", "").lower() not in SURFACES:
        doc.warn(base_line, f"wireframe surface {blk.get('surface')!r} unknown; use one of {', '.join(sorted(SURFACES))}")
        blk["surface"] = "browser"
    blk["surface"] = blk["surface"].lower()
    if "state" in blk:
        blk["state"] = blk["state"].lower()
    html_lines = body[i:]
    blk["html"] = "\n".join(html_lines).strip()
    blk["_html_line"] = base_line + i + 1
    if not blk["html"]:
        doc.error(base_line, "```wireframe needs HTML after its header lines (see the templates in references/wireframes.md)")
    return blk


def parse_json(doc: Doc, body: list[str], info: str, base_line: int) -> dict:
    text = "\n".join(body).strip()
    attrs, bare = info_tokens(info)
    try:
        val = json.loads(text)
    except json.JSONDecodeError:
        return {"type": "markdown", "md": f"```json\n{text}\n```"}
    return {"type": "json", "value": val, "title": attrs.get("title") or (" ".join(bare) if bare else None)}


PARSERS = {
    "diff": parse_diff, "code": parse_code, "files": parse_files, "model": parse_model,
    "api": parse_api, "diagram": parse_diagram, "wireframe": parse_wireframe, "json": parse_json,
}


# --------------------------------------------------------------------------
# document
# --------------------------------------------------------------------------


def _strip_comments(text: str) -> str:
    return re.sub(r"<!--.*?-->", lambda m: "\n" * m.group(0).count("\n"), text, flags=re.S)


def parse(text: str) -> Doc:
    doc = Doc()
    text = _strip_comments(text.replace("\r\n", "\n").replace("\t", "    "))
    lines = text.split("\n")
    i = 0
    if lines and lines[0].strip() == "---":
        j = 1
        while j < len(lines) and lines[j].strip() != "---":
            m = re.match(r"^\s*([\w-]+)\s*:\s*(.*)$", lines[j])
            if m:
                doc.meta[m.group(1).lower()] = unquote(m.group(2))
            j += 1
        i = j + 1

    segments: list[tuple[int, str | dict]] = []  # (line, markdown text | block dict)
    md_buf: list[str] = []
    md_start = i + 1

    def flush_md() -> None:
        nonlocal md_buf, md_start
        if any(x.strip() for x in md_buf):
            segments.append((md_start, "\n".join(md_buf)))
        md_buf = []

    while i < len(lines):
        line = lines[i]
        m = FENCE_RE.match(line)
        if m:
            fence = m.group(2)
            word = (m.group(3) or "").lower()
            info = m.group(4) or ""
            # find the closing fence
            j = i + 1
            while j < len(lines) and not re.match(r"^\s{0,3}" + re.escape(fence[0]) + "{" + str(len(fence)) + r",}\s*$", lines[j]):
                j += 1
            if j >= len(lines):
                doc.error(i + 1, f"fence opened here with {fence} is never closed")
            body = lines[i + 1:j]
            kind = ALIASES.get(word, word)
            if kind in TYPES:
                flush_md()
                blk = PARSERS[kind](doc, body, info, i + 1)
                blk["_line"] = i + 1
                blk["_raw"] = "\n".join(body)
                if blk["type"] not in ("diff", "code"):
                    attrs, bare = info_tokens(info)
                    for b in bare:
                        if b.lower() in ("before", "after"):
                            blk["state"] = b.lower()
                    for k in ("label", "title"):
                        if k in attrs:
                            blk[k] = attrs[k]
                segments.append((i + 1, blk))
                md_start = j + 2
            else:
                if word and word not in LANGS:
                    close = difflib.get_close_matches(word, list(TYPES | set(ALIASES)), n=1, cutoff=0.8)
                    if close:
                        doc.warn(i + 1, f"```{word} is not a block type; did you mean ```{close[0]}?")
                if not md_buf:
                    md_start = i + 1
                md_buf.extend(lines[i:j + 1])
            i = j + 1
            continue
        if not md_buf:
            md_start = i + 1
        md_buf.append(line)
        i += 1
    flush_md()

    # Title + brief
    doc.title = doc.meta.get("title", "")
    doc.brief = doc.meta.get("brief", "") or doc.meta.get("summary", "")
    if segments and isinstance(segments[0][1], str):
        start, mdtext = segments[0][0], segments[0][1]
        mlines = mdtext.split("\n")
        k = 0
        while k < len(mlines) and not mlines[k].strip():
            k += 1
        if k < len(mlines) and re.match(r"^#\s+", mlines[k]) and not doc.title:
            doc.title = re.sub(r"^#\s+", "", mlines[k]).strip().rstrip("#").strip()
            doc.title_line = start + k
            k += 1
            while k < len(mlines) and not mlines[k].strip():
                k += 1
            if not doc.brief and k < len(mlines) and not re.match(r"^(#|>|[-*+]\s|\d+[.)]\s|\||```|~~~)", mlines[k].strip()):
                doc.brief_line = start + k
                para = []
                while k < len(mlines) and mlines[k].strip():
                    para.append(mlines[k].strip())
                    k += 1
                doc.brief = " ".join(para)
            rest = "\n".join(mlines[k:])
            segments[0] = (start + k, rest)
    if not doc.title:
        doc.error(1, "missing title: the file must start with `# Title of the change`")

    # Build block list with layout inference.
    raw_blocks: list[dict] = []
    for line, payload in segments:
        if isinstance(payload, dict):
            raw_blocks.append(payload)
        elif payload.strip():
            raw_blocks.append({"type": "markdown", "md": payload, "_line": line})
    doc.blocks = _group(raw_blocks)
    return doc


def _comparable(b: dict) -> bool:
    if b["type"] in ("diff", "code", "markdown", "files"):
        return False
    return b.get("state") in ("before", "after") or bool(b.get("label"))


def _group(blocks: list[dict]) -> list[dict]:
    out: list[dict] = []
    i = 0
    while i < len(blocks):
        b = blocks[i]
        # before/after (or labelled) runs -> columns
        if _comparable(b):
            run = [b]
            j = i + 1
            while j < len(blocks) and len(run) < 3 and _comparable(blocks[j]):
                run.append(blocks[j])
                j += 1
            if len(run) >= 2:
                cols = [{"label": x.get("label") or (x.get("state") or "").capitalize(), "block": x} for x in run]
                out.append({"type": "columns", "columns": cols, "_line": b["_line"]})
                i = j
                continue
        # consecutive diff/code -> tabs
        if b["type"] in ("diff", "code"):
            run = [b]
            j = i + 1
            while j < len(blocks) and blocks[j]["type"] in ("diff", "code"):
                run.append(blocks[j])
                j += 1
            if len(run) >= 2:
                out.append({"type": "tabs", "tabs": [{"label": x.get("label"), "block": x} for x in run], "_line": b["_line"]})
                i = j
                continue
        out.append(b)
        i += 1
    return out
