// how much to enlarge a label of `size` map units at `k` screen px per unit: under 10 px it goes to 12 px (at most 4x)
const sfGrow = (size, k) => size * k >= 10 ? 1 : Math.min(4, 12 / (size * k));
// The first view of a map much wider than the window (W by H px): as tall as the window, so its labels can be read,
// across the stations at `xs` (those with jobs running), or from the start. Fit still shows the whole map. null:
// the whole map is nearly as big, so start with that
const sfStart = (whole, W, H, xs) => {
  const all = Math.min(W / whole.w, H / whole.h), scale = Math.min(1.5, H / whole.h);
  if (scale < all * 1.2) return null;
  const w = W / scale, mid = xs.length ? (Math.min(...xs) + Math.max(...xs)) / 2 : whole.x + w / 2;
  return {scale, x: Math.max(whole.x, Math.min(mid - w / 2, whole.x + whole.w - w)), y: whole.y + (whole.h - H / scale) / 2};
};
// which labels to enlarge by `f`, each about its point `at` (the side facing its station): the most urgent first
// (`rank`: 0 is no need), and none that would run into one already enlarged. Gives {id: its enlarged box}
const sfPick = (labels, f) => {
  const out = {}, placed = [];
  if (f <= 1) return out;
  for (const l of labels.filter(l => l.rank > 0).sort((a, b) => b.rank - a.rank)) {
    const [ax, ay] = l.at, b = l.box.map((v, i) => i % 2 ? ay + (v - ay) * f : ax + (v - ax) * f);
    if (placed.some(p => b[0] < p[2] && p[0] < b[2] && b[1] < p[3] && p[1] < b[3])) continue;
    placed.push(b);
    out[l.id] = b;
  }
  return out;
};
// the tab's title: how far the run is, with a cross once a job has failed (or the run failed or was stopped) and a
// tick once it has finished cleanly
const sfTitle = (snap, base) => {
  if (!snap || !snap.total) return base;
  const bad = snap.failed || snap.ended === "failed" || snap.ended === "stopped";
  return `${bad ? "✗ " : snap.ended === "finished" ? "✓ " : ""}${Math.round(100 * snap.done / snap.total)}% · ${base}`;
};
// what has happened between two snapshots that is worth a notification, as [{title, body}]: more jobs failed (at
// the stations in `names`, rule -> station name, in map order) and the run ended. Nothing for the first snapshot:
// what it shows was there before the page opened
const sfNews = (prev, snap, names) => {
  if (!prev || snap.replay) return [];            // a replay is history
  const out = [], rose = snap.failed - prev.failed, jobs = `${snap.done} of ${snap.total} jobs done`;
  if (rose > 0) {
    // (a filter's counts are one sample's and the failures the whole run's: no station can be named then)
    const at = snap.filter ? [] : Object.keys(names).filter(r => snap.rules[r] && snap.rules[r].failed > ((prev.rules[r] || {}).failed || 0))
      .map(r => names[r]);
    out.push({title: `${rose} job${rose === 1 ? "" : "s"} failed${at.length ? " at " + at.join(", ") : ""}`,
              body: `${snap.failed} failed so far · ${jobs}`});
  }
  if (snap.ended && !prev.ended)
    out.push({title: {finished: "The run finished", failed: "The run failed", stopped: "The run was stopped"}[snap.ended]
                     || "The run ended", body: jobs + (snap.failed ? ` · ${snap.failed} failed` : "")});
  return out;
};
// Follow: where the view {x, y, w, h} (map units) should go to keep the stations in `boxes` in sight, as its new
// top-left corner {x, y}: centered on them, once their center has left the middle 60% of the view across or down.
// null: stay
const sfFollow = (view, boxes) => {
  if (!boxes.length) return null;
  const cx = (Math.min(...boxes.map(b => b[0])) + Math.max(...boxes.map(b => b[2]))) / 2;
  const cy = (Math.min(...boxes.map(b => b[1])) + Math.max(...boxes.map(b => b[3]))) / 2;
  const mid = (c, from, size) => c >= from + 0.2 * size && c <= from + 0.8 * size;
  return mid(cx, view.x, view.w) && mid(cy, view.y, view.h) ? null : {x: cx - view.w / 2, y: cy - view.h / 2};
};
// when a snapshot was taken (seconds since the epoch), as "9 Dec 2026, 14:05", in `timeZone` (the viewer's if none)
const sfTaken = (secs, timeZone) => {
  const p = {};
  for (const {type, value} of new Intl.DateTimeFormat("en-GB", {year: "numeric", month: "numeric", day: "numeric",
      hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZone}).formatToParts(new Date(secs * 1000)))
    p[type] = value;
  const month = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(" ")[p.month - 1];
  return `${+p.day} ${month} ${p.year}, ${p.hour}:${p.minute}`;
};
