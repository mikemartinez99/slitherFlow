  const REPLAY_CSS = `
    #sf-timeline { display: flex; align-items: center; gap: 10px; padding: 6px 12px; font: 13px system-ui, sans-serif;
                   background: var(--panel); color: var(--ink); border-top: 1px solid var(--edge); }
    #sf-timeline input { flex: 1; min-width: 120px; accent-color: #16a34a; }
    #sf-timeline .when { font-variant-numeric: tabular-nums; white-space: nowrap; min-width: 15em; }
    #sf-timeline button, #sf-timeline select { font: 13px system-ui, sans-serif; border: 1px solid var(--edge);
      border-radius: 6px; background: var(--bg); color: var(--ink); padding: 2px 8px; cursor: pointer; }
    #sf-timeline button { min-width: 34px; }
    .sf-replay #panel-details { display: none; }
    .sf-replay #sf-notify, .sf-replay #sf-save, .sf-replay #sf-time, .sf-replay #sf-tune { display: none; }
    @media print { #sf-timeline { display: none; } }`;
  const replayBar = end => {
    document.head.append(Object.assign(document.createElement("style"), {textContent: REPLAY_CSS}));
    document.body.classList.add("sf-replay");       // not <html>: the theme button sets its class
    // the speeds offered, and one that plays the whole run in about a minute (the first choice)
    const nice = x => { const p = 10 ** Math.floor(Math.log10(x)); return Math.round(x / p * 2) / 2 * p; };
    const fit = end > 0 ? Math.max(1, nice(end / 60)) : 60, speeds = [...new Set([10, 60, 600, 3600, 36000, fit])]
      .sort((a, b) => a - b), step = Math.max(1, Math.round(end / 500)), top = Math.ceil(end / step) * step;
    const bar = document.createElement("div");
    bar.id = "sf-timeline";
    bar.innerHTML = `<button type="button" class="play"></button><input type="range" min="0" max="${top}"
      step="${step}" value="0" aria-label="Time in the log"><span class="when"></span><select aria-label="Speed"
      title="How fast the log plays: 60× is a minute of the run each second">${speeds.map(s => `<option value="${s}"${
      s === fit ? " selected" : ""}>${s.toLocaleString("en")}×${s === fit ? " (all in a minute)" : ""}</option>`)
      .join("")}</select>`;
    document.getElementById("map").after(bar);
    bar.addEventListener("keydown", e => e.stopPropagation());     // the arrow keys move the slider, not the map
    const [button, slider, when, speed] = bar.children;
    let playing = false, held = false, then = 0;
    const play = on => {
      playing = on && end > 0;
      if (playing && Q.at >= end) { Q.at = 0; forget(); }        // at the end: from the start again
      then = performance.now();
      button.textContent = playing ? "❚❚" : "▶";
      button.title = button.ariaLabel = playing ? "Pause" : "Play";
    };
    button.addEventListener("click", () => play(!playing));
    ticks.push(() => {                             // playing: on by the time since the last poll, at the speed
      const now = performance.now();
      if (playing && !held) Q.at = Math.min(end, Q.at + (now - then) / 1000 * +speed.value);
      then = now;
      if (Q.at >= end && playing) play(false);
    });
    // a scrub forward by a small step is news, as playing is (tokens run); a jump, or back, is not
    slider.addEventListener("input", () => {
      const to = +slider.value, by = to - Q.at;
      if (!(by > 0 && by <= Math.max(+speed.value, 2 * step))) forget();
      Q.at = to;
      ask();
    });
    slider.addEventListener("pointerdown", () => { held = true; });
    addEventListener("pointerup", () => { held = false; });
    const show = r => {
      when.textContent = `${r.clock ? r.clock + " · " : ""}${clock(r.at)} in`;
      if (!held && document.activeElement !== slider || playing) slider.value = r.at;
    };
    Q.at = 0;
    play(true);
    return show;
  };
  let replayShow = null;
  drawn.push(snap => {
    if (!snap.replay) return;
    if (!replayShow) replayShow = replayBar(snap.replay.end);
    replayShow(snap.replay);
  });
