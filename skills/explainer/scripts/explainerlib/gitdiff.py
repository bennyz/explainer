"""Git access for visual-recap: range resolution, changed files, hunks.

Everything here shells out to the local `git` binary. Nothing leaves the
machine.
"""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass, field

WORKTREE = "WORKTREE"
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"


class GitError(RuntimeError):
    pass


class Repo:
    def __init__(self, path: str = "."):
        try:
            out = subprocess.run(
                ["git", "-C", path, "rev-parse", "--show-toplevel"],
                capture_output=True,
                text=True,
                check=True,
            )
        except FileNotFoundError as e:
            raise GitError("git is not installed") from e
        except subprocess.CalledProcessError as e:
            raise GitError(f"not a git repository: {os.path.abspath(path)}") from e
        self.root = out.stdout.strip()

    def git(self, *args: str, ok: tuple[int, ...] = (0,)) -> str:
        p = subprocess.run(
            ["git", "-c", "core.quotepath=off", "-C", self.root, *args],
            capture_output=True,
        )
        if p.returncode not in ok:
            err = p.stderr.decode("utf-8", "replace").strip()
            raise GitError(f"git {' '.join(args)}: {err}")
        return p.stdout.decode("utf-8", "replace")

    def try_git(self, *args: str) -> str | None:
        try:
            out = self.git(*args).strip()
        except GitError:
            return None
        return out or None

    def try_git_raw(self, *args: str) -> str | None:
        """Like try_git but keeps whitespace (for file contents)."""
        try:
            return self.git(*args)
        except GitError:
            return None

    def rev(self, ref: str) -> str:
        sha = self.try_git("rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
        if not sha:
            raise GitError(f"unknown ref: {ref}")
        return sha

    def short(self, sha: str) -> str:
        if sha in (WORKTREE, EMPTY_TREE):
            return "worktree" if sha == WORKTREE else "(empty)"
        return self.try_git("rev-parse", "--short", sha) or sha[:8]

    def is_dirty(self, untracked: bool = True) -> bool:
        args = ["status", "--porcelain"]
        if not untracked:
            args.append("--untracked-files=no")
        return bool(self.git(*args).strip())

    def current_branch(self) -> str | None:
        return self.try_git("symbolic-ref", "--quiet", "--short", "HEAD")

    def default_branch(self) -> str | None:
        cands = []
        ref = self.try_git("symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD")
        if ref:
            cands.append(ref)
        cands += ["origin/main", "origin/master", "main", "master", "origin/trunk", "trunk"]
        for c in cands:
            if self.try_git("rev-parse", "--verify", "--quiet", c + "^{commit}"):
                return c
        return None

    def git_common_dir(self) -> str:
        d = self.git("rev-parse", "--git-common-dir").strip()
        return d if os.path.isabs(d) else os.path.join(self.root, d)

    def exclude_locally(self, pattern: str) -> None:
        """Add a pattern to .git/info/exclude (never touches tracked files)."""
        path = os.path.join(self.git_common_dir(), "info", "exclude")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        existing = ""
        if os.path.exists(path):
            with open(path, encoding="utf-8", errors="replace") as f:
                existing = f.read()
        if pattern in existing.splitlines():
            return
        with open(path, "a", encoding="utf-8") as f:
            if existing and not existing.endswith("\n"):
                f.write("\n")
            f.write(pattern + "\n")


# --------------------------------------------------------------------------
# Ranges
# --------------------------------------------------------------------------


@dataclass
class Range:
    base: str
    head: str  # commit sha or WORKTREE
    base_label: str
    head_label: str
    untracked: bool = True

    @property
    def worktree(self) -> bool:
        return self.head == WORKTREE

    def diff_args(self) -> list[str]:
        return [self.base] if self.worktree else [self.base, self.head]

    def to_json(self) -> dict:
        return {
            "base": self.base,
            "head": self.head,
            "baseLabel": self.base_label,
            "headLabel": self.head_label,
            "untracked": self.untracked,
        }

    @classmethod
    def from_json(cls, d: dict) -> "Range":
        return cls(
            d["base"],
            d["head"],
            d.get("baseLabel", d["base"][:8]),
            d.get("headLabel", d["head"][:8]),
            d.get("untracked", True),
        )


def _parent_or_empty(repo: Repo, sha: str) -> tuple[str, bool]:
    parent = repo.try_git("rev-parse", "--verify", "--quiet", sha + "^")
    return (parent, True) if parent else (EMPTY_TREE, False)


def resolve_range(
    repo: Repo,
    base: str | None = None,
    head: str | None = None,
    commit: str | None = None,
    untracked: bool = True,
) -> Range:
    """Turn user-ish refs into a concrete, reproducible range.

    Defaults (no flags): everything on the current branch since it forked from
    the default branch, plus uncommitted work. On the default branch itself:
    just the uncommitted work, or the last commit when the tree is clean.
    """
    if commit:
        sha = repo.rev(commit)
        parent, has_parent = _parent_or_empty(repo, sha)
        return Range(parent, sha, f"{commit}^" if has_parent else "(root)", commit, untracked)

    if head and head.upper() == WORKTREE:
        head_sha: str | None = WORKTREE
    elif head:
        head_sha = repo.rev(head)
    else:
        head_sha = None

    branch = repo.current_branch()

    if base:
        base_sha, base_label = repo.rev(base), base
        if head_sha is None:
            head_sha = WORKTREE if repo.is_dirty(untracked) else repo.rev("HEAD")
    else:
        anchor = repo.rev("HEAD") if head_sha in (None, WORKTREE) else head_sha
        dflt = repo.default_branch()
        mb = repo.try_git("merge-base", anchor, dflt) if dflt else None
        dirty = head_sha in (None, WORKTREE) and repo.is_dirty(untracked)
        if head_sha is None:
            head_sha = WORKTREE if dirty else anchor
        if mb and mb != anchor:
            base_sha, base_label = mb, f"{dflt} (merge-base)"
        elif head_sha == WORKTREE:
            base_sha, base_label = anchor, "HEAD"
        else:
            base_sha, has_parent = _parent_or_empty(repo, anchor)
            base_label = "HEAD^" if has_parent else "(root)"

    if head_sha == WORKTREE:
        head_label = f"{branch or 'HEAD'} + working tree"
    elif head:
        head_label = head
    elif branch and head_sha == repo.try_git("rev-parse", "HEAD"):
        head_label = branch
    else:
        head_label = repo.short(head_sha)
    return Range(base_sha, head_sha, base_label, head_label, untracked)


def commits_in_range(repo: Repo, rng: Range, limit: int = 60) -> list[dict]:
    head = "HEAD" if rng.worktree else rng.head
    spec = [head] if rng.base == EMPTY_TREE else [f"{rng.base}..{head}"]
    out = repo.try_git("log", f"-{limit}", "--format=%h%x09%an%x09%ad%x09%s", "--date=short", *spec)
    commits = []
    for line in (out or "").splitlines():
        parts = line.split("\t", 3)
        if len(parts) == 4:
            commits.append({"sha": parts[0], "author": parts[1], "date": parts[2], "subject": parts[3]})
    return commits


# --------------------------------------------------------------------------
# Changed files
# --------------------------------------------------------------------------

GENERATED_NAMES = {
    "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "bun.lockb", "bun.lock",
    "Cargo.lock", "go.sum", "poetry.lock", "uv.lock", "Pipfile.lock",
    "Gemfile.lock", "composer.lock", "flake.lock", "mix.lock", "pubspec.lock",
}
GENERATED_RE = re.compile(
    r"(^|/)(dist|build|vendor|node_modules|__generated__|generated|\.next|coverage)/"
    r"|\.min\.(js|css)$|\.map$|\.snap$|\.pb\.go$|_pb2\.py$|zz_generated|\.generated\."
)

CATEGORY_RULES: list[tuple[str, re.Pattern]] = [
    ("test", re.compile(r"(^|/)(tests?|__tests__|spec|e2e)/|(_test|\.test|\.spec|_spec)\.\w+$|(^|/)test_[^/]+\.py$")),
    ("schema", re.compile(r"(^|/)(migrations?|migrate|schema|db)/|\.sql$|schema\.(prisma|graphql|rb)$|\.prisma$|\.proto$|\.graphql$|models?\.(py|rb|ts|go)$")),
    ("api", re.compile(r"(^|/)(api|routes?|handlers?|controllers?|endpoints?|server|rpc)/|openapi\.(ya?ml|json)$|swagger|router\.\w+$")),
    ("ui", re.compile(r"\.(tsx|jsx|vue|svelte|astro|css|scss|sass|less|html|erb|hbs)$|(^|/)(components?|pages|views|screens|ui|app/routes)/")),
    ("config", re.compile(r"(^|/)(\.github|\.gitlab|deploy|k8s|helm|charts|terraform|infra)/|Dockerfile|Makefile$|\.(ya?ml|toml|ini|cfg|conf|env\.example)$|(^|/)package\.json$|go\.mod$|Cargo\.toml$|pyproject\.toml$")),
    ("docs", re.compile(r"\.(md|mdx|rst|txt|adoc)$|(^|/)docs?/")),
]


def is_generated(path: str) -> bool:
    return os.path.basename(path) in GENERATED_NAMES or bool(GENERATED_RE.search(path))


def categorize(path: str) -> str:
    for name, rx in CATEGORY_RULES:
        if rx.search(path):
            return name
    return "code"


@dataclass
class FileChange:
    path: str
    old_path: str | None
    status: str  # A M D R C T
    similarity: int | None = None
    added: int = 0
    deleted: int = 0
    binary: bool = False
    untracked: bool = False

    @property
    def generated(self) -> bool:
        return is_generated(self.path)

    @property
    def category(self) -> str:
        return categorize(self.path)

    @property
    def change(self) -> str:
        return {"A": "added", "D": "removed", "R": "renamed", "C": "added"}.get(self.status, "modified")


def _read_untracked(root: str, rel: str) -> tuple[int, bool]:
    full = os.path.join(root, rel)
    try:
        with open(full, "rb") as f:
            data = f.read()
    except OSError:
        return 0, True
    if b"\0" in data[:8000]:
        return 0, True
    n = data.count(b"\n") + (1 if data and not data.endswith(b"\n") else 0)
    return n, False


def list_changes(repo: Repo, rng: Range, exclude_prefixes: tuple[str, ...] = ()) -> list[FileChange]:
    changes: dict[str, FileChange] = {}

    toks = repo.git("diff", "-M", "-z", "--name-status", *rng.diff_args()).split("\0")
    i = 0
    while i < len(toks):
        st = toks[i]
        if not st:
            i += 1
            continue
        code = st[0]
        if code in "RC":
            old, new = toks[i + 1], toks[i + 2]
            i += 3
            sim = int(st[1:]) if st[1:].isdigit() else None
            changes[new] = FileChange(new, old, code, sim)
        else:
            p = toks[i + 1]
            i += 2
            changes[p] = FileChange(p, None, "M" if code in "TU" else code)

    toks = repo.git("diff", "-M", "-z", "--numstat", *rng.diff_args()).split("\0")
    i = 0
    while i < len(toks):
        t = toks[i]
        if not t:
            i += 1
            continue
        parts = t.split("\t", 2)
        if len(parts) < 3:
            i += 1
            continue
        a, d, p = parts
        if p == "":
            p = toks[i + 2]
            i += 3
        else:
            i += 1
        fc = changes.get(p)
        if fc is None:
            continue
        if a == "-":
            fc.binary = True
        else:
            fc.added, fc.deleted = int(a), int(d)

    if rng.worktree and rng.untracked:
        for p in repo.git("ls-files", "-z", "--others", "--exclude-standard").split("\0"):
            if not p or p in changes or os.path.isdir(os.path.join(repo.root, p)):
                continue
            n, binary = _read_untracked(repo.root, p)
            changes[p] = FileChange(p, None, "A", None, n, 0, binary, untracked=True)

    out = [c for c in changes.values() if not any(c.path.startswith(x) for x in exclude_prefixes)]
    out.sort(key=lambda c: c.path)
    return out


# --------------------------------------------------------------------------
# Hunks
# --------------------------------------------------------------------------

HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@ ?(.*)$")


@dataclass
class Line:
    kind: str  # ' ' context, '-' removed, '+' added
    old: int | None
    new: int | None
    text: str


@dataclass
class Hunk:
    index: int  # 1-based
    old_start: int
    old_len: int
    new_start: int
    new_len: int
    section: str
    lines: list[Line] = field(default_factory=list)

    @property
    def old_end(self) -> int:
        return self.old_start + max(self.old_len, 1) - 1

    @property
    def new_end(self) -> int:
        return self.new_start + max(self.new_len, 1) - 1


def parse_hunks(text: str) -> list[Hunk]:
    hunks: list[Hunk] = []
    cur: Hunk | None = None
    o = n = rem_o = rem_n = 0
    for raw in text.split("\n"):
        m = HUNK_RE.match(raw)
        if m:
            os_, ol, ns, nl, sec = m.groups()
            cur = Hunk(
                len(hunks) + 1,
                int(os_),
                int(ol) if ol is not None else 1,
                int(ns),
                int(nl) if nl is not None else 1,
                sec.strip(),
            )
            hunks.append(cur)
            o, n, rem_o, rem_n = cur.old_start, cur.new_start, cur.old_len, cur.new_len
            continue
        if cur is None or not raw:
            continue
        k = raw[0]
        if k == "\\":
            continue
        if k == " ":
            cur.lines.append(Line(" ", o, n, raw[1:]))
            o, n, rem_o, rem_n = o + 1, n + 1, rem_o - 1, rem_n - 1
        elif k == "-":
            cur.lines.append(Line("-", o, None, raw[1:]))
            o, rem_o = o + 1, rem_o - 1
        elif k == "+":
            cur.lines.append(Line("+", None, n, raw[1:]))
            n, rem_n = n + 1, rem_n - 1
        else:
            cur = None
            continue
        if rem_o <= 0 and rem_n <= 0:
            cur = None
    return hunks


def file_hunks(
    repo: Repo,
    rng: Range,
    fc: FileChange,
    context: int = 3,
    function_context: bool = False,
    ignore_ws: bool = False,
) -> list[Hunk]:
    if fc.binary:
        return []
    opts = [f"-U{context}"]
    if function_context:
        opts.append("--function-context")
    if ignore_ws:
        opts.append("-w")
    if fc.untracked:
        out = repo.git("diff", "--no-index", *opts, "--", "/dev/null", fc.path, ok=(0, 1))
    else:
        paths = [fc.path] + ([fc.old_path] if fc.old_path else [])
        out = repo.git("diff", "-M", *opts, *rng.diff_args(), "--", *paths)
    return parse_hunks(out)


def read_blob(repo: Repo, rng: Range, fc: FileChange | None, path: str, side: str = "after") -> str | None:
    """Return file content on one side of the range, or None if absent."""
    if side == "before":
        if fc is not None and fc.status == "A":
            return None
        src = (fc.old_path if fc and fc.old_path else path)
        if rng.base == EMPTY_TREE:
            return None
        return repo.try_git_raw("show", f"{rng.base}:{src}")
    if fc is not None and fc.status == "D":
        return None
    if rng.worktree:
        full = os.path.join(repo.root, path)
        if not os.path.isfile(full):
            return None
        with open(full, "rb") as f:
            return f.read().decode("utf-8", "replace")
    return repo.try_git_raw("show", f"{rng.head}:{path}")
