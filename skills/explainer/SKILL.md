---
name: explainer
description: >-
  Explain a code change visually. Turns a branch, commit, PR or uncommitted
  work into one self-contained HTML page for reviewers: file map, annotated
  split diffs, data-model and API changes, diagrams and before/after UI
  wireframes. Fully offline: no MCP, no accounts, no network. Use when the user
  asks to explain, recap, summarize, walk through or visualize a change, diff,
  branch, commit or PR, or types /explainer.
---

# explainer

You write a short Markdown file. The `explainer` tool checks it against git
and turns it into `index.html`. Code is always copied from git by the tool:
you never paste code, you only point at it.

## Commands

Use `explainer` if it is on PATH. If not, use
`python3 <folder of this SKILL.md>/scripts/explainer` instead.

| Command | What it does |
|---|---|
| `explainer init` | Makes a draft `explainer.md` with TODOs. Prints the changed files. |
| `explainer show [FILE...]` | Prints the diff with hunk and line numbers. |
| `explainer build` | Checks `explainer.md`. Writes `index.html` or prints errors. |
| `explainer serve` | Optional. Opens the page on localhost; reviewer comments save to `feedback.json`. |
| `explainer feedback` | Prints reviewer comments. |

## Steps (do them in order)

1. **Pick the range.** By default the tool explains everything on this branch
   since it left `main`/`master`, plus uncommitted work. That is usually right.
   Otherwise pass one of: `--commit <sha>`, `--base <ref>`, `--head <ref>`.
   For a GitHub PR: `gh pr checkout <n>`, then `explainer init`.
2. **Run `explainer init`.** Read its output: it lists the changed files and
   says which extra blocks are needed (wireframes, model, api).
3. **Run `explainer show`.** Read the whole diff once. Take notes. Do not
   re-read it later.
4. **Edit the draft** (the path is printed by `init`). Replace every `TODO`.
   Delete blocks that do not apply. The syntax for every block is in
   `references/blocks.md`. Wireframe templates are in `references/wireframes.md`.
5. **Run `explainer build`.** If it prints errors, fix each one at the line
   number it gives and run `build` again. Repeat until it says `OK`.
   Warnings are advice: fix them when they apply.
6. **Tell the user the path to `index.html`** (printed by `build`), plus at
   most 3 lines on what the change does and its main risk. Do not paste
   the explainer into the chat.

## What a good explainer has

1. A title (under 70 characters) and a 1-3 sentence brief under it.
2. 1-3 short paragraphs or bullets: the goal, the key decisions, the risks.
   Use `> [!CAUTION]` for breaking changes and `> [!WARNING]` for risks.
3. If UI changed: `wireframe before` + `wireframe after` blocks.
4. If tables/types changed: `model before` + `model after` blocks.
5. If routes, commands or contracts changed: an `api` block.
6. If the architecture or data flow changed: a `mermaid` flowchart.
7. A `files` block (can be empty: the tool lists every file itself).
8. `## Key changes`: 3 to 8 `diff` / `code` blocks for the most important
   files. Each has a `summary:` and 1-3 `note` lines.
9. Optional: `## Review checklist` with `- [ ] ...` items.

## The two blocks you will use most

````markdown
```diff
file: src/api/auth.ts
summary: Login now creates a session and returns a token pair.
note "const ACCESS_TTL = 60 * 15": Access tokens drop from 30 days to 15 minutes.
note "revoked_at: new Date()": The old refresh token is revoked before a new one is issued.
```

```code
file: src/lib/tokens.ts
lines: 1-20
summary: New helpers that create and hash refresh tokens.
note "randomBytes(32)": 256 bits of randomness.
```
````

- `diff` shows a changed file. `code` shows part of a new or unchanged file.
- **Notes quote code.** Copy a short, exact piece of one line from the
  `explainer show` output inside the quotes. Do not paraphrase it. The build
  fails if the text is not found, and the error suggests the closest lines.
- Two or more `diff`/`code` blocks in a row become tabs automatically.
- Too long? Add `hunks: 1, 3` or `lines: 40-90` (numbers from `explainer show`).

## Rules

- DO ground everything in the diff. If the diff does not show a fact, leave
  it out, or write "(inferred)".
- DO keep notes about *why* and *risk*, not a retelling of the code.
- DO cover the whole piece of work from this conversation, not only the last
  edit. Leave out unrelated changes that were already there.
- DON'T paste code, diffs or secrets into `explainer.md`. Point at them with
  `file:` and quotes.
- DON'T write HTML outside `wireframe` blocks.
- DON'T commit `.explainer/` unless the user asks. It is git-ignored locally.

## Reviewer feedback

The reviewer clicks a line number or the 💬 button and writes a comment. Then
either they press **Copy for the agent** and paste the text to you, or (when
the page was opened with `explainer serve`) you run `explainer feedback`.
Each comment names the file, line, code and `explainer.md` line. For each
comment, fix the code or the explainer, then run `explainer build` again.
