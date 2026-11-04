# Wireframes

A wireframe shows what the user sees. Write it when the diff changes anything
rendered: layout, controls, menus, dialogs, states, labels, styling.

**Start from a template below.** Copy it, then change the labels to the real
ones from the code (button text, headings, menu items, counts). Then change
only what the diff changed.

## Rules

1. **Copy the real screen, then change only the delta.** Before and after must
   look the same except for the change. Same frame, same items, same order.
2. **Real content.** Use the labels, names and counts from the code. No
   "Lorem ipsum", no grey bars instead of text.
3. **Mark the change.** Put `data-pin="1"` on the new or changed element and
   add `note 1: what changed` in the header. Use `data-new` (green dashed
   outline) or `data-removed` (struck out) when that is clearer.
4. **Right frame:** `popover` for menus and dropdowns, `dialog` for modals,
   `panel` for sidebars/inspectors, `mobile` only for phone UI, `browser` or
   `desktop` for full pages. Do not draw a whole page around a small menu.
5. **Show the flow** when the change adds one: the entry point (e.g. the menu),
   the opened surface (the dialog), and the result (empty/error/success state).
6. **Colours:** only `var(--wf-…)` tokens. Never hex colours (`#fff`), never
   `font-family`, never `<style>` or `<script>`. The page handles dark mode.
7. **Layout with inline `style="display:flex; …"`** and literal sizes
   (`padding:16px; gap:12px`). The outermost element needs real padding.
8. **Icons:** `<i data-icon="search"></i>`, not the word "search".

### Before / after

Write two blocks in a row: ` ```wireframe popover before ` then
` ```wireframe popover after ` (the words after `wireframe` can be in any
order). Small frames (`popover`, `panel`, `mobile`, `dialog`) appear side by
side, and wide ones (`browser`, `desktop`) stack. Do not put "Before"/"After"
text inside the HTML: the page labels the columns.

### Building blocks

| You write | You get |
|---|---|
| `<h1>` `<h2>` `<h3>` `<p>` `<small>` `<a>` `<hr>` | Styled text, links, dividers |
| `<button>` / `<button class="primary">` / `class="ghost"` / `class="danger"` / `class="icon"` | Buttons |
| `<input value="…">` `<select>` `<textarea>` `<input type="checkbox" checked>` | Form fields |
| `<label>Email<input value="ana@acme.co"></label>` | Field with label above |
| `<table>` | Simple table |
| `class="wf-card"` | Bordered box |
| `class="wf-pill"` (+ `accent`, `soft`, `ok`, `warn`, `danger`) | Tag / chip / badge |
| `class="wf-avatar"` | Round avatar (put initials inside) |
| `class="wf-menu"` | Menu: each child is a row; `<hr>` separates |
| `class="wf-selected"` | Highlighted row |
| `class="wf-topbar"` | Full-width top bar |
| `class="wf-sidebar"` | Left navigation column |
| `class="wf-row"` / `class="wf-col"` | Flex row / column with a gap |
| `class="wf-spacer"` | Pushes the rest of a row to the right |
| `class="wf-muted"` | Grey text |
| `class="wf-bar"` | Placeholder bar (skeletons only) |
| `data-pin="1"` | Numbered highlight (matches `note 1:`) |
| `data-new` / `data-removed` | Green / red dashed outline |

Colour tokens: `--wf-ink` (text), `--wf-muted`, `--wf-line` (borders),
`--wf-paper` (background), `--wf-card`, `--wf-accent`, `--wf-accent-fg`,
`--wf-accent-soft`, `--wf-ok`, `--wf-warn`, `--wf-danger`, `--wf-radius`.

Icons: `x check plus minus chevronDown chevronUp chevronLeft chevronRight
search mail lock unlock dots dotsVertical user users settings calendar bell
send edit arrowLeft arrowRight arrowUp arrowDown share trash link globe eye
eyeOff copy home menu filter star heart upload download file folder image
info alert refresh logout grid list clock message code sparkles sun moon pin
tag cart play pause external github` (aliases: `close more gear delete pencil
warning chat back`…).

---

## Templates

### 1. App page with top bar and sidebar (`browser`)

````markdown
```wireframe browser after
url: app.acme.co/settings/members
note 1: New "Invite" button opens the invite dialog
<div style="display:flex;flex-direction:column;height:100%">
  <div class="wf-topbar">
    <strong>Acme</strong>
    <span class="wf-muted">/ Settings</span>
    <div class="wf-spacer"></div>
    <i data-icon="bell"></i>
    <span class="wf-avatar">AN</span>
  </div>
  <div style="display:flex;flex:1;min-height:0">
    <div class="wf-sidebar" style="width:180px">
      <div>General</div>
      <div class="wf-selected" style="padding:6px 8px">Members</div>
      <div>Billing</div>
      <div>API keys</div>
    </div>
    <div style="flex:1;display:flex;flex-direction:column;gap:14px;padding:20px">
      <div class="wf-row">
        <h2>Members</h2>
        <span class="wf-pill">12</span>
        <div class="wf-spacer"></div>
        <button class="primary" data-pin="1"><i data-icon="plus"></i> Invite</button>
      </div>
      <input placeholder="Search members">
      <table>
        <tr><th>Name</th><th>Role</th><th></th></tr>
        <tr><td>Ana Novak</td><td><span class="wf-pill soft">Owner</span></td><td><i data-icon="dots"></i></td></tr>
        <tr><td>Marcus Lee</td><td><span class="wf-pill">Editor</span></td><td><i data-icon="dots"></i></td></tr>
      </table>
    </div>
  </div>
</div>
```
````

### 2. Menu / dropdown (`popover`)

````markdown
```wireframe popover after
note 1: New item
<div class="wf-menu">
  <div style="padding:8px 10px"><strong>ana@acme.co</strong></div>
  <hr>
  <div><i data-icon="user"></i> Profile</div>
  <div><i data-icon="settings"></i> Settings</div>
  <div data-pin="1"><i data-icon="share"></i> Share workspace</div>
  <hr>
  <div><i data-icon="logout"></i> Sign out</div>
</div>
```
````

### 3. Confirm dialog (`dialog`)

````markdown
```wireframe dialog
title: Delete project?
<div style="display:flex;flex-direction:column;gap:16px;padding:16px">
  <p>This removes <strong>Website redesign</strong> and its 24 tasks. This cannot be undone.</p>
  <label>Type the project name to confirm<input value="Website redesign"></label>
  <div style="display:flex;gap:8px;justify-content:flex-end">
    <button>Cancel</button>
    <button class="primary" style="background:var(--wf-danger);border-color:var(--wf-danger)">Delete</button>
  </div>
</div>
```
````

### 4. Form (`browser`, centred)

````markdown
```wireframe browser
url: app.acme.co/login
<div style="display:flex;flex-direction:column;align-items:center;justify-content:center;height:100%;padding:24px">
  <div class="wf-card" style="width:100%;max-width:360px;display:flex;flex-direction:column;gap:12px;padding:20px">
    <h2>Sign in</h2>
    <label>Email<input value="ana@acme.co"></label>
    <label>Password<input value="••••••••"></label>
    <label style="flex-direction:row;align-items:center;gap:8px"><input type="checkbox" checked> Remember me</label>
    <button class="primary">Sign in</button>
    <a href="#">Forgot password?</a>
  </div>
</div>
```
````

### 5. Phone screen with bottom tabs (`mobile`)

````markdown
```wireframe mobile after
<div style="display:flex;flex-direction:column;height:100%">
  <div class="wf-topbar"><h3>Inbox</h3><div class="wf-spacer"></div><i data-icon="search"></i></div>
  <div style="flex:1;display:flex;flex-direction:column">
    <div class="wf-row" style="padding:12px 14px;border-bottom:1.4px solid var(--wf-line)">
      <span class="wf-avatar">JC</span>
      <div style="flex:1"><strong>Jane Cooper</strong><br><small>Can we move the review to 3pm?</small></div>
      <small>9:12</small>
    </div>
    <div class="wf-row" style="padding:12px 14px;border-bottom:1.4px solid var(--wf-line)">
      <span class="wf-avatar">ML</span>
      <div style="flex:1"><strong>Marcus Lee</strong><br><small>Deploy is green</small></div>
      <small>8:40</small>
    </div>
  </div>
  <div class="wf-row" style="justify-content:space-around;padding:10px;border-top:1.4px solid var(--wf-line)">
    <i data-icon="home"></i><i data-icon="message"></i><i data-icon="bell"></i><i data-icon="user"></i>
  </div>
</div>
```
````

### 6. Side panel / inspector (`panel`)

````markdown
```wireframe panel after
note 1: Visibility moved here from the toolbar
<div style="display:flex;flex-direction:column;gap:14px;padding:16px;height:100%">
  <div class="wf-row"><h3>Page settings</h3><div class="wf-spacer"></div><i data-icon="x"></i></div>
  <label>Title<input value="Pricing"></label>
  <label>Slug<input value="/pricing"></label>
  <label data-pin="1">Visibility
    <select><option>Public</option></select>
  </label>
  <div class="wf-spacer"></div>
  <div class="wf-row"><button class="ghost">Cancel</button><div class="wf-spacer"></div><button class="primary">Save</button></div>
</div>
```
````

### 7. Empty / error state

````markdown
```wireframe browser after
note 1: New empty state (was a blank table)
<div style="display:flex;flex-direction:column;align-items:center;justify-content:center;gap:10px;height:100%;padding:24px;text-align:center">
  <div data-pin="1" style="display:flex;flex-direction:column;align-items:center;gap:10px;padding:16px">
    <i data-icon="folder" style="font-size:32px;color:var(--wf-muted)"></i>
    <h3>No projects yet</h3>
    <p class="wf-muted">Create a project to start tracking tasks.</p>
    <button class="primary"><i data-icon="plus"></i> New project</button>
  </div>
</div>
```
````

### 8. Loading skeleton

Add `skeleton` to the fence line and use `wf-bar` placeholders without text:

````markdown
```wireframe panel skeleton
<div style="display:flex;flex-direction:column;gap:12px;padding:16px">
  <div class="wf-bar" style="width:60%;height:14px"></div>
  <div class="wf-bar" style="width:100%;height:36px"></div>
  <div class="wf-bar" style="width:100%;height:36px"></div>
  <div class="wf-bar" style="width:40%;height:36px"></div>
</div>
```
````

### Role or permission variants

Use labels instead of before/after, up to three in a row:

````markdown
```wireframe popover label=Owner
…menu with "Delete workspace"…
```

```wireframe popover label=Viewer
…same menu without it…
```
````
