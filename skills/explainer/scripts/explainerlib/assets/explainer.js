(() => {
  "use strict";
  const root = document.documentElement;
  const DATA = JSON.parse(document.getElementById("ex-data").textContent);
  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => Array.from(el.querySelectorAll(s));
  const store = {
    get(k, d) { try { const v = localStorage.getItem(k); return v == null ? d : JSON.parse(v); } catch { return d; } },
    set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch {} },
  };
  const escHtml = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  function toast(msg) {
    const t = document.createElement("div");
    t.className = "ex-toast"; t.textContent = msg; document.body.appendChild(t);
    setTimeout(() => t.remove(), 2200);
  }

  /* ---------- theme & sketch ---------- */
  $("[data-theme-toggle]").addEventListener("click", () => {
    const cur = root.dataset.theme || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
    const next = cur === "dark" ? "light" : "dark";
    root.dataset.theme = next;
    try { localStorage.setItem("ex-theme", next); } catch {}
    redrawDiagrams();
  });
  const sketchBtn = $("[data-sketch-toggle]");
  function setSketch(on) {
    if (on) root.dataset.sketch = "1"; else delete root.dataset.sketch;
    sketchBtn.setAttribute("aria-pressed", String(on));
    store.set("ex-sketch", on);
  }
  if (!$(".ex-wf")) sketchBtn.hidden = true;
  setSketch(store.get("ex-sketch", false));
  sketchBtn.addEventListener("click", () => setSketch(!root.dataset.sketch));

  /* ---------- tabs ---------- */
  function selectTab(btn, focus) {
    const tabs = btn.closest("[data-tabs]");
    $$(":scope > .ex-tablist > [role=tab]", tabs).forEach((b) => {
      const on = b === btn;
      b.setAttribute("aria-selected", String(on));
      b.tabIndex = on ? 0 : -1;
      const panel = document.getElementById(b.getAttribute("aria-controls"));
      if (panel) panel.hidden = !on;
    });
    if (focus) btn.focus();
    redrawDiagrams();
  }
  $$("[data-tabs]").forEach((tabs) => {
    const btns = $$(":scope > .ex-tablist > [role=tab]", tabs);
    btns.forEach((b, i) => {
      b.addEventListener("click", () => selectTab(b));
      b.addEventListener("keydown", (e) => {
        const d = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
        if (d) { e.preventDefault(); selectTab(btns[(i + d + btns.length) % btns.length], true); }
      });
    });
  });

  /* ---------- deep links: reveal hidden tab panels ---------- */
  function reveal(el) {
    let p = el;
    while (p) {
      if (p.classList && p.classList.contains("ex-tabpanel") && p.hidden) {
        const btn = document.getElementById(p.getAttribute("aria-labelledby"));
        if (btn) selectTab(btn);
      }
      if (p.tagName === "DETAILS" && !p.open) p.open = true;
      p = p.parentElement;
    }
  }
  function goTo(id, flash = true) {
    const el = document.getElementById(id);
    if (!el) return false;
    reveal(el);
    requestAnimationFrame(() => {
      el.scrollIntoView({ behavior: "smooth", block: "start" });
      if (flash) { el.classList.remove("ex-flash"); void el.offsetWidth; el.classList.add("ex-flash"); }
    });
    return true;
  }
  document.addEventListener("click", (e) => {
    const a = e.target.closest('a[href^="#"]');
    if (!a) return;
    const id = decodeURIComponent(a.getAttribute("href").slice(1));
    if (id && goTo(id)) { e.preventDefault(); history.replaceState(null, "", "#" + id); }
  });
  if (location.hash.length > 1) setTimeout(() => goTo(decodeURIComponent(location.hash.slice(1)), false), 50);

  /* ---------- TOC highlight ---------- */
  const tocLinks = $$(".ex-toc a");
  if (tocLinks.length && "IntersectionObserver" in window) {
    const map = new Map(tocLinks.map((a) => [a.getAttribute("href").slice(1), a]));
    const io = new IntersectionObserver((entries) => {
      entries.forEach((en) => {
        if (en.isIntersecting) {
          tocLinks.forEach((a) => a.classList.remove("active"));
          const a = map.get(en.target.id);
          if (a) { a.classList.add("active"); a.scrollIntoView({ block: "nearest", inline: "nearest" }); }
        }
      });
    }, { rootMargin: "-70px 0px -70% 0px" });
    map.forEach((_, id) => { const el = document.getElementById(id); if (el) io.observe(el); });
  }

  /* ---------- diff layout ---------- */
  const narrow = matchMedia("(max-width: 760px)");
  function syncSeg() {
    $$(".ex-diff:not([data-user-mode])").forEach((d) => {
      const shown = narrow.matches ? "unified" : d.dataset.mode;
      $$(".ex-seg button", d).forEach((x) => x.setAttribute("aria-pressed", String(x.dataset.mode === shown)));
    });
  }
  syncSeg();
  narrow.addEventListener("change", syncSeg);
  document.addEventListener("click", (e) => {
    const b = e.target.closest(".ex-seg button[data-mode]");
    if (!b) return;
    const diff = b.closest(".ex-diff");
    diff.dataset.mode = b.dataset.mode;
    diff.dataset.userMode = "1";
    $$("button", b.parentElement).forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    renderComments();
  });

  /* ---------- checklists ---------- */
  const CHECK_KEY = "ex-check:" + DATA.id;
  const checks = store.get(CHECK_KEY, {});
  $$("input[data-check]").forEach((cb) => {
    const k = cb.dataset.check;
    if (k in checks) cb.checked = checks[k];
    cb.addEventListener("change", () => { checks[k] = cb.checked; store.set(CHECK_KEY, checks); });
  });

  /* ---------- diagrams ---------- */
  const SVGNS = "http://www.w3.org/2000/svg";
  function drawDiagram(fig) {
    const canvas = $(".ex-dg-canvas", fig);
    const svg = $(".ex-dg-svg", fig);
    if (!canvas || !svg || canvas.offsetParent === null) return;
    let edges;
    try { edges = JSON.parse(fig.dataset.edges || "[]"); } catch { edges = []; }
    const lr = fig.classList.contains("dir-LR");
    const base = canvas.getBoundingClientRect();
    svg.setAttribute("viewBox", `0 0 ${base.width} ${base.height}`);
    svg.innerHTML = "";
    const defs = document.createElementNS(SVGNS, "defs");
    const uid = fig.id || (fig.id = "dg" + Math.random().toString(36).slice(2, 8));
    const tones = { "": "var(--muted)", added: "var(--add)", removed: "var(--del)", modified: "var(--mod)", renamed: "var(--ren)" };
    Object.entries(tones).forEach(([k, color]) => {
      const m = document.createElementNS(SVGNS, "marker");
      m.setAttribute("id", `${uid}-ah-${k || "x"}`);
      m.setAttribute("viewBox", "0 0 10 10"); m.setAttribute("refX", "9"); m.setAttribute("refY", "5");
      m.setAttribute("markerWidth", "7"); m.setAttribute("markerHeight", "7"); m.setAttribute("orient", "auto-start-reverse");
      const p = document.createElementNS(SVGNS, "path");
      p.setAttribute("d", "M0,0 L10,5 L0,10 z"); p.style.fill = color;
      m.appendChild(p); defs.appendChild(m);
    });
    svg.appendChild(defs);
    // Lines are routed in lane coordinates: u runs across the lanes (x in LR, y in TB), v along a lane.
    const rect = (el) => {
      const r = el.getBoundingClientRect();
      const x = r.left - base.left, y = r.top - base.top;
      return lr ? { u0: x, u1: x + r.width, v0: y, v1: y + r.height } : { u0: y, u1: y + r.height, v0: x, v1: x + r.width };
    };
    const at = (u, v) => (lr ? `${u},${v}` : `${v},${u}`);
    const mid = (lo, hi) => (lo + hi) / 2;
    const where = new Map(); // node id -> { lane, k (place in the lane), box }
    const lanes = $$(".ex-dg-lane", canvas).map((el, li) => {
      const label = $(".ex-dg-lane-label", el);
      const nodes = $$("[data-node]", el).map((n, k) => {
        const box = rect(n);
        where.set(n.dataset.node, { lane: li, k, box });
        return box;
      });
      return { ...rect(el), label: label && rect(label), nodes };
    });
    // spread multiple edges leaving the same side of a node
    const used = new Map();
    const slot = (id, side) => { const k = id + side; const n = used.get(k) || 0; used.set(k, n + 1); return n; };
    const spread = (s, step) => s * step - (s ? step / 2 : 0);
    // The v nearest to ideal where a line can cross a lane clear of its boxes and its label:
    // a gap between two boxes, or past the first or the last one.
    const gapAt = (lane, ideal) => {
      const blocks = (lane.label ? [lane.label] : []).concat(lane.nodes).map((r) => [r.v0 - 10, r.v1 + 10]).sort((p, q) => p[0] - q[0]);
      let best = Infinity, lo = -Infinity;
      blocks.concat([[Infinity, Infinity]]).forEach(([b0, b1]) => {
        const v = Math.min(Math.max(ideal, lo), b0);
        if (b0 > lo && Math.abs(v - ideal) < Math.abs(best - ideal)) best = v;
        lo = Math.max(lo, b1);
      });
      return best;
    };
    // An edge between lanes runs straight through each lane in between, at a gap, and curves across
    // the space between lanes. Between neighbouring lanes that is one curve.
    const across = (e, a, b) => {
      const dir = b.lane > a.lane ? 1 : -1;
      const s1 = slot(e.from, dir > 0 ? "u+" : "u-"), s2 = slot(e.to, dir > 0 ? "u-" : "u+");
      const p1 = { u: dir > 0 ? a.box.u1 : a.box.u0, v: mid(a.box.v0, a.box.v1) + spread(s1, 8) };
      const p2 = { u: dir > 0 ? b.box.u0 : b.box.u1, v: mid(b.box.v0, b.box.v1) + spread(s2, 8) };
      const pts = [p1];
      for (let li = a.lane + dir; li !== b.lane; li += dir) {
        const lane = lanes[li];
        const v = gapAt(lane, p1.v + (p2.v - p1.v) * (mid(lane.u0, lane.u1) - p1.u) / (p2.u - p1.u));
        pts.push({ u: dir > 0 ? lane.u0 : lane.u1, v }, { u: dir > 0 ? lane.u1 : lane.u0, v });
      }
      pts.push(p2);
      return pts.slice(1).reduce((d, q, i) => {
        const p = pts[i];
        if (i % 2) return d + ` L${at(q.u, q.v)}`;
        const k = Math.max(24, Math.abs(q.u - p.u) * 0.45) * dir;
        return d + ` C${at(p.u + k, p.v)} ${at(q.u - k, q.v)} ${at(q.u, q.v)}`;
      }, `M${at(p1.u, p1.v)}`);
    };
    // An edge within a lane that skips boxes goes out past the lane's far side, along it and back.
    // Each such detour gets a track, shorter ones nearer the lane, so nested detours don't cross.
    const track = new Map();
    edges.map((e) => ({ e, a: where.get(e.from), b: where.get(e.to) }))
      .filter(({ a, b }) => a && b && a.lane === b.lane && Math.abs(a.k - b.k) > 1)
      .sort((p, q) => Math.abs(p.a.k - p.b.k) - Math.abs(q.a.k - q.b.k))
      .forEach(({ e, a, b }) => {
        const lo = Math.min(a.k, b.k), hi = Math.max(a.k, b.k);
        const taken = new Set([...track.values()].filter((t) => t.lane === a.lane && t.lo <= hi && lo <= t.hi).map((t) => t.n));
        let n = 0;
        while (taken.has(n)) n++;
        track.set(e, { lane: a.lane, lo, hi, n });
      });
    const within = (e, a, b) => {
      const fwd = b.k > a.k;
      const sign = fwd ? 1 : -1;
      if (!track.has(e)) {
        const s1 = slot(e.from, fwd ? "v+" : "v-"), s2 = slot(e.to, fwd ? "v-" : "v+");
        const p1 = { u: mid(a.box.u0, a.box.u1) + spread(s1, 10), v: fwd ? a.box.v1 : a.box.v0 };
        const p2 = { u: mid(b.box.u0, b.box.u1) + spread(s2, 10), v: fwd ? b.box.v0 : b.box.v1 };
        const k = Math.max(24, Math.abs(p2.v - p1.v) * 0.45) * sign;
        return `M${at(p1.u, p1.v)} C${at(p1.u, p1.v + k)} ${at(p2.u, p2.v - k)} ${at(p2.u, p2.v)}`;
      }
      const { n } = track.get(e);
      const u = lanes[a.lane].u1 + 12 + 8 * n;
      // Off centre, clear of the edges that leave the same side; outer tracks further out, so they
      // stay outside the inner ones.
      const v1 = mid(a.box.v0, a.box.v1) - sign * (8 + 4 * n), v2 = mid(b.box.v0, b.box.v1) + sign * (8 + 4 * n);
      const r = 10 * sign;
      return `M${at(a.box.u1, v1)} L${at(u - 10, v1)} Q${at(u, v1)} ${at(u, v1 + r)} L${at(u, v2 - r)}` +
        ` Q${at(u, v2)} ${at(u - 10, v2)} L${at(b.box.u1, v2)}`;
    };
    const labels = [];
    edges.forEach((e) => {
      const a = where.get(e.from), b = where.get(e.to);
      if (!a || !b) return;
      const path = document.createElementNS(SVGNS, "path");
      path.setAttribute("d", a.lane === b.lane ? within(e, a, b) : across(e, a, b));
      const cls = [e.change ? "ch-" + e.change : "", e.dashed ? "dashed" : "", e.thick ? "thick" : ""].filter(Boolean).join(" ");
      if (cls) path.setAttribute("class", cls);
      const mk = `url(#${uid}-ah-${e.change || "x"})`;
      if (e.arrow !== false) path.setAttribute("marker-end", mk);
      if (e.both) path.setAttribute("marker-start", mk);
      svg.appendChild(path);
      if (e.label) labels.push({ e, path });
    });
    // Labels last, so they sit on top of every edge. Each takes the first spot along its line that
    // covers no box (node or lane label) and no other label. Failing that, it may cover a label;
    // covering a box or leaving the figure is the last resort.
    const boxes = $$("[data-node], .ex-dg-lane-label", canvas).map((el) => {
      const r = el.getBoundingClientRect();
      return { x: r.left - base.left - 2, y: r.top - base.top - 10, w: r.width + 4, h: r.height + 12 };
    });
    const view = { x: -12, y: -12, w: base.width + 24, h: base.height + 24 };
    const placed = [];
    const hit = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
    const inView = (r) => r.x >= view.x && r.y >= view.y && r.x + r.w <= view.x + view.w && r.y + r.h <= view.y + view.h;
    const spots = [0.5, 0.4, 0.6, 0.3, 0.7, 0.22, 0.78, 0.15, 0.85, 0.1, 0.9, 0.35, 0.65, 0.45, 0.55, 0.26, 0.74, 0.05, 0.95];
    const anchors = [["middle", 0], ["start", 6], ["end", -6]];
    labels.forEach(({ e, path }) => {
      const tx = document.createElementNS(SVGNS, "text");
      if (e.change) tx.setAttribute("class", "ch-" + e.change);
      const lines = e.label.split(/<br\s*\/?>/i);
      lines.forEach((line, i) => {
        const ts = document.createElementNS(SVGNS, "tspan");
        ts.textContent = line.trim();
        ts.setAttribute("dy", i ? "1.2em" : -0.6 * (lines.length - 1) + "em");
        tx.appendChild(ts);
      });
      const moveTo = (x, y) => {
        tx.setAttribute("x", x); tx.setAttribute("y", y);
        tx.childNodes.forEach((ts) => ts.setAttribute("x", x));
      };
      svg.appendChild(tx);
      const len = path.getTotalLength();
      let best = null;
      search: for (const t of spots) {
        const pt = path.getPointAtLength(len * t);
        for (const [anchor, dx] of anchors) {
          tx.setAttribute("text-anchor", anchor);
          moveTo(pt.x + dx, pt.y + 4);
          const bb = tx.getBBox();
          const r = { x: bb.x - 3, y: bb.y - 2, w: bb.width + 6, h: bb.height + 4 };
          const cost = (boxes.some((o) => hit(o, r)) || !inView(r) ? 2 : 0) + (placed.some((o) => hit(o, r)) ? 1 : 0);
          if (!best || cost < best.cost) best = { cost, anchor, x: pt.x + dx, y: pt.y + 4, r };
          if (!cost) break search;
        }
      }
      tx.setAttribute("text-anchor", best.anchor);
      moveTo(best.x, best.y);
      placed.push(best.r);
    });
    fig.classList.add("drawn");
  }
  function redrawDiagrams() { requestAnimationFrame(() => $$(".ex-diagram").forEach(drawDiagram)); }
  if ("ResizeObserver" in window) {
    const ro = new ResizeObserver((entries) => entries.forEach((en) => drawDiagram(en.target.closest(".ex-diagram"))));
    $$(".ex-diagram .ex-dg-canvas").forEach((c) => ro.observe(c));
  }
  window.addEventListener("load", redrawDiagrams);
  redrawDiagrams();

  /* ---------- feedback ---------- */
  const FB_KEY = "ex-feedback:" + DATA.id;
  let items = store.get(FB_KEY, []);
  let serverSync = false;
  const drawer = $("[data-drawer]");
  const composer = $("[data-composer]");
  const syncStatus = $("[data-sync-status]");
  let pending = null;

  function save() {
    store.set(FB_KEY, items);
    renderComments();
    if (serverSync) {
      fetch("/__explainer/feedback", {
        method: "PUT", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id: DATA.id, title: DATA.title, source: DATA.source, items }),
      }).then((r) => { syncStatus.textContent = r.ok ? "· saved to feedback.json" : "· save failed"; })
        .catch(() => { syncStatus.textContent = "· server unreachable"; });
    }
  }
  async function detectServer() {
    if (!/^https?:$/.test(location.protocol)) { syncStatus.textContent = "· stored in this browser"; return; }
    try {
      const r = await fetch("/__explainer/feedback", { cache: "no-store" });
      if (!r.ok) throw new Error();
      const j = await r.json();
      serverSync = true;
      if (Array.isArray(j.items) && j.items.length) {
        const known = new Set(items.map((x) => x.id));
        j.items.forEach((x) => { if (!known.has(x.id)) items.push(x); });
        store.set(FB_KEY, items);
      }
      syncStatus.textContent = "· synced to feedback.json";
      renderComments();
    } catch { syncStatus.textContent = "· stored in this browser"; }
  }

  function blockOf(el) { return el.closest("[data-block-id]"); }
  function openComposer(anchorEl, target) {
    pending = target;
    const ctx = target.line ? `${target.file} · ${target.side} L${target.line}` : target.label;
    $("[data-composer-ctx]").textContent = "Comment on " + ctx;
    const ta = $("[data-composer-text]");
    ta.value = "";
    composer.hidden = false;
    const r = anchorEl.getBoundingClientRect();
    const w = composer.offsetWidth;
    const left = Math.min(Math.max(12, r.left + window.scrollX), window.scrollX + document.documentElement.clientWidth - w - 12);
    composer.style.left = left + "px";
    composer.style.top = r.bottom + window.scrollY + 6 + "px";
    ta.focus();
  }
  function closeComposer() { composer.hidden = true; pending = null; }
  function commitComposer() {
    const text = $("[data-composer-text]").value.trim();
    if (!text || !pending) { closeComposer(); return; }
    items.push(Object.assign({ id: Date.now().toString(36) + Math.random().toString(36).slice(2, 6), text, created: new Date().toISOString() }, pending));
    closeComposer();
    save();
    updateCount();
  }
  $("[data-composer-save]").addEventListener("click", commitComposer);
  $("[data-composer-cancel]").addEventListener("click", closeComposer);
  $("[data-composer-text]").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); commitComposer(); }
    if (e.key === "Escape") closeComposer();
  });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !drawer.hidden) drawer.hidden = true; });

  // comment buttons on every leaf block
  $$("[data-block-id]").forEach((blk) => {
    const btn = document.createElement("button");
    btn.type = "button"; btn.className = "ex-cbtn"; btn.title = "Comment on this block";
    btn.setAttribute("aria-label", "Comment on " + blk.dataset.blockLabel);
    btn.innerHTML = "💬";
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      openComposer(btn, { blockId: blk.dataset.blockId, type: blk.dataset.blockType, label: blk.dataset.blockLabel, srcLine: +blk.dataset.srcLine || null });
    });
    blk.insertBefore(btn, blk.firstChild);
  });
  // line comments in diffs/code
  document.addEventListener("click", (e) => {
    const td = e.target.closest("td.ln[data-line]");
    if (!td) return;
    const blk = blockOf(td);
    const row = td.closest("tr");
    const codeCell = td.nextElementSibling && td.nextElementSibling.classList.contains("cd") ? td.nextElementSibling : $("td.cd", row);
    openComposer(td, {
      blockId: blk ? blk.dataset.blockId : null, type: blk ? blk.dataset.blockType : "diff", label: blk ? blk.dataset.blockLabel : "",
      srcLine: blk ? +blk.dataset.srcLine || null : null,
      file: td.dataset.file, side: td.dataset.side, line: +td.dataset.line,
      code: codeCell ? codeCell.textContent.slice(0, 200) : "",
    });
  });

  function commentHtml(it) {
    return `<span class="who">You</span><span class="t">${escHtml(it.text)}</span><button type="button" data-del="${escHtml(it.id)}" title="Delete">✕</button>`;
  }
  function renderComments() {
    $$(".r-ucomment, .ex-ucomments").forEach((x) => x.remove());
    $$(".ex-cbtn").forEach((b) => { b.classList.remove("has"); const n = $(".n", b); if (n) n.remove(); });
    const perBlock = new Map();
    items.forEach((it) => {
      if (it.line) {
        // insert after the matching row in each table (split + unified)
        $$(`td.ln[data-file="${CSS.escape(it.file)}"][data-side="${it.side}"][data-line="${it.line}"]`).forEach((td) => {
          if (it.blockId && blockOf(td) && blockOf(td).dataset.blockId !== it.blockId) return;
          const tr = td.closest("tr");
          const cols = tr.children.length;
          const row = document.createElement("tr");
          row.className = "r-ucomment";
          row.innerHTML = `<td colspan="${cols}"><div class="ex-ucomment">${commentHtml(it)}</div></td>`;
          let after = tr;
          while (after.nextElementSibling && after.nextElementSibling.matches(".r-note, .r-ucomment")) after = after.nextElementSibling;
          after.after(row);
        });
      } else if (it.blockId) {
        const list = perBlock.get(it.blockId) || [];
        list.push(it); perBlock.set(it.blockId, list);
      }
      if (it.blockId) {
        const blk = document.querySelector(`[data-block-id="${CSS.escape(it.blockId)}"]`);
        const btn = blk && $(":scope > .ex-cbtn", blk);
        if (btn) {
          btn.classList.add("has");
          let n = $(".n", btn);
          if (!n) { n = document.createElement("span"); n.className = "n"; n.textContent = "0"; btn.appendChild(n); }
          n.textContent = String(+n.textContent + 1);
        }
      }
    });
    perBlock.forEach((list, id) => {
      const blk = document.querySelector(`[data-block-id="${CSS.escape(id)}"]`);
      if (!blk) return;
      const box = document.createElement("div");
      box.className = "ex-ucomments";
      box.innerHTML = list.map((it) => `<div class="ex-ucomment">${commentHtml(it)}</div>`).join("");
      blk.appendChild(box);
    });
    updateCount();
    if (!drawer.hidden) renderDrawer();
  }
  document.addEventListener("click", (e) => {
    const b = e.target.closest("[data-del]");
    if (!b) return;
    items = items.filter((x) => x.id !== b.dataset.del);
    save();
  });
  function updateCount() { $("[data-feedback-count]").textContent = String(items.length); }

  function toMarkdown() {
    const lines = [`Feedback on the explainer "${DATA.title}"`, `(source: ${DATA.source}, id: ${DATA.id})`, ""];
    items.forEach((it, i) => {
      let where = it.line ? `${it.file} ${it.side} line ${it.line}` : it.label || it.blockId || "page";
      if (it.srcLine) where += ` — explainer.md:${it.srcLine}`;
      lines.push(`${i + 1}. [${where}]`);
      if (it.code) lines.push("   code: `" + it.code.trim().replace(/`/g, "'") + "`");
      it.text.split("\n").forEach((t) => lines.push("   > " + t));
      lines.push("");
    });
    return lines.join("\n");
  }
  function renderDrawer() {
    const list = $("[data-feedback-list]");
    if (!items.length) {
      list.innerHTML = `<div class="ex-fb-empty">No feedback yet.<br>Click a <b>line number</b> in any diff, or the 💬 button on any block, to leave a comment.<br><br>When you are done, press <b>Copy for the agent</b> and paste it into your coding agent's chat.</div>`;
      return;
    }
    list.innerHTML = items.map((it) => {
      const where = it.line ? `${escHtml(it.file)} · ${it.side} L${it.line}` : escHtml(it.label || it.blockId);
      const target = it.blockId ? `b-${it.blockId}` : "top";
      return `<div class="ex-fb-item"><a href="#${escHtml(target)}">${where}</a><div class="t">${escHtml(it.text)}</div><div class="row"><span class="ex-spacer"></span><button type="button" data-del="${escHtml(it.id)}">Delete</button></div></div>`;
    }).join("");
  }
  $("[data-feedback-open]").addEventListener("click", () => { drawer.hidden = !drawer.hidden; if (!drawer.hidden) renderDrawer(); });
  $("[data-drawer-close]").addEventListener("click", () => { drawer.hidden = true; });
  $("[data-feedback-clear]").addEventListener("click", () => {
    if (!items.length || !confirm("Delete all feedback on this page?")) return;
    items = []; save();
  });
  $("[data-feedback-copy]").addEventListener("click", async () => {
    if (!items.length) { toast("No feedback yet"); return; }
    const md = toMarkdown();
    const box = $("[data-copybox]");
    try {
      await navigator.clipboard.writeText(md);
      toast("Copied — paste it into your agent");
      box.hidden = true;
    } catch {
      box.hidden = false; box.value = md; box.focus(); box.select();
      let ok = false;
      try { ok = document.execCommand("copy"); } catch {}
      toast(ok ? "Copied — paste it into your agent" : "Select the text below and copy it");
    }
  });
  document.addEventListener("mousedown", (e) => {
    if (!composer.hidden && !composer.contains(e.target) && !e.target.closest("td.ln[data-line], .ex-cbtn")) closeComposer();
  });

  renderComments();
  detectServer();
})();
