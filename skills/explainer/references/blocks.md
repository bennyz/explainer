# explainer.md syntax

`explainer.md` is normal Markdown plus a few special fenced blocks. Everything
outside those blocks is rendered as Markdown prose.

- Line 1 is the title: `# Title of the change`
- The paragraph right under it is the brief (1-3 sentences).
- `<!-- comments -->` are ignored. Use them for your own notes.
- Each special block is a fence whose first word is the block type:
  ` ```diff `, ` ```code `, ` ```files `, ` ```model `, ` ```api `,
  ` ```mermaid `, ` ```wireframe `, ` ```json `.
- Extra words on the fence line can come in any order after the type:
  ` ```wireframe popover before ` and ` ```wireframe before popover ` are the
  same. `before` / `after` work on `wireframe`, `model`, `api` and `mermaid`.
- Inside a block, one thing per line. No quotes to escape, no nesting.
- Any other fence (` ```ts `, ` ```sh ` …) is an ordinary code sample.

Contents: [Prose](#prose) · [files](#files) · [diff](#diff) · [code](#code) ·
[model](#model) · [api](#api) · [mermaid](#mermaid-diagrams) ·
[wireframe](#wireframe) · [json](#json) · [Layout](#layout-rules) ·
[Change flags](#change-flags)

---

## Prose

Plain Markdown: `##` headings (these become the page's top navigation),
paragraphs, lists, tables, `inline code`, **bold**, links.

Callouts use the GitHub alert syntax:

```markdown
> [!CAUTION]
> `login()` now returns `{ accessToken }` instead of `{ token }`.

> [!WARNING]
> The migration drops `users.legacy_token`; everyone is logged out once.

> [!NOTE]
> Rate limits are unchanged.
```

| Alert | Shown as |
|---|---|
| `[!CAUTION]` / `[!BREAKING]` | red "Breaking change" |
| `[!WARNING]` / `[!RISK]` | amber "Risk" |
| `[!IMPORTANT]` | purple "Important" |
| `[!NOTE]` | blue "Note" |
| `[!TIP]` | green "Tip" |
| `[!QUESTION]` | "Open question" |

Add your own title after the tag: `> [!WARNING] Migration order`.

Task lists become checkboxes the reviewer can tick (saved in their browser):

```markdown
## Review checklist

- [ ] Every client reads `accessToken`
- [ ] Deploy note mentions the forced logout
```

A changed file's path in backticks, like `` `src/api/auth.ts` ``, becomes a
link to that file's diff.

---

## files

The file tree. It is built from git automatically, so it can be empty. Add one
line per file you want to annotate: `path: note`.

````markdown
```files
src/api/auth.ts: session issuing and refresh rotation
migrations/002_sessions.sql: new table; drops legacy_token
```
````

Every path must be in the diff (the build tells you if not, and suggests the
closest path).

---

## diff

Shows the real change to one file, side by side. The tool reads it from git.

````markdown
```diff
file: src/api/auth.ts
summary: Login now creates a session row and returns an access/refresh pair.
note "const ACCESS_TTL = 60 * 15": Access tokens drop from 30 days to 15 minutes.
note "legacy_token": The old column is no longer written.
note L42: Any line number on the new side also works.
note before L12: Use `before` for a line that was removed.
hunks: 1, 3
```
````

| Line | Meaning |
|---|---|
| `file:` | **Required.** Path as printed by `explainer show`. |
| `summary:` | **Required.** One sentence: what changed and why. |
| `note "text": explanation` | A numbered note under the line that contains `text`. Copy the text exactly from one line of `explainer show`. Searches added lines first, then unchanged, then removed lines. |
| `note L42: explanation` | Note on new-side line 42 (second number column in `explainer show`). |
| `note before L12: …` | Note on old-side line 12 (first number column). |
| `note: explanation` | A note with no line; shown above the diff. |
| `hunks: 1, 3` | Show only those hunks (numbers from `explainer show`). |
| `lines: 40-90` | Show only hunks that touch new-side lines 40-90. |
| `mode: unified` | One column instead of side by side. |
| `context: 10` | More unchanged lines around each change (`function` = whole function). |
| `whitespace: ignore` | Hide whitespace-only changes. |
| `label: Auth` | Tab label (default: the file name). |

Keep each diff under about 150 lines. Use `hunks:` or `lines:` to trim.

---

## code

Shows lines of one file (new by default), with notes. Use it for **new files**
or for unchanged code the reviewer needs for context.

````markdown
```code
file: src/lib/tokens.ts
lines: 1-20
summary: Token helpers: random refresh tokens, stored only as SHA-256 hashes.
note "randomBytes(32)": 32 bytes = 256 bits of entropy.
note L9: Hash, not encrypt: the original token is never needed again.
```
````

Same lines as `diff`, plus `side: before` to show the old version of a file.
Added lines are tinted green when the file was modified.

---

## model

Tables, types or entities. One `entity` line, then one field per line:
`name type [flags] # note`.

````markdown
```model
entity sessions [added]
  id uuid [pk]
  user_id uuid -> users.id     # ON DELETE CASCADE
  refresh_hash text            # SHA-256 of the token
  revoked_at timestamptz [null]
entity users [modified]
  role text [was varchar(20)]
  legacy_token text [removed]
relation sessions.user_id -> users.id n:1
```
````

- `entity Name` (or `table Name`) starts an entity. Flags: `[added]`,
  `[removed]`, `[modified]`, `[was OldName]`.
- Field flags: `[added]` `[removed]` `[modified]` `[was oldtype]` `[pk]`
  `[fk]` `[null]` `[unique]`, comma-separated: `[added, unique]`.
- `-> other.field` marks a foreign key.
- `# text` at the end is a note.

**Before/after:** write two blocks, `model before` then `model after`. The
tool lines the entities up side by side and fills in missing flags itself
(a field only in "after" is `added`, a changed type gets `was`).

````markdown
```model before
entity users
  role varchar(20)
  legacy_token text
```

```model after
entity users
  role text
```
````

---

## api

Endpoints, CLI commands, RPCs or events. Start each with `METHOD path`.
`METHOD` can be any HTTP verb or `CLI`, `RPC`, `EVENT`, `QUERY`, `MUTATION`,
`WS`, `FN`, `HOOK`, `TOOL`.

````markdown
```api
POST /api/sessions/refresh [added]
Exchanges a refresh token for a new pair. The old token stops working.
auth: none (the refresh token is the credential)
param body refreshToken string required: the token from login
request application/json:
{"refreshToken": "q3J..."}
response 200: New token pair
{"accessToken": "eyJ...", "refreshToken": "Zx9...", "expiresIn": 900}
response 401: Expired or revoked

DELETE /api/sessions [added]
Signs the user out everywhere.
response 204: Done

CLI explainer build [added]
param flag --open bool: open the page in a browser
```
````

| Line | Meaning |
|---|---|
| `METHOD /path [flags]` | Starts an endpoint. Flags: `[added]` `[removed]` `[modified]` `[deprecated]`. |
| any other text | Description. |
| `auth: …` | How it is authenticated. |
| `param <in> <name> <type> [required] [flags]: note` | `<in>` is `path`, `query`, `header`, `body`, `cookie`, `arg`, `flag` or `env`. |
| `request [content-type]:` | The JSON on the next lines is the request example. |
| `response <status> [flags]: description` | The JSON on the next lines (optional) is the example. |

Write each example as **one valid JSON value** (no comments, no trailing
commas). It becomes a collapsible JSON viewer. One endpoint can have many
`response` lines. Put several endpoints in the same block.

---

## mermaid (diagrams)

Architecture or data flow. Write a normal Mermaid **flowchart**; the tool
draws it itself (offline). Mark changes with `:::added`, `:::removed`,
`:::modified`.

````markdown
```mermaid
flowchart LR
  subgraph Client
    app[Web app]
    menu[Account menu]:::modified
  end
  subgraph API
    login[POST /api/login]:::modified
    refresh[POST /api/sessions/refresh]:::added
  end
  subgraph Database
    sessions[(sessions)]:::added
  end
  app -->|email + password| login
  login -->|insert hash| sessions
  app -->|refresh token| refresh
  refresh -.->|rotate| sessions
```
````

Supported: `flowchart LR` / `TB`, `subgraph Name` … `end` (drawn as
columns/rows), shapes `[box]` `(round)` `([pill])` `[(database)]`
`{decision}`, edges `-->` `---` `-.->` `==>` `<-->`, labels `-->|text|` or
`-- text -->`, `A --> B --> C` chains, `class a,b added`, and `<br>` in a label
for a second line. Edges touching an added/removed node are coloured
automatically. Use 2D layouts (subgraphs) rather than one long chain.
` ```diagram ` is the same block. A line the tool can't read fails the build.

How it is laid out:

- Subgraphs are drawn in the order you write them: left to right in `LR`,
  top to bottom in `TB`. Nodes outside any subgraph get a column (a row in
  `TB`) per step of the flow.
- A subgraph stacks its nodes in flow order: a node comes after the nodes that
  point to it, so a node nothing points to goes first.
- Inside a subgraph, connect neighbours. An edge that skips over other boxes
  of its subgraph, or crosses a whole subgraph to reach another, has to detour
  around them, and the build warns about it. Move one end into another
  subgraph (or one of its own) next to what it connects to.

---

## wireframe

A mockup of the UI. The body is HTML; the tool draws the frame and the theme.
See `wireframes.md` for copy-ready templates and the full rules.

````markdown
```wireframe popover after
note 1: New danger item; opens a confirm dialog
<div class="wf-menu">
  <div><i data-icon="user"></i> Profile</div>
  <div><i data-icon="settings"></i> Settings</div>
  <hr>
  <div data-pin="1" style="color:var(--wf-danger)"><i data-icon="alert"></i> Sign out everywhere</div>
</div>
```
````

| In the fence line or header | Meaning |
|---|---|
| `browser` `desktop` `mobile` `popover` `panel` `dialog` | The frame (default `browser`). |
| `before` / `after` | Marks a before/after pair (see layout rules). |
| `url: app.example.com/settings` | Address bar text (browser). |
| `title: Settings` | Window or dialog title. |
| `note 1: text` | Numbered note; put `data-pin="1"` on the element it is about. |
| `caption: text` | One line under the frame. |
| `width: 420` / `height: 600` | Override the frame size in px. |

---

## json

Any valid JSON becomes a collapsible viewer:

````markdown
```json
{"feature_flags": {"refresh_tokens": true}}
```
````

---

## Layout rules

The tool decides the layout. You never write tabs or columns.

- **Tabs:** two or more `diff` / `code` blocks in a row (only blank lines
  between them) become one tab strip. Put them under `## Key changes`.
- **Side by side:** a block marked `before` followed by one marked `after`
  becomes two columns labelled Before / After. Works for `wireframe`,
  `model`, `api` and `mermaid`. Wide frames (`browser`, `desktop`) stack
  vertically instead. Custom labels: `label=Viewer` / `label=Owner` on the
  fence line (up to 3 blocks).

## Change flags

Everywhere a flag is accepted, these words work (case does not matter):

| Flag | Also accepted |
|---|---|
| `added` | `new`, `add`, `created` |
| `removed` | `deleted`, `dropped`, `gone` |
| `modified` | `changed`, `updated`, `edited` |
| `renamed` | `moved` |
| `was X` | the previous name or type |
