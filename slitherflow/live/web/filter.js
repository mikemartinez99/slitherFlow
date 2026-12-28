  const FILTER_CSS = `
    #sf-run .filter { margin-top: 8px; padding-top: 6px; border-top: 1px solid var(--edge); font-size: 12px; }
    #sf-run .filter[hidden] { display: none; }
    #sf-run .filter .pick { display: flex; gap: 6px; }
    #sf-run .filter input { flex: 1; min-width: 0; font: 12px system-ui, sans-serif; padding: 2px 6px;
      border: 1px solid var(--edge); border-radius: 6px; background: var(--bg); color: var(--ink); }
    #sf-run .filter button { font: 12px system-ui, sans-serif; padding: 2px 8px; border-radius: 6px; cursor: pointer;
      border: 1px solid var(--edge); background: var(--bg); color: var(--ink); }
    #sf-run .filter p { margin: 4px 0 0; color: var(--muted); }
    #sf-run .filter b { color: var(--ink); }`;
  document.head.append(Object.assign(document.createElement("style"), {textContent: FILTER_CSS}));
  const fRow = document.createElement("div");
  fRow.className = "filter"; fRow.hidden = true;
  fRow.innerHTML = `<div class="pick"><input list="sf-wild" placeholder="A sample, or another wildcard's value"
    aria-label="Follow the jobs with this wildcard value" spellcheck="false"><button type="button">Clear</button></div>
    <datalist id="sf-wild"></datalist><p></p>`;
  box.querySelector(".tools").before(fRow);
  fRow.addEventListener("keydown", e => e.stopPropagation());      // typing a value doesn't zoom or pan the map
  const fInput = fRow.querySelector("input"), fList = fRow.querySelector("datalist"), fNote = fRow.querySelector("p");
  const suggest = async () => {                     // the most common values, with how many jobs have each
    try {
      const r = await fetch("wildcards", {cache: "no-store"});
      if (r.ok) fList.innerHTML = (await r.json()).values.map(([v, n]) =>
        `<option value="${esc(v)}">${n} job${n === 1 ? "" : "s"}</option>`).join("");
    } catch (e) {}
  };
  const filterTo = value => {
    Q.w = value || null;
    fButton.classList.toggle("on", !!Q.w);
    fNote.textContent = Q.w ? "Looking…" : "";
    forget();                                       // the counts change all at once: no tokens for that
    ask();
  };
  const fButton = tool("sf-filter", "Filter", "Follow one sample (or other wildcard value) through the map", () => {
    fRow.hidden = !fRow.hidden;
    if (!fRow.hidden) { suggest(); fInput.focus(); }
  });
  fInput.addEventListener("focus", suggest);
  fInput.addEventListener("change", () => filterTo(fInput.value.trim()));
  fInput.addEventListener("keydown", e => { if (e.key === "Escape") { fInput.value = ""; filterTo(""); } });
  fRow.querySelector("button").addEventListener("click", () => { fInput.value = ""; filterTo(""); });
  drawn.push(snap => {
    const f = snap.filter;
    if (!f || f.value !== Q.w) return;              // an answer to an earlier question
    const bits = [`${f.done} of ${f.jobs} job${f.jobs === 1 ? "" : "s"} seen so far done`];
    if (f.running) bits.push(`${f.running} running`);
    if (f.queued) bits.push(`${f.queued} queued`);
    if (f.failed) bits.push(`${f.failed} failed`);
    fNote.innerHTML = f.jobs ? `Following <b>${esc(f.value)}</b>: ${bits.join(" · ")}` :
      `No jobs with <b>${esc(f.value)}</b> seen so far`;
  });
