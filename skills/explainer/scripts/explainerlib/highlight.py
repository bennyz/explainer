"""Tiny per-line syntax highlighter (no dependencies).

It is deliberately approximate: diff excerpts are short and often start
mid-construct, so a line-local tokenizer is about as good as a real parser
here. Output is a list of (css_class | None, text) covering the whole line.
"""

from __future__ import annotations

import os
import re

EXT_LANG = {
    "js": "js", "jsx": "js", "mjs": "js", "cjs": "js", "ts": "js", "tsx": "js", "mts": "js", "cts": "js",
    "py": "py", "pyi": "py",
    "go": "go",
    "rs": "rust",
    "java": "java", "kt": "java", "kts": "java", "scala": "java", "cs": "java", "swift": "java", "dart": "java",
    "c": "c", "h": "c", "cc": "c", "cpp": "c", "cxx": "c", "hpp": "c", "m": "c", "mm": "c", "zig": "c",
    "rb": "ruby", "rake": "ruby",
    "php": "php",
    "sh": "sh", "bash": "sh", "zsh": "sh", "fish": "sh", "ksh": "sh",
    "sql": "sql", "psql": "sql",
    "css": "css", "scss": "css", "sass": "css", "less": "css",
    "html": "html", "htm": "html", "xml": "html", "svg": "html", "vue": "html", "svelte": "html", "astro": "html",
    "json": "json", "jsonc": "json", "json5": "json",
    "yaml": "yaml", "yml": "yaml", "toml": "yaml", "ini": "yaml", "cfg": "yaml", "conf": "yaml",
    "lua": "lua", "hs": "lua",
    "ex": "ruby", "exs": "ruby",
    "nix": "sh", "tf": "c", "hcl": "c", "proto": "c", "graphql": "c", "gql": "c", "prisma": "c",
    "md": "text", "mdx": "text", "txt": "text", "rst": "text",
}
NAME_LANG = {"dockerfile": "sh", "makefile": "sh", "justfile": "sh", "containerfile": "sh", "gemfile": "ruby", "rakefile": "ruby"}

_KW = {
    "js": "abstract as async await break case catch class const constructor continue debugger declare default delete do else enum export extends finally for from function get if implements import in infer instanceof interface keyof let module namespace new of package private protected public readonly return satisfies set static super switch this throw try type typeof var void while with yield",
    "py": "and as assert async await break case class continue def del elif else except finally for from global if import in is lambda match nonlocal not or pass raise return try while with yield self cls",
    "go": "break case chan const continue default defer else fallthrough for func go goto if import interface map package range return select struct switch type var",
    "rust": "as async await break const continue crate dyn else enum extern fn for if impl in let loop match mod move mut pub ref return self Self static struct super trait type unsafe use where while",
    "java": "abstract assert break case catch class const continue default do else enum extends final finally for fun func goto if implements import in instanceof interface internal is let namespace new object override package private protected public return sealed static super switch this throw throws try val var void when while using async await guard struct protocol extension",
    "c": "auto break case char class const constexpr continue default delete do double else enum explicit extern float for friend goto if inline int long namespace new noexcept operator private protected public register return short signed sizeof static struct switch template this throw try typedef typename union unsigned using virtual void volatile while include define ifdef ifndef endif pragma message service rpc returns model resource variable module provider output locals data",
    "ruby": "alias and begin break case class def defined do else elsif end ensure false for if in module next nil not or redo rescue retry return self super then true undef unless until when while yield defmodule defp defstruct fn",
    "php": "abstract and array as break callable case catch class clone const continue declare default do echo else elseif empty enddeclare endfor endforeach endif endswitch endwhile extends final finally fn for foreach function global goto if implements include instanceof insteadof interface isset list match namespace new or print private protected public readonly require return static switch throw trait try unset use var while yield",
    "sh": "if then else elif fi for while until do done case esac in function return local export readonly declare set unset shift exit source alias echo cd FROM RUN CMD COPY ADD ENV ARG WORKDIR EXPOSE ENTRYPOINT USER VOLUME LABEL let inherit with rec",
    "sql": "select from where insert into values update set delete create table alter add drop column index unique primary key foreign references not null default constraint on join left right inner outer full cross group by order having limit offset as and or in is exists between like case when then else end begin commit rollback transaction returning view trigger function returns language if cascade restrict serial bigserial text varchar integer bigint boolean timestamp timestamptz uuid jsonb json date numeric with distinct union all using grant revoke schema type enum check",
    "lua": "and break do else elseif end false for function goto if in local nil not or repeat return then true until while let where module import data instance",
}
_LIT = {"true", "false", "null", "undefined", "None", "True", "False", "nil", "NaN", "Infinity", "iota"}

_LINE_COMMENT = {
    "js": "//", "go": "//", "rust": "//", "java": "//", "c": "//", "php": "//",
    "py": "#", "ruby": "#", "sh": "#", "yaml": "#", "sql": "--", "lua": "--",
}
_BLOCK_COMMENT = {"js", "go", "rust", "java", "c", "php", "css", "sql"}

_NUM = r"\b(?:0[xX][\da-fA-F_]+|0[bB][01_]+|\d[\d_]*(?:\.\d+)?(?:[eE][+-]?\d+)?)[a-zA-Z%]*\b"
_DQ = r'"(?:[^"\\]|\\.)*"?'
_SQ = r"'(?:[^'\\]|\\.)*'?"
_BT = r"`(?:[^`\\]|\\.)*`?"

_cache: dict[str, re.Pattern] = {}


def lang_for(path: str | None, explicit: str | None = None) -> str:
    if explicit:
        e = explicit.lower()
        return EXT_LANG.get(e, e if e in _KW or e in ("css", "html", "json", "yaml", "text") else "text")
    if not path:
        return "text"
    base = os.path.basename(path).lower()
    if base in NAME_LANG:
        return NAME_LANG[base]
    if base.startswith(".env"):
        return "sh"
    ext = base.rsplit(".", 1)[-1] if "." in base else ""
    return EXT_LANG.get(ext, "text")


def _pattern(lang: str) -> re.Pattern:
    if lang in _cache:
        return _cache[lang]
    parts: list[str] = []
    if lang == "html":
        parts = [r"(?P<com><!--.*?(?:-->|$))", r"(?P<tag></?[A-Za-z][\w:.-]*|/?>)", r"(?P<attr>[@:]?[\w:.-]+)(?==)", f"(?P<str>{_DQ}|{_SQ})"]
    elif lang == "css":
        parts = [r"(?P<com>/\*.*?(?:\*/|$))", f"(?P<str>{_DQ}|{_SQ})", r"(?P<attr>--?[\w-]+)(?=\s*:)", r"(?P<num>#[\da-fA-F]{3,8}\b|" + _NUM + ")", r"(?P<kw>@[\w-]+|!important)", r"(?P<fn>[\w-]+)(?=\()"]
    elif lang == "json":
        parts = [r"(?P<attr>" + _DQ + r")(?=\s*:)", f"(?P<str>{_DQ})", f"(?P<num>-?{_NUM})", r"(?P<lit>\b(?:true|false|null)\b)", r"(?P<com>//.*$)"]
    elif lang == "yaml":
        parts = [r"(?P<com>(?:^|(?<=\s))#.*$)", r"(?P<attr>^\s*-?\s*[\w.\-\"']+)(?=\s*[:=])", r"(?P<kw>^\s*\[[^\]]+\])", f"(?P<str>{_DQ}|{_SQ})", f"(?P<num>{_NUM})", r"(?P<lit>\b(?:true|false|null|yes|no|on|off)\b)"]
    elif lang == "text":
        parts = [r"(?P<str>`[^`]+`)"]
    else:
        com = []
        lc = _LINE_COMMENT.get(lang)
        if lc:
            com.append(re.escape(lc) + ".*$")
        if lang in _BLOCK_COMMENT:
            com.append(r"/\*.*?(?:\*/|$)")
        if lang == "py":
            parts.append(r'(?P<str2>[rbfuRBFU]{0,2}(?:"""|\'\'\').*?(?:"""|\'\'\'|$))')
        if com:
            parts.append(f"(?P<com>{'|'.join(com)})")
        strs = [_DQ, _SQ] if lang != "rust" else [_DQ]
        if lang in ("js", "go", "sh"):
            strs.append(_BT)
        parts.append(f"(?P<str>{'|'.join(strs)})")
        if lang == "py":
            parts.append(r"(?P<deco>@[\w.]+)")
        if lang == "sh":
            parts.append(r"(?P<attr>\$\{?[\w@#?*!-]+\}?)")
        if lang == "rust":
            parts.append(r"(?P<deco>#!?\[[^\]]*\]|\b\w+!)")
        if lang == "java":
            parts.append(r"(?P<deco>@\w+)")
        parts.append(f"(?P<num>{_NUM})")
        parts.append(r"(?P<word>[A-Za-z_$][\w$]*)")
    flags = re.IGNORECASE if lang == "sql" else 0
    pat = re.compile("|".join(parts), flags)
    _cache[lang] = pat
    return pat


def tokens(line: str, lang: str) -> list[tuple[str | None, str]]:
    if not line:
        return []
    if lang in _BLOCK_COMMENT and re.match(r"^\s*(\*(\s|/|$)|/\*)", line) and lang != "sql":
        return [("com", line)]
    pat = _pattern(lang)
    kws = _KW.get(lang, set())
    if isinstance(kws, str):
        kws = set(kws.split())
        if lang == "sql":
            kws = {k.lower() for k in kws}
        _KW[lang] = kws  # type: ignore[assignment]
    out: list[tuple[str | None, str]] = []
    pos = 0
    for m in pat.finditer(line):
        s, e = m.span()
        if s == e:
            continue
        if s > pos:
            out.append((None, line[pos:s]))
        kind = m.lastgroup
        text = m.group()
        if kind == "word":
            key = text.lower() if lang == "sql" else text
            if key in kws:
                cls: str | None = "kw"
            elif text in _LIT:
                cls = "lit"
            elif line[e:e + 1] == "(":
                cls = "fn"
            elif text[:1].isupper() and lang not in ("sql", "sh") and len(text) > 1:
                cls = "ty"
            else:
                cls = None
        elif kind == "str2":
            cls = "str"
        else:
            cls = kind
        out.append((cls, text))
        pos = e
    if pos < len(line):
        out.append((None, line[pos:]))
    return out
