const sfAbout = secs => {
  if (secs < 3600) return `${Math.max(5, Math.round(secs / 300) * 5)} min`;
  const q = Math.round(secs / 900), h = Math.floor(q / 4), m = (q % 4) * 15;
  return m ? `${h} h ${m} min` : `${h} h`;
};
const sfMem = b => b == null ? "—" : b >= 1024 ** 3 ? `${+(b / 1024 ** 3).toFixed(b < 10 * 1024 ** 3 ? 1 : 0)} GB`
  : `${Math.round(b / 1024 ** 2)} MB`;
const sfDur = s => { if (s == null) return "—"; s = Math.round(s);
  const h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60, ss = String(s % 60).padStart(2, "0");
  return `${h}:${String(m).padStart(2, "0")}:${ss}`; };
const sfMins = s => s == null ? "—" : s < 3600 ? `${Math.max(1, Math.round(s / 60))} min` : sfDur(s);
const sfNear = (a, b) => a != null && b ? a > 0.9 * b : false;
const sfRisk = j => Math.max(j.limit && j.elapsed != null ? j.elapsed / j.limit : 0,
                             j.mem_req && j.max_rss != null ? j.max_rss / j.mem_req : 0);
const sfAtRisk = j => sfNear(j.elapsed, j.limit) || sfNear(j.max_rss, j.mem_req);
// failed first, then running jobs nearest a limit, then the rest as they came
const sfOrder = jobs => jobs.map((j, i) => [j, i]).sort(([a, i], [b, k]) => {
  const rank = j => j.state === "failed" ? 0 : j.state === "running" ? 1 : 2;
  return rank(a) - rank(b) || (rank(a) === 1 ? sfRisk(b) - sfRisk(a) : 0) || i - k;
}).map(([j]) => j);
// `log`: a failed job's log, open under the table: {id} while it is read, then {id, path, text, note}
const sfDetails = (d, all, log) => {
  const out = [], line = (k, v) => out.push(`<tr><th>${k}</th><td>${v}</td></tr>`);
  const a = d.asked || {}, grp = d.shared ? ", for the group" : "";
  if (a.cpus || a.mem || a.limit)
    line("Asked for", [a.cpus ? `${a.cpus} cores` : null, a.mem ? sfMem(a.mem) : null,
                       a.limit ? sfDur(a.limit) : null].filter(Boolean).join(" · ") + grp);
  const jobs = sfOrder(d.jobs);
  const run = jobs.filter(j => j.state === "running"), wait = jobs.filter(j => j.state === "queued");
  // the server sums up all the rule's jobs; the rows it sends are only the first of them
  const times = run.map(j => j.elapsed).filter(t => t != null).sort((a, b) => a - b);
  const sum = d.running || {n: run.length, min: times[0], max: times[times.length - 1],
                            median: times[Math.floor((times.length - 1) / 2)], near: run.filter(sfAtRisk).length};
  if (sum.n) {
    let head = `${sum.n}`;
    if (sum.n > 1 && sum.min != null) head += ` · ${sfDur(sum.min)} to ${sfDur(sum.max)} in (median ${sfDur(sum.median)})`;
    if (sum.near) head += ` · <span class="amber">${sum.near} near a limit</span>`;
    line("Running", head + "<br>" + run.slice(0, 3).map(j => `<span class="${sfAtRisk(j) ? "amber" : ""}">${
      esc(j.id)} ${sfDur(j.elapsed)}${j.limit ? ` of ${sfDur(j.limit)}` : ""}${
      j.max_rss != null ? `, ${sfMem(j.max_rss)} so far` : ""}</span>`).join("<br>"));
  }
  let why = d.waiting;
  if (!why) { why = {}; for (const j of wait) why[j.reason || "waiting"] = (why[j.reason || "waiting"] || 0) + 1; }
  if (Object.keys(why).length) {
    line("Waiting", Object.entries(why).map(([r, n]) => `${n} · ${esc(r)}`).join(", "));
  }
  const wt = d.waited;                             // in the queue, before starting: for jobs timed while watching
  if (wt) line("Waited", `typical ${sfWait(wt.typical)} · longest ${sfDur(wt.longest)} <small>(${wt.n} job${
    wt.n === 1 ? "" : "s"} timed)</small>`);
  if (d.typical != null || d.peak != null)
    line("Finished", [d.typical != null ? `typical ${sfMins(d.typical)}` : null,
                      d.longest != null ? `longest ${sfDur(d.longest)}` : null,
                      d.peak != null ? `peak ${sfMem(d.peak)}${a.mem ? ` of ${sfMem(a.mem)}` : ""}` : null]
      .filter(Boolean).join(" · ") + (d.peak != null || a.mem ? grp : ""));
  if (d.eta != null) line("This station", d.eta ? `done in about ${sfAbout(d.eta)}` : "about done");
  let html = out.length ? `<table class="sum">${out.join("")}</table>` : "";
  const rows = all ? jobs : jobs.slice(0, 20);
  if (rows.length) {
    html += '<table class="jobs"><tr><th>Job</th><th>State</th><th>Time</th><th>Peak</th><th>CPU</th></tr>' +
      rows.map(j => {
        const name = j.group ? `${esc(j.id)}<br><small>group ${esc(j.group)} (${j.rules.length} rules)</small>`
          : esc(j.id) + (j.attempt > 1 ? ` <small>try ${j.attempt}</small>` : "");
        const st = j.slurm_state && j.slurm_state !== "COMPLETED" ? j.slurm_state.toLowerCase().replace(/_/g, " ")
          : j.state;
        const tc = sfNear(j.elapsed, j.limit) ? ' class="amber"' : "", mc = sfNear(j.max_rss, j.mem_req) ? ' class="amber"' : "";
        const btn = j.state === "failed" ? ` <button type="button" class="log" data-id="${esc(j.id)}">${
          log && log.id === j.id ? "Hide log" : "Log"}</button>` : "";
        return `<tr class="${esc(j.state)}"><td>${name}</td><td>${esc(st)}${btn}${j.reason ? `<br><small>${esc(j.reason)}</small>` : ""}</td>` +
          `<td${tc}>${sfDur(j.elapsed)}${j.limit ? ` / ${sfDur(j.limit)}` : ""}</td><td${mc}>${sfMem(j.max_rss)}${
          j.mem_req ? ` / ${sfMem(j.mem_req)}` : ""}</td><td>${sfDur(j.cpu_time)}</td></tr>`;
      }).join("") + "</table>";
    const total = d.rows_total || jobs.length;
    if (rows.length < total) html += `<button type="button" class="all">Show more (${rows.length} of ${total})</button>`;
  } else html += '<p class="muted">No jobs yet</p>';
  if (log) html += `<div class="joblog"><small>Log of job ${esc(log.id)}${log.path ? `: ${esc(log.path)}` : ""}${
    log.text ? " (its end)" : ""}</small>${!("text" in log) ? '<p class="muted">Reading…</p>' : log.text ?
    `<pre>${esc(log.text)}</pre>` : ""}${log.note ? `<p class="muted">${esc(log.note)}</p>` : ""}</div>`;
  if (d.more) html += `<p class="muted">Usage for the 200 jobs most worth checking; ${d.more} more without it</p>`;
  return html;
};
