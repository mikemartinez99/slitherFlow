const sfCounts = (c, started) => {
  if (!started) return "Waiting for the run…";
  if (!c || !c.total) return "No jobs in this run";
  const rest = Math.max(0, c.total - c.done - c.running - c.queued - c.failed);
  const bits = [`${c.done} of ${c.more ? "at least " : ""}${c.total} done`];     // more: a checkpoint is adding jobs
  if (c.running) bits.push(`${c.running} running`);
  if (c.queued) bits.push(`${c.queued} queued`);
  if (rest) bits.push(`${rest} to come`);
  if (c.failed) bits.push(`<span class="failed">${c.failed} failed</span>`);
  if (c.retried) bits.push(`${c.retried} retried`);
  return bits.join(" · ");
};
