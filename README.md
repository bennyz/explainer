# explainer

Turn a branch, commit, PR or uncommitted work into **one self-contained HTML
page** that explains the change to a reviewer: a file map, split diffs with
numbered notes, before/after data models, API contracts, flow diagrams and UI
wireframes. A reviewer gets the shape of the change before reading raw diffs.

It is an agent skill (Claude Code, opencode, anything that can run a shell
command) plus a small CLI. It needs only `git` and Python 3.9+ (standard
library only). It makes no network calls and uses no MCP, accounts or hosted
app. The output is a single `index.html` you can open, attach to a PR, or
send to someone.

Inspired by [BuilderIO's visual-recap](https://github.com/BuilderIO/skills/tree/main/skills/visual-recap),
which renders through a hosted Plan app over MCP. This one is local, and it
is built so that smaller models can drive it reliably.

## Install

```sh
./install.sh            # links ~/.claude/skills/explainer and ~/.local/bin/explainer
./install.sh --uninstall
```

`~/.claude/skills` is read by Claude Code and by opencode ≥ 1.4, so the same
install works for Claude, GLM, DeepSeek, Qwen and other models in opencode.

## Use

In a git repo, ask your agent to *"explain this branch"* (or `/explainer`).
The agent runs:

```sh
explainer init      # draft .explainer/<branch>/explainer.md with TODOs, list changed files
explainer show      # the diff with hunk + line numbers
# ...agent fills in explainer.md...
explainer build     # validate against git, write .explainer/<branch>/index.html
```

You can run the same commands yourself. Other ranges: `explainer init --commit <sha>`,
`--base origin/main`, `--head <ref>`; for a PR, `gh pr checkout <n>` first.

### Feedback loop

Click any line number or the 💬 on any block to comment. Then either:

- press **Copy for the agent** and paste the text into the chat, or
- open the page with `explainer serve`: comments are saved to
  `feedback.json` and the agent reads them with `explainer feedback`.

Each comment carries the file, line, code and the `explainer.md` line it came
from, so the agent knows exactly what to change.

## Why it works with smaller models

- **Plain Markdown in, no JSON or MDX.** Special blocks are fenced, and their
  bodies are one `key: value` or one item per line. Nothing needs escaping or
  nesting. Tabs and before/after columns are inferred from block order.
- **The tool scaffolds the draft.** `init` picks the key files, adds
  wireframe/model blocks when UI or schema files changed, and leaves `TODO`s.
  The build refuses to finish while any `TODO` is left.
- **Code is never retyped.** Diffs and code come straight from git. Notes
  anchor by **quoting** a piece of the line (`note "ACCESS_TTL": …`), not by
  counting lines. A wrong quote fails the build with the closest real lines
  as suggestions.
- **Errors say what to do.** Every problem is `explainer.md:LINE: error: …`
  with a concrete fix, and every command ends with a `NEXT:` line.
- **Familiar syntax where it exists.** Diagrams are Mermaid flowcharts,
  callouts are GitHub `> [!WARNING]` alerts, and checklists are `- [ ]`.
- **Guardrails.** It checks that files exist in the diff, warns when UI
  changed with no wireframe or a schema changed with no model, and enforces
  size budgets.

## Layout

```
skills/explainer/
  SKILL.md                   short, step-by-step instructions for the agent
  references/blocks.md       full syntax with copyable examples
  references/wireframes.md   wireframe rules + 8 templates
  scripts/explainer          CLI (init / show / build / serve / feedback)
  scripts/explainerlib/      parser, git layer, renderer, assets (CSS/JS)
tests/                       python3 -m unittest discover -s tests
```

Output lives in `<repo>/.explainer/<slug>/` (`explainer.md`, `index.html`,
`feedback.json`). The folder is added to `.git/info/exclude`, so it never
shows up in `git status` and is never committed by accident.
