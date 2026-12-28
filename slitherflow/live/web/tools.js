// the box's line on the queue: "42 queued: 30 Priority, 12 Resources", the four commonest reasons
const sfWhy = (n, why) => !n || !why || !why.length ? "" : `${n} queued: ` + why.slice(0, 3 + (why.length === 4))
  .map(([r, k]) => `${k} ${r}`).concat(why.length > 4 ? [`${why.slice(3).reduce((a, [, k]) => a + k, 0)} other`] : [])
  .join(", ");
const sfWait = s => s < 60 ? "under 1 min" : sfMins(s);
// the share of a typical job's life spent waiting, from a rule's {wait, run}: null without both
const sfShare = t => t && t.wait != null && t.run != null && t.wait + t.run > 0 ? t.wait / (t.wait + t.run) : null;
// an ordered scale in five steps of one hue (blue, clear of the green, amber and red that mean done, running and
// failed): from mostly running, near the map's background, to mostly waiting, far from it. Each theme has its own
// steps, checked for even lightness steps and contrast against its background
const SF_HEAT = {light: ["#86b6ef", "#5598e7", "#2a78d6", "#1c5cab", "#104281"],
                 dark: ["#184f95", "#256abf", "#3987e5", "#6da7ec", "#9ec5f4"]};
const sfHeat = (share, dark) => SF_HEAT[dark ? "dark" : "light"][Math.min(4, Math.floor(Math.max(0, share) * 5))];
// The tuning report (the /tuning answer) as a table, and as a Snakemake profile's set-resources block
const sfTuning = t => {
  const rows = t.rows || [], cell = v => `<td>${v}</td>`;
  let html = "";
  if (rows.length) html = '<table class="tune"><tr><th>Rule</th><th>Finished</th><th>Asked for</th><th>Peak memory</th>' +
    '<th>Run time</th><th>CPU use</th><th>Waited</th><th>Suggested</th></tr>' + rows.map(r => {
    const a = r.asked || {};
    const ask = [a.cpus ? `${a.cpus} core${a.cpus === 1 ? "" : "s"}` : null, a.mem ? sfMem(a.mem) : null, a.limit ? sfDur(a.limit) : null]
      .filter(Boolean).join(" · ") || "—";
    const x = a.mem && r.peak ? a.mem / r.peak : null;
    const flag = r.flag && x ? ` <small class="${r.flag}">asks ${x < 10 ? x.toFixed(1) : Math.round(x)}×${
      r.flag === "tight" ? ": tight" : ""}</small>` : "";
    const run = r.typical != null ? `typical ${sfWait(r.typical)}, longest ${sfDur(r.longest)}` : "—";
    const tip = [r.mem_mb ? sfMem(r.mem_mb * 1024 ** 2) : null, r.runtime ? sfDur(r.runtime * 60) : null]
      .filter(Boolean).join(" · ") || "—";
    return `<tr class="${r.flag || ""}">` + cell(esc(r.rule)) + cell(`${r.done} <small>(${r.sampled} sampled)</small>`) +
      cell(ask) + cell(sfMem(r.peak) + flag) + cell(run) + cell(r.cpu_eff != null ? `${Math.round(100 * r.cpu_eff)}%` : "—") +
      cell(r.wait != null ? sfWait(r.wait) : "—") + cell(tip) + "</tr>";
  }).join("") + "</table>";
  else html = '<p class="muted">No finished jobs yet</p>';
  html += `<p class="muted">From the ${t.per_rule || 30} latest finished jobs of each rule (their last try). Suggested: ` +
    "memory 3× the peak and time 2× the longest, rounded up. Asks over 5× the peak, or under 1.5×, are marked. " +
    "CPU use: CPU time ÷ (run time × cores).</p>";
  if (t.note) html += `<p class="muted">${esc(t.note)}</p>`;
  return html;
};
const sfYaml = rows => {
  const out = (rows || []).filter(r => r.mem_mb || r.runtime).map(r => `  ${r.rule}:\n` +
    (r.mem_mb ? `    mem_mb: ${r.mem_mb}\n` : "") + (r.runtime ? `    runtime: ${r.runtime}\n` : ""));
  return out.length ? "set-resources:\n" + out.join("") : "";
};
