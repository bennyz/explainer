# explainer

An agent skill that turns a git change (branch, commit, PR or uncommitted
work) into one self-contained HTML page for reviewers. The page has a file
tree, split diffs with notes, data-model and API changes, diagrams and UI
wireframes.

It needs git and Python 3.9+ and nothing else. It makes no network calls and
uses no MCP. It was inspired by
[visual-recap](https://github.com/BuilderIO/skills/tree/main/skills/visual-recap).

## Install

```sh
./install.sh              # links ~/.claude/skills/explainer and ~/.local/bin/explainer
./install.sh --uninstall
```

Claude Code and opencode (≥ 1.4) both read `~/.claude/skills`.

## Use

Ask the agent to "explain this branch", or run `/explainer`. It runs:

```sh
explainer init     # draft .explainer/<branch>/explainer.md, list changed files
explainer show     # diff with hunk and line numbers
explainer build    # check the draft against git, write index.html
```

Other ranges: `init --commit <sha>`, `--base <ref>`, `--head <ref>`.

To leave feedback, click a line number or 💬, then use **Copy for the agent**.
Alternatively, use `explainer serve` to save comments to `feedback.json`, and
the agent reads them with `explainer feedback`.

## Design

The draft is plain Markdown with a few line-based fenced blocks, so weaker
models (GLM, DeepSeek, Haiku) can write it reliably:

- Code comes from git, never from the model. Notes anchor by quoting a piece
  of the line, and the build fails if the quote isn't in the diff.
- `init` writes the scaffold, and `build` refuses to finish while TODOs are
  left. Errors are `explainer.md:LINE: …` with a fix.
- Diagrams use Mermaid flowchart syntax, rendered offline.

Syntax: [`blocks.md`](skills/explainer/references/blocks.md). Wireframe
templates: [`wireframes.md`](skills/explainer/references/wireframes.md).

## Test

```sh
python3 -m unittest discover -s tests
```
