(() => {
__COUNTS__
__DETAILS__
__LABELS__
  const G = __GEO__, NS = "http://www.w3.org/2000/svg";
  const svg = document.querySelector("#map svg"), layer = document.createElementNS(NS, "g");
  layer.id = "sf-live";
  const back = svg.querySelector("rect"), halo = () => {    // the labels' halo is the map's own background
    if (back) svg.style.setProperty("--sf-halo", getComputedStyle(back).fill);
  };
  halo();
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", halo);
  const themeButton = document.getElementById("sf-theme");      // there when the map is drawn in both themes
  if (themeButton) themeButton.addEventListener("click", () => {
    const root = document.documentElement, dark = root.className ? root.className === "dark"
      : matchMedia("(prefers-color-scheme: dark)").matches;
    root.className = dark ? "light" : "dark";
    try { sessionStorage.setItem("sf-theme", root.className); } catch (e) {}
    halo();
  });
  // a label close enough to its station that its halo would cut into the ring moves away, with the rest of its
  // label (the name and tool lines), just far enough to clear it
  const CLEAR = 9;                                 // ring: 6 outside the station; halo: 2.5 round the letters
  const texts = [...svg.querySelectorAll(":scope > text")].map(t => ({t, b: t.getBBox()}));
  const near = (a, b) => a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height;
  // whose label each text is: `rule#n`, for the nth station of the rule (before any label moves)
  const dist = (b, x, y) => Math.hypot(Math.max(b[0] - x, 0, x - b[2]), Math.max(b[1] - y, 0, y - b[3]));
  for (const [rule, st] of Object.entries(G.stations)) for (const [x0, y0, x1, y1] of st.labels || []) {
    const cx = (x0 + x1) / 2, cy = (y0 + y1) / 2;
    let n = 0;
    st.boxes.forEach((b, i) => { if (dist(b, cx, cy) < dist(st.boxes[n], cx, cy)) n = i; });
    for (const o of texts) {
      const tx = o.b.x + o.b.width / 2, ty = o.b.y + o.b.height / 2;
      if (!o.of && tx > x0 - 2 && tx < x1 + 2 && ty > y0 - 2 && ty < y1 + 2) o.of = rule + "#" + n;
    }
  }
  for (const st of Object.values(G.stations)) for (const [x0, y0, x1, y1] of st.boxes) {
    const ring = {x: x0 - CLEAR, y: y0 - CLEAR, width: x1 - x0 + 2 * CLEAR, height: y1 - y0 + 2 * CLEAR};
    for (const hit of texts.filter(o => near(o.b, ring))) {
      const cy = hit.b.y + hit.b.height / 2, cx = hit.b.x + hit.b.width / 2;
      const vertical = cy < y0 || cy > y1;          // above or below (a portrait map's labels are to the side)
      const sign = vertical ? (cy < y0 ? -1 : 1) : (cx < x0 ? -1 : 1);
      const group = [hit];                         // the label's other lines: stacked next to it, same side
      for (let grew = true; grew; ) {
        grew = false;
        for (const o of texts) if (!group.includes(o) && group.some(g => near(o.b, {x: g.b.x - 4, y: g.b.y - 4,
            width: g.b.width + 8, height: g.b.height + 8})) && (vertical ? Math.sign(o.b.y + o.b.height / 2 - (y0 + y1) / 2)
            : Math.sign(o.b.x + o.b.width / 2 - (x0 + x1) / 2)) === sign) { group.push(o); grew = true; }
      }
      const b = hit.b, need = vertical ? (sign < 0 ? b.y + b.height - ring.y : ring.y + ring.height - b.y)
                                       : (sign < 0 ? b.x + b.width - ring.x : ring.x + ring.width - b.x);
      if (need <= 0) continue;
      for (const g of group) {
        const k = vertical ? "y" : "x";
        g.t.setAttribute(k, +g.t.getAttribute(k) + sign * need);
        g.b = g.t.getBBox();
      }
    }
  }
  svg.insertBefore(layer, document.getElementById("sf-hotspots"));
  // the shades and tokens go just above the map's lines (drawn first, as one run of paths), under its stations
  // and labels; the rings, on the layer above, go over the stations
  const under = document.createElementNS(NS, "g"), kids = [...svg.children];
  under.id = "sf-live-lines";
  let k = kids.findIndex(e => e.tagName === "path");
  while (k >= 0 && k + 1 < kids.length && kids[k + 1].tagName === "path") k++;
  svg.insertBefore(under, k >= 0 ? kids[k].nextSibling : layer);
  const el = (tag, attrs, parent = layer) => { const e = document.createElementNS(NS, tag);
    for (const k in attrs) e.setAttribute(k, attrs[k]); parent.appendChild(e); return e; };
  // the part of a line between two lengths along it, as points
  const slice = (pts, a, b) => {
    const out = []; let run = 0;
    for (let i = 1; i < pts.length; i++) {
      const [ax, ay] = pts[i - 1], [bx, by] = pts[i], d = Math.hypot(bx - ax, by - ay);
      const at = t => [ax + (bx - ax) * t, ay + (by - ay) * t];
      if (d > 0 && run + d >= a && run <= b) {
        if (!out.length) out.push(at(Math.max(0, (a - run) / d)));
        if (run + d <= b) out.push([bx, by]); else { out.push(at((b - run) / d)); break; }
      }
      run += d;
    }
    return out;
  };
  // a stretch of line as an SVG path, its corners rounded as the map rounds them (radius from the whole line's
  // segments), so the shade covers the line exactly at a bend
  const rounded = (part, pts) => {
    const len = (p, q) => Math.hypot(q[0] - p[0], q[1] - p[1]), same = (p, q) => len(p, q) < 0.01;
    let d = "M" + part[0].join(",");
    for (let k = 1; k < part.length - 1; k++) {
      const i = pts.findIndex(p => same(p, part[k]));
      if (i <= 0 || i >= pts.length - 1) { d += "L" + part[k].join(","); continue; }
      const [p0, p1, p2] = [pts[i - 1], pts[i], pts[i + 1]], l1 = len(p0, p1), l2 = len(p1, p2);
      if (!l1 || !l2) continue;
      const r = Math.min(G.corner, l1 / 2, l2 / 2);
      const a = [p1[0] - (p1[0] - p0[0]) / l1 * r, p1[1] - (p1[1] - p0[1]) / l1 * r];
      const b = [p1[0] + (p2[0] - p1[0]) / l2 * r, p1[1] + (p2[1] - p1[1]) / l2 * r];
      d += "L" + a.join(",") + "Q" + p1.join(",") + " " + b.join(",");
    }
    return d + "L" + part[part.length - 1].join(",");
  };
  const S = {};                                    // rule -> its drawn pieces
  const shades = el("g", {}, under);
  for (const [rule, st] of Object.entries(G.stations)) {
    const marks = st.boxes.map(([x0, y0, x1, y1]) => {
      const w = x1 - x0, h = y1 - y0, r = Math.min(w, h) / 2;
      const fill = el("rect", {x: x0 + 3, y: y0 + 3, width: w - 6, height: h - 6, rx: r - 3, class: "fill"});
      const ring = {x: x0 - 4, y: y0 - 4, width: w + 8, height: h + 8, rx: r + 4, pathLength: 100};
      // the ring sits just outside the station, so it can go under the labels with the lines; a veil over the
      // station fades it when its rule has no jobs
      const glow = el("rect", {...ring, class: "glow"}, under);
      const track = el("rect", {...ring, class: "track"}, under);
      const arc = el("rect", {...ring, class: "ring", "data-rule": rule}, under);
      const veil = el("rect", {x: x0 - 1, y: y0 - 1, width: w + 2, height: h + 2, rx: r + 1, class: "veil"});
      return {fill, track, arc, veil, glow};
    });
    // each stretch of line to the next station starts dimmed, and lights up as this rule's jobs finish
    const shade = st.hops.map(([line, a, b]) => el("path", {d: rounded(slice(G.lines[line].pts, a, b), G.lines[line].pts),
      pathLength: 100, class: "shade", "stroke-width": G.width + 2, "stroke-dasharray": "0 0 100 0"}, shades));
    S[rule] = {marks, shade, name: st.name, hops: st.hops, rank: 0};
  }
  // Labels too small to read (a big map, zoomed right out): the labels of stations with jobs running, queued or
  // failed, and of the one pointed at, are enlarged to a readable size, growing away from their station; the
  // rest fade. Where two would collide, the more urgent is enlarged.
  const labels = {};                               // `rule#n` -> its texts, their box, the point facing the station
  for (const o of texts) if (o.of) (labels[o.of] = labels[o.of] || {rule: o.of.split("#")[0], texts: []}).texts.push(o);
  for (const [id, l] of Object.entries(labels)) {
    const bs = l.texts.map(o => o.b), [x0, y0, x1, y1] = G.stations[l.rule].boxes[+id.split("#")[1]];
    l.id = id;
    l.box = [Math.min(...bs.map(b => b.x)), Math.min(...bs.map(b => b.y)),
             Math.max(...bs.map(b => b.x + b.width)), Math.max(...bs.map(b => b.y + b.height))];
    const cx = (l.box[0] + l.box[2]) / 2, cy = (l.box[1] + l.box[3]) / 2;
    l.at = cy > y1 ? [cx, l.box[1]] : cy < y0 ? [cx, l.box[3]] : cx < x0 ? [l.box[2], cy] : [l.box[0], cy];
    l.size = Math.max(...l.texts.map(o => parseFloat(o.t.getAttribute("font-size")) || 0));
  }
  const nameSize = Math.max(0, ...Object.values(labels).map(l => l.size));
  let scale = 0, pointed = null, shown = "";
  const relabel = () => {
    const f = scale && nameSize ? sfGrow(nameSize, scale) : 1;
    const list = Object.values(labels).map(l => ({...l, rank: l.rule === pointed ? 4 : S[l.rule].rank}));
    const big = sfPick(list, f), any = Object.keys(big).length > 0;
    const key = f.toFixed(3) + Object.keys(big).join() + list.map(l => l.rank).join("");
    if (key === shown) return;
    shown = key;
    for (const l of list) for (const o of l.texts) {
      o.t.style.transformOrigin = big[l.id] ? `${l.at[0]}px ${l.at[1]}px` : "";
      o.t.style.transform = big[l.id] ? `scale(${f})` : "";
      o.t.classList.toggle("sf-dim", any && !l.rank);        // one too close to a bigger one keeps its ink
    }
  };
  let due = 0;
  const measure = () => {                          // screen pixels per map unit, as the view changes
    due = 0;
    const m = svg.getScreenCTM(), k = m ? m.a : 0;
    if (!k || Math.abs(k - scale) < scale * 0.001) return;
    scale = k;
    svg.style.setProperty("--sf-u", (1 / k).toFixed(4));
    relabel();
  };
  const soon = () => { if (!due) due = requestAnimationFrame(measure); };
  new MutationObserver(soon).observe(svg, {attributes: true, attributeFilter: ["viewBox"]});
  new ResizeObserver(soon).observe(document.getElementById("map"));
  soon();
  for (const g of document.querySelectorAll(".sf-hot")) {
    g.addEventListener("pointerenter", () => { pointed = g.dataset.rule; relabel(); });
    g.addEventListener("pointerleave", () => { if (pointed === g.dataset.rule) pointed = null; relabel(); });
  }
  // a station's look, from its rule's counts in a snapshot; `started` once the run's Job stats are known
  const paint = (rule, c, started) => {
    const s = S[rule];
    const none = started && !c.total && !c.done && !c.running && !c.queued && !c.failed;
    const state = none ? "none" :                 // nothing to do: up to date, or its rule isn't in this run
      c.failed ? "failed" : c.running ? "running" : started && c.total && c.done >= c.total && !c.more ? "done" :
      c.done ? "partial" : "";                    // part done, waiting for more of what it needs
    const queued = c.queued && !c.running && state !== "failed" && state !== "done";
    const share = c.total ? Math.min(100, 100 * c.done / c.total) : 0;
    const part = state === "failed" || state === "done" ? 100 : share;     // a failed station's ring is all red
    for (const m of s.marks) {
      m.fill.setAttribute("class", "fill " + state);
      m.veil.setAttribute("class", "veil " + state);
      m.track.setAttribute("class", "track " + (queued ? "queued" : state));
      m.arc.setAttribute("class", "ring " + state);
      m.glow.setAttribute("class", "glow " + state);
      m.arc.setAttribute("stroke-dasharray", state === "running" && part === 0 ? "0.01 100" : `${part} 100`);
    }
    s.rank = state === "failed" ? 3 : state === "running" ? 2 : queued ? 1 : 0;
    const lit = state === "done" || state === "none" ? 100 : share;     // its line, only as far as its jobs are done
    for (const p of s.shade) p.setAttribute("stroke-dasharray", `0 ${lit} 100 0`);
  };
  // a token runs along a line, from one length to another
  const pointAt = (pts, len) => {
    for (let i = 1; i < pts.length; i++) {
      const [ax, ay] = pts[i - 1], [bx, by] = pts[i], d = Math.hypot(bx - ax, by - ay);
      if (len <= d) return [ax + (bx - ax) * len / d, ay + (by - ay) * len / d];
      len -= d;
    }
    return pts[pts.length - 1];
  };
  let live = 0;
  const token = (line, a, b, delay) => {
    if (live >= 120) return;                       // a burst of finishes: don't drown the map
    live++;
    setTimeout(() => {
      const L = G.lines[line], dot = el("circle", {r: 7.5, fill: L.color, class: "token"}, under);
      const dur = Math.max(350, (b - a) / 0.22), t0 = performance.now();
      const step = now => {
        const t = Math.max(0, Math.min(1, (now - t0) / dur)), e = t < 0.5 ? 2 * t * t : 1 - (-2 * t + 2) ** 2 / 2;
        const [x, y] = pointAt(L.pts, a + (b - a) * e);
        dot.setAttribute("cx", x); dot.setAttribute("cy", y);
        if (t < 1) requestAnimationFrame(step); else { dot.remove(); live--; }
      };
      requestAnimationFrame(step);
    }, delay);
  };
  const box = document.getElementById("sf-run");
  // a button in the row at the foot of the run's box: tool("sf-x", "Label", "what it does", button => ...)
  const tool = (id, label, title, click) => {
    const b = document.createElement("button");
    b.type = "button"; b.id = id; b.textContent = label; b.title = title;
    b.addEventListener("click", () => click(b));
    box.querySelector(".tools").append(b);
    return b;
  };
  document.getElementById("sf-side").append(document.getElementById("zoom"));    // the buttons, under the box
  const esc = t => String(t).replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
  const clock = secs => { secs = Math.round(secs); const h = Math.floor(secs / 3600), m = Math.floor(secs / 60) % 60;
    const ss = String(secs % 60).padStart(2, "0");
    return h ? `${h}:${String(m).padStart(2, "0")}:${ss}` : `${m}:${ss}`; };
  const F = window.sfFrozen;                       // a saved snapshot: no server to ask
  const status = (snap, lost) => {
    const notes = F ? [["", `Snapshot of ${sfTaken(F.taken)}`]] : [];
    if (snap) {
      const pct = snap.total ? Math.round(100 * snap.done / snap.total) : 0;
      box.className = snap.failed || snap.ended === "failed" || snap.ended === "stopped" ? "failed" : "";
      box.querySelector("b").textContent = snap.total ? `${snap.done} of ${snap.total} jobs (${pct}%)` : "Waiting for the run…";
      const bits = [];
      if (snap.total) {
        // the whole run's jobs, each once: from the scheduler, or else what the log says was submitted
        if (snap.from_scheduler) bits.push(`${snap.queued} queued`, `${snap.running} running`);
        else {
          if (snap.submitted) bits.push(`${snap.submitted} submitted`);
          if (snap.running || !snap.submitted) bits.push(`${snap.running} running`);
        }
        if (snap.retried) bits.push(`${snap.retried} retried`);
        if (snap.failed) bits.push(`${snap.failed} failed`);
      }
      if (snap.elapsed != null) bits.push(clock(snap.elapsed));
      if (snap.eta != null) bits.push(`about ${sfAbout(snap.eta)} left`);
      box.querySelector(".muted").textContent = bits.length ? " · " + bits.join(" · ") : "";
      box.querySelector("i").style.width = pct + "%";
      const busy = Object.entries(snap.rules).filter(([r, c]) => S[r] && (c.running || c.failed));   // queued only: its ring says so
      box.querySelector("ul").innerHTML = busy.map(([r, c]) => `<li class="${c.failed ? "failed" : ""}"><span>${
        esc(S[r].name)}</span><span>${c.done}/${c.total || "?"}${c.more ? "+" : ""}${c.running ? ` · ${c.running} running` : ""}${
        c.queued ? ` · ${c.queued} queued` : ""}${c.failed ? ` · ${c.failed} failed` : ""}</span></li>`).join("");
      if (snap.off_map) notes.push(["", `${snap.off_map} job${snap.off_map === 1 ? "" : "s"} from rules not on the map`]);
      if (snap.unnamed) notes.push(["", `${snap.unnamed} job${snap.unnamed === 1 ? "" : "s"} not on a station: the log gives a message instead of the rule's name, and it doesn't fit just one rule. Check that --project is the pipeline's folder`]);
      if (snap.grown && !snap.ended) notes.push(["", `${snap.grown} job${snap.grown === 1 ? "" : "s"} added since the run began (checkpoints): a station's total may still grow`]);
      if (snap.queue_note) notes.push(["", snap.queue_note]);
      if (snap.from_scheduler && sfWhy(snap.queued, snap.queued_why)) notes.push(["", sfWhy(snap.queued, snap.queued_why)]);
      if (snap.connection) notes.push(["warn", "⚠ " + snap.connection]);
      const ends = {finished: "The run finished", failed: "The run failed", stopped: "The run was stopped"};
      if (snap.ended) notes.push(["end", ends[snap.ended] || "The run ended"]);
      if (snap.replay) notes.push(["", "A replay of the log: there is no queue to ask, so nothing shows as queued"]);
    }
    const rows = groupRows(snap);
    box.querySelector(".groups").innerHTML = rows.length ? '<div class="muted">Group jobs</div>' + rows.join("") : "";
    if (lost) notes.push(["warn", "⚠ " + lost]);
    box.querySelector(".notes").innerHTML = notes.map(([k, t]) => `<p class="${k}">${esc(t)}</p>`).join("");
  };
  // the first view, once the first snapshot says where the jobs are: unless the viewer has already moved it
  const side = document.getElementById("sf-side"), mapBox = document.getElementById("map"), V = window.sfView;
  const opened = svg.getAttribute("viewBox");
  let placed = !V || V.linked;                      // a link to one step has its own view
  if (V) V.slack = (vb, fit) => vb.w < fit.w * 0.999 ? (side.offsetWidth + 24) * vb.w / mapBox.clientWidth : 0;
  const place = () => {
    if (placed) return;
    placed = true;
    if (svg.getAttribute("viewBox") !== opened) return;
    const centers = min => Object.entries(S).filter(([, s]) => s.rank >= min)
      .flatMap(([rule]) => G.stations[rule].boxes.map(b => (b[0] + b[2]) / 2));
    const xs = centers(2).length ? centers(2) : centers(1);
    const to = sfStart(V.whole, mapBox.clientWidth, mapBox.clientHeight, xs);
    if (to) V.view(to.scale, to.x, to.y);
  };
  // Notify: the tab's title always says how far the run is; with Notify on, the browser also says when more jobs
  // have failed and when the run ends, for a viewer who is looking at something else
  const pageTitle = document.title, stationNames = {};
  for (const rule in S) stationNames[rule] = S[rule].name;
  const NOTIFY = "Tell me with a browser notification when a job fails and when the run ends";
  let notify = false;
  const setNotify = (on, why) => {
    notify = on;
    notifyButton.classList.toggle("on", on);
    notifyButton.setAttribute("aria-pressed", on);
    notifyButton.title = why || NOTIFY;
    try { localStorage.setItem("sf-notify", on ? "1" : ""); } catch (e) {}
  };
  const notifyButton = tool("sf-notify", "Notify", NOTIFY, () => {
    if (notify) return setNotify(false);
    if (!("Notification" in window)) return setNotify(false, "This browser can't show notifications");
    // the browser asks the viewer, once; after a no it doesn't ask again, and only its own settings can change that
    Promise.resolve(Notification.requestPermission()).then(p => p === "granted" ? setNotify(true)
      : setNotify(false, "Off: the browser doesn't allow notifications from this page. Allow them in its site settings, then try again"));
  });
  try {                                            // on again after a reload, if the browser still allows it
    if (localStorage.getItem("sf-notify") === "1" && Notification.permission === "granted") setNotify(true);
  } catch (e) {}
  const tell = (before, snap) => {
    document.title = sfTitle(snap, pageTitle);
    if (!notify) return;
    for (const n of sfNews(before, snap, stationNames)) try {
      new Notification(n.title, {body: n.body}).onclick = () => focus();
    } catch (e) {}
  };
  // Follow: after each snapshot the view glides to where jobs are running (else queued), at the zoom it has. The
  // viewer moving the map turns it off
  let follow = false, gliding = 0, stuck = "";
  const followButton = tool("sf-follow", "Follow", "Keep the stations with jobs running in view", () => setFollow(!follow));
  const setFollow = on => {
    follow = on;
    followButton.classList.toggle("on", on);
    followButton.setAttribute("aria-pressed", on);
    cancelAnimationFrame(gliding);
    stuck = "";
    track();
  };
  const track = () => {
    if (!follow || !V) return;
    // running stations, else queued: not failed ones, which Notify and their red glow already call out, and which
    // would pull the view away from the work still going on
    const ranked = rank => Object.keys(S).filter(r => S[r].rank === rank).flatMap(r => G.stations[r].boxes);
    const [x, y, w, h] = svg.getAttribute("viewBox").split(/[ ,]+/).map(Number);
    const to = sfFollow({x, y, w, h}, ranked(2).length ? ranked(2) : ranked(1));
    // at the map's edge the view can't reach its place: having tried once, don't glide on the spot at every snapshot
    if (!to || stuck === [to.x, to.y, svg.getAttribute("viewBox")].join()) return;
    cancelAnimationFrame(gliding);
    const scale = mapBox.clientWidth / w, t0 = performance.now();
    const step = now => {
      const t = matchMedia("(prefers-reduced-motion: reduce)").matches ? 1 : Math.min(1, (now - t0) / 400);
      const e = t < 0.5 ? 2 * t * t : 1 - (-2 * t + 2) ** 2 / 2;
      V.view(scale, x + (to.x - x) * e, y + (to.y - y) * e);
      if (t < 1) gliding = requestAnimationFrame(step);
      else stuck = [to.x, to.y, svg.getAttribute("viewBox")].join();
    };
    step(t0);                                      // (no motion wanted: this one step is the whole move)
  };
  const letGo = () => { if (follow) setFollow(false); };
  mapBox.addEventListener("pointerdown", letGo);
  mapBox.addEventListener("wheel", letGo, {passive: true});
  document.addEventListener("keydown", e => {      // the keys that move the map (see the page's own handler)
    if (e.ctrlKey || e.metaKey || e.altKey ||
        (e.target.closest && e.target.closest("#panel, #help, input, select, textarea"))) return;
    if (e.key.startsWith("Arrow") || "+=-_0".includes(e.key)) letGo();
  });
  let prev = null, last = null, timeOn = false;   // (timeOn: the Time tool's; draw reads it, even on a saved page)
  const draw = snap => {
    const started = snap.total > 0;                // before the Job stats table, every station is waiting
    // none on the first snapshot, nor for a big jump (catching up on a log already written): that's not news
    const rise = prev ? snap.done - prev.done : 0, news = rise > 0 && rise <= 40;
    for (const [rule, c] of Object.entries(snap.rules)) {
      if (!S[rule]) continue;
      paint(rule, c, started);
      const before = prev && prev.rules[rule], more = news && before ? c.done - before.done : 0;
      for (let k = 0; k < more; k++)
        for (const [line, a, b] of S[rule].hops) token(line, a, b, k * 400 / more);
    }
    // in step: a station's pulse starts when it starts running, so the stations' would drift apart; every one is
    // set to start at the page's time zero instead
    for (const e of svg.querySelectorAll("#sf-live-lines .running"))
      for (const a of e.getAnimations()) if (a.startTime !== 0) a.startTime = 0;
    tell(prev, snap);
    prev = snap;
    if (timeOn) heat(snap);
    place();
    track();
    relabel();
    drawGroups(snap);
    counts(snap);
  };
  // each panel starts with its rule's counts: kept up to date in the hidden panels, which hovering copies, and
  // in the one showing
  const panelRule = {};
  for (const g of document.querySelectorAll(".sf-hot")) panelRule[g.dataset.panel] = g.dataset.rule;
  const strip = parent => {
    let s = parent.querySelector(":scope > .sf-counts");
    if (!s) { s = document.createElement("div"); s.className = "sf-counts"; parent.prepend(s); }
    return s;
  };
  const counts = snap => {
    const started = !!(snap && snap.total), on = document.querySelector(".sf-hot.on");
    for (const [pid, rule] of Object.entries(panelRule)) {
      const f = snap && snap.filter, c = snap && snap.rules[rule];      // a filter: only the jobs with its value
      const html = `<div class="name">${esc(rule)}</div>` + (f ? `<div class="grp">Jobs for <b>${esc(f.value)}</b>, ${
        c && c.total ? "seen so far" : "none seen so far"}</div>` : "") + (f && !(c && c.total) ? "" :
        sfCounts(c, started)) + groupLine(rule, snap);
      const hidden = document.getElementById(pid);
      if (hidden) { const s = strip(hidden); if (s.innerHTML !== html) s.innerHTML = html; }
      if (on && on.dataset.panel === pid) {
        const s = strip(document.getElementById("panel-body"));
        if (s.innerHTML !== html) s.innerHTML = html;
      }
    }
  };
  // Job groups, as the run reveals them: a badge on each station of a group, a line in its panel, its group mates
  // lit while it is open, and the group's jobs in the status box
  const GROUP_COLORS = ["#7c3aed", "#0f766e", "#be185d", "#4338ca", "#92400e", "#475569"];
  let groupKey = "", groupInfo = {};               // group -> {tag, color}
  const ruleGroup = {}, badges = el("g", {});      // rule -> group; the badges, over the rings
  const tags = names => {                          // a letter each: from the end of its name, if not taken
    const used = new Set(), out = {};
    for (const n of names) {
      const letters = n.split("_").reverse().map(p => p[0] || "").concat([...n])
        .map(c => c.toUpperCase()).filter(c => /[A-Z0-9]/.test(c));
      let t = letters.find(c => !used.has(c)), k = 1;
      while (!t) { if (!used.has(String(k))) t = String(k); k++; }
      used.add(t); out[n] = t;
    }
    return out;
  };
  const overlaps = (a, b) => a[0] < b[2] && b[0] < a[2] && a[1] < b[3] && b[1] < a[3];
  const blockers = G.labels.concat(...Object.values(G.stations).map(st => st.boxes));
  const badgeAt = box => {                         // a corner of the station clear of labels and other stations
    const [x0, y0, x1, y1] = box, w = 18, h = 16;
    const spots = [[x1 - 6, y0 - 14], [x0 - 12, y0 - 14], [x1 - 6, y1 - 2], [x0 - 12, y1 - 2]];
    return spots.find(([x, y]) => !blockers.some(o => o !== box && overlaps([x, y, x + w, y + h], o))) || spots[0];
  };
  const drawGroups = snap => {
    const groups = (snap && snap.groups) || {}, names = Object.keys(groups).sort();
    const key = JSON.stringify(names.map(n => [n, groups[n].rules]));
    if (key === groupKey) return;
    groupKey = key;
    badges.replaceChildren();
    for (const r in ruleGroup) delete ruleGroup[r];
    const t = tags(names);
    groupInfo = {};
    names.forEach((n, i) => {
      const info = groupInfo[n] = {tag: t[n], color: GROUP_COLORS[i % GROUP_COLORS.length]};
      for (const r of groups[n].rules) {
        ruleGroup[r] = n;
        for (const box of (G.stations[r] || {boxes: []}).boxes) {
          const [x, y] = badgeAt(box), b = el("g", {class: "badge"}, badges);
          el("rect", {x, y, width: 18, height: 16, rx: 4, fill: info.color}, b);
          el("text", {x: x + 9, y: y + 8}, b).textContent = info.tag;
        }
      }
    });
    lightMates();
  };
  const tag = n => { const info = groupInfo[n] || {tag: "?", color: GROUP_COLORS[5]};
    return `<span class="sf-tag" style="background:${info.color}">${esc(info.tag)}</span>`; };
  const groupLine = (rule, snap) => {
    const n = ruleGroup[rule], g = n && snap && snap.groups[n];
    if (!g) return "";
    const mates = g.rules.filter(r => r !== rule).map(r => `<b>${esc(S[r] ? S[r].name : r)}</b>`);
    const others = g.partial ? (mates.length ? ", and maybe others" : " other rules") : "";
    const text = mates.length || others ? `Runs in group jobs with ${mates.join(", ")}${others}` : "Runs in group jobs";
    return `<div class="grp">${tag(n)} ${text} (group ${esc(n)})</div>`;
  };
  const lightMates = () => {                       // the open station's group mates, lit
    const on = document.querySelector(".sf-hot.on"), n = on && ruleGroup[on.dataset.rule];
    for (const h of document.querySelectorAll(".sf-hot")) {
      const want = !!n && h !== on && ruleGroup[h.dataset.rule] === n;
      if (h.classList.contains("sf-mate") !== want) h.classList.toggle("sf-mate", want);
    }
  };
  new MutationObserver(lightMates).observe(document.getElementById("sf-hotspots"),
                                           {subtree: true, attributes: true, attributeFilter: ["class"]});
  const groupRows = snap => Object.keys((snap && snap.groups) || {}).sort().map(n => {
    const g = snap.groups[n], bits = [];
    if (g.finished) bits.push(`${g.finished} finished`);
    if (g.running) bits.push(`${g.running} running`);
    if (g.queued) bits.push(`${g.queued} queued`);
    if (g.failed) bits.push(`<span class="failed">${g.failed} failed</span>`);
    if (!bits.length) bits.push(`${g.submitted} submitted`);
    return `<div><span>${tag(n)} ${esc(n)}</span><span>${bits.join(" · ")}</span></div>`;
  });
  counts(null);
  // Show code, in a pinned panel's buttons; each station opens with its code hidden
  const panel = document.getElementById("panel"), code = document.createElement("button");
  code.type = "button"; code.id = "panel-code"; code.textContent = "Show code";
  code.title = "Show the rule's code";
  document.getElementById("panel-tools").prepend(code);
  const showCode = on => {
    panel.classList.toggle("code", on);
    code.textContent = on ? "Hide code" : "Show code";
    if (!on || panel.style.display !== "block") return;
    const r = panel.getBoundingClientRect(), pad = 12;      // grown with its code: keep it on the screen
    if (r.right > innerWidth - pad) panel.style.left = Math.max(pad, innerWidth - pad - r.width) + "px";
    if (r.bottom > innerHeight - pad) panel.style.top = Math.max(pad, innerHeight - pad - r.height) + "px";
  };
  code.addEventListener("click", e => {             // the code or the details, not both
    e.stopPropagation();
    const on = !panel.classList.contains("code");
    if (on && panel.classList.contains("details")) showDetails(false);
    showCode(on);
  });
  // Details, beside Show code: the rule's jobs, requests, times and (from sacct, on asking) what they used
  const more = document.createElement("button"), sec = document.createElement("div");
  more.type = "button"; more.id = "panel-details"; more.textContent = "Details";
  more.title = "The rule's jobs: what they asked for, how long they take, what they used";
  code.after(more);
  sec.id = "sf-details";
  document.getElementById("panel-body").after(sec);
  let dRule = null, dData = null, dAll = false, dTimer = null, dPending = false, dRows = 200;
  let dLog = null;                                 // the failed job's log shown under the table, kept across redraws
  const dRender = () => {
    if (!dData) { sec.innerHTML = '<p class="muted">Loading…</p>'; return; }
    const note = dData.note ? `<p class="muted">${esc(dData.note)}</p>` : dPending ? '<p class="muted">Fetching usage…</p>' : "";
    sec.innerHTML = sfDetails(dData, dAll, dLog) + note;
    const pre = sec.querySelector(".joblog pre");
    if (pre) pre.scrollTop = pre.scrollHeight;     // the end of a log is where it says what went wrong
    const r = panel.getBoundingClientRect(), pad = 12;      // grown with its details: keep it on the screen
    if (r.right > innerWidth - pad) panel.style.left = Math.max(pad, innerWidth - pad - r.width) + "px";
    if (r.bottom > innerHeight - pad) panel.style.top = Math.max(pad, innerHeight - pad - r.height) + "px";
    const all = sec.querySelector("button.all");
    if (all) all.addEventListener("click", e => {    // the rows already here, then 200 more at a time
      e.stopPropagation();
      if (!dAll && dData.jobs.length > 20) { dAll = true; dRender(); } else { dAll = true; dRows += 200; dFetch(false); }
    });
    for (const b of sec.querySelectorAll("button.log")) b.addEventListener("click", async e => {
      e.stopPropagation();                         // a failed job's log, read only on this click; again hides it
      const id = b.dataset.id, rule = dRule;
      if (dLog && dLog.id === id) { dLog = null; dRender(); return; }
      dLog = {id}; dRender();
      let got;
      try {
        const r = await fetch(`joblog?id=${encodeURIComponent(id)}`, {cache: "no-store"});
        got = r.ok ? await r.json() : {text: "", note: r.status === 404 ? "no such job in this run" : r.statusText};
      } catch (err) { got = {text: "", note: "could not reach the slitherflow server"}; }
      if (rule === dRule && dLog && dLog.id === id) { dLog = {id, ...got}; dRender(); }
    });
  };
  const dFetch = async usage => {
    const rule = dRule;
    try {
      const r = await fetch(`details?rule=${encodeURIComponent(rule)}&rows=${dRows}${usage ? "&usage=1" : ""}`,
                            {cache: "no-store"});
      if (!r.ok) throw new Error(r.statusText);
      const d = await r.json();
      if (rule !== dRule) return;
      if (usage || !dData || !dData.fetched || d.fetched) dData = d;
      if (usage) dPending = false;
    } catch (e) { if (rule === dRule) { dData = dData || {jobs: []}; dData.note = "could not reach the slitherflow server"; dPending = false; } }
    if (rule === dRule) dRender();
  };
  const showDetails = on => {
    clearInterval(dTimer); dTimer = null;
    panel.classList.toggle("details", on);
    more.textContent = on ? "Hide details" : "Details";
    dLog = null;
    if (!on) { dRule = null; dData = null; sec.innerHTML = ""; return; }
    const hot = document.querySelector(".sf-hot.on");
    dRule = hot && hot.dataset.rule; dAll = false; dData = null; dPending = true; dRows = 200;
    if (!dRule) return;
    dRender();
    dFetch(false).then(() => dFetch(true));
    dTimer = setInterval(() => dFetch(true), 60000);
  };
  more.addEventListener("click", e => {
    e.stopPropagation();
    const on = !panel.classList.contains("details");
    if (on) showCode(false);
    showDetails(on);
  });
  new MutationObserver(() => {                     // the panel closed (×, Esc): stop asking sacct
    if (panel.style.display !== "block" && panel.classList.contains("details")) showDetails(false);
  }).observe(panel, {attributes: true, attributeFilter: ["style"]});
  new MutationObserver(() => { showCode(false); if (panel.classList.contains("details")) showDetails(false); })
    .observe(document.getElementById("panel-body"), {childList: true});
  tool("sf-save", "Save", "Download this view of the run as a page that opens without slitherflow",
       () => { location.href = "snapshot.html" + (Q.w ? "?w=" + encodeURIComponent(Q.w) : ""); });
  if (F) {                                         // the tools and Details need the server
    box.querySelector(".tools").style.display = "none";
    more.style.display = "none";
    last = F.snap;
    draw(last);
    status(last, null);
    const f = last.filter;                         // saved while following one sample: the stations count only it
    if (f) box.querySelector(".notes").insertAdjacentHTML("beforeend",
      `<p>Stations show only the jobs with <b>${esc(f.value)}</b>: ${f.done} of ${f.jobs} seen so far done</p>`);
    return;
  }
  // what /state is asked: Q.at (a replay's log time) and Q.w (a wildcard value to follow), set by their tools;
  // `ticks` run before each poll, `drawn` get each snapshot drawn
  const Q = {}, ticks = [], drawn = [];
  const stateUrl = () => { const q = Object.keys(Q).filter(k => Q[k] != null)
    .map(k => `${k}=${encodeURIComponent(Q[k])}`).join("&"); return q ? "state?" + q : "state"; };
  let asked = 0, answered = 0;
  // the next snapshot is not news (no tokens for what changed), nor is an answer already on its way
  const forget = () => { prev = null; answered = asked + 1; };
  let asking = false, again = false;
  const ask = async () => {                        // a poll, or at once (a scrub): a later answer wins
    // one question at a time: a slider dragged across a big replay would otherwise queue up a slow answer for
    // every place it passed; the latest is asked once this one is in
    if (asking) { again = true; return; }
    asking = true;
    try { await askNow(); } finally { asking = false; }
    if (again) { again = false; ask(); }
  };
  const askNow = async () => {
    const n = ++asked;
    let lost = null;
    try {
      const r = await fetch(stateUrl(), {cache: "no-store"});
      if (!r.ok) throw new Error(r.statusText);
      const snap = await r.json();
      if (n < answered) return;
      answered = n; last = snap;
      draw(last);
      for (const f of drawn) f(last);
    } catch (e) { if (n < answered) return; lost = "lost the connection to the slitherflow server"; }
    status(last, lost);
  };
  // Time: each station's fill shows the share of a typical job's life spent waiting in the queue, from the
  // snapshot's per-rule typical wait and run (no extra request); stations without them are left plain
  const legend = document.createElement("div");
  legend.className = "legend";
  box.querySelector(".tools").before(legend);
  const heat = snap => {
    const rgb = (back ? getComputedStyle(back).fill : "").match(/[0-9]+/g), dark = !!rgb && rgb[0] * 0.3 + rgb[1] * 0.59 + rgb[2] * 0.11 < 128;
    let timed = 0;
    for (const [rule, s] of Object.entries(S)) {
      const share = timeOn ? sfShare(snap && snap.time && snap.time[rule]) : null;
      if (share != null) timed++;
      for (const m of s.marks) {
        m.fill.style.fill = !timeOn ? "" : share == null ? "none" : sfHeat(share, dark);
        m.fill.style.opacity = timeOn && share != null ? "0.95" : "";
      }
    }
    legend.innerHTML = !timeOn ? "" : `<div>Share of a typical job's time spent queued</div><div class="scale">` +
      `<span>running</span>${[0, 0.2, 0.4, 0.6, 0.8].map(x => `<i style="background: ${sfHeat(x, dark)}" title="${
      100 * x}–${100 * x + 20}%"></i>`).join("")}<span>waiting</span></div><div class="muted">${timed ? "Plain stations: no waits timed" :
      "No waits timed yet: SLURM only, for jobs submitted while this page's server is watching"}</div>`;
  };
  tool("sf-time", "Time", "Color the stations by how much of a typical job's time is spent waiting in the queue",
       b => { timeOn = !timeOn; b.classList.toggle("on", timeOn); heat(last); });
  // Tuning: a report on each rule's finished jobs, made by the server only when this is opened
  const tuneBox = document.createElement("div");
  tuneBox.id = "sf-tuning"; tuneBox.hidden = true;
  tuneBox.setAttribute("role", "dialog"); tuneBox.setAttribute("aria-label", "Tuning report");
  document.body.append(tuneBox);
  let tuneData = null;
  const tuneShow = () => {
    const yaml = tuneData ? sfYaml(tuneData.rows) : "";
    tuneBox.innerHTML = `<div class="head"><b>Tuning</b><span><button type="button" class="copy"${yaml ? "" : " disabled"}>` +
      'Copy as YAML</button><button type="button" class="close" aria-label="Close" title="Close (Esc)">&times;</button></span></div>' +
      (tuneData ? sfTuning(tuneData) + (yaml ? `<details><summary>The YAML, for a Snakemake profile</summary><pre>${
        esc(yaml)}</pre></details>` : "") : '<p class="muted">Looking up the finished jobs…</p>');
    tuneBox.querySelector(".close").addEventListener("click", () => tuneOpen(false));
    const copy = tuneBox.querySelector(".copy");
    copy.addEventListener("click", async () => {
      try { await navigator.clipboard.writeText(yaml); copy.textContent = "Copied"; }
      catch (e) {                                  // no clipboard: open the YAML, selected, to copy by hand
        const d = tuneBox.querySelector("details"); d.open = true;
        getSelection().selectAllChildren(d.querySelector("pre")); copy.textContent = "Selected: press Ctrl-C or ⌘C";
      }
    });
  };
  const tuneOpen = async on => {
    tuneBox.hidden = !on;
    tuneButton.classList.toggle("on", on);
    if (!on) return;
    tuneData = null; tuneShow();
    try {
      const r = await fetch("tuning", {cache: "no-store"});
      if (!r.ok) throw new Error(r.statusText);
      tuneData = await r.json();
    } catch (e) { tuneData = {rows: [], note: "could not reach the slitherflow server"}; }
    if (!tuneBox.hidden) tuneShow();
  };
  const tuneButton = tool("sf-tune", "Tuning", "What each rule's finished jobs asked for and used, and what to ask for",
                          () => tuneOpen(tuneBox.hidden));
  document.addEventListener("keydown", e => { if (e.key === "Escape" && !tuneBox.hidden) tuneOpen(false); });
  const poll = async () => { for (const f of ticks) f(); await ask(); setTimeout(poll, 500); };
__REPLAY__
__FILTER__
  poll();
})();
