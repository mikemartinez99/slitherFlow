# Follow a run live

`slitherflow live` draws your map in the browser and follows a Snakemake run on it as it happens. Each station shows how far its rule has got, the lines light up as work moves along them, and a dot runs from station to station each time a job finishes. A box shows jobs done, queued and running, any failures, and how long the run has taken. Everything the [`--html` page](interactive.md) does (zoom, links to a step, the `?` help) still works, except that pointing at a station shows its rule's jobs rather than its code: how many are done, running, queued, still to come and failed. Click the station to keep its panel open, then **Show code** to see the rule. The spec's `footnote:` is left off, as it was written for the static map.

If your run uses [job groups](https://snakemake.readthedocs.io/en/stable/executing/grouping.html), the map learns them as the run goes: the stations of a group get the same lettered badge, pointing at one lights up the rest, and the box counts each group's cluster jobs (finished, running, queued, failed). Without `squeue`, a group job counts as finished once the log shows its jobs finishing. Snakemake doesn't say how many group jobs a run will have, so there is no total. SLURM cuts a long list of a group's rules short; the map fills in the rest as the group's jobs finish, and until then a panel says "and maybe others".

| Station | Meaning |
|---|---|
| Empty | Nothing has happened yet |
| Dashed grey ring | Jobs are queued, none running (SLURM only) |
| Pulsing amber ring, with a glow that swells and fades | A job is running. The ring fills as jobs finish |
| Steady amber ring | Some jobs are done and none is running |
| Green | All its jobs are done |
| Faded | Its rule has no jobs in this run: its outputs are up to date, or the map names a rule the run doesn't have (check the station's `rule:` key) |
| Red | A job failed and wasn't retried |

A map much wider than the window opens as tall as the window, so its labels can be read, across the stations with jobs running; drag sideways for the rest, or press Fit for the whole map. You can drag a little past the right-hand end, to bring stations out from under the box.

On a big map shown whole, the labels can be too small to read. The labels of stations with jobs running, queued or failed are then enlarged and the rest fade; point at any station to enlarge its label, or zoom in to read them all. Where two enlarged labels would overlap, the more urgent one (failed, then running, then queued) is enlarged. If your system asks for reduced motion, nothing pulses.

The page opens in light or dark to match your system, unless the spec has a `theme:` or you pass `--theme light` or `--theme dark`. The half-moon button beside `?` switches between the two; the choice lasts for that browser tab.

You need a spec first, as for any map (see the [quick start](../quickstart.md)), and a Snakemake run to follow: start it, then start `live` on its log. `live` only watches: it never changes your pipeline, installs anything on the cluster, or needs a flag added to your Snakemake command.

## Follow a run on this computer

```shell
slitherflow live my-pipeline_subway.yaml --log latest --project ~/my-pipeline
```

`--log` takes a log file, or `latest`, the newest `.snakemake/log/*.snakemake.log` in the project. `--project` is your copy of the pipeline, used for the rule code on the page; it defaults to the spec's folder. You can start `live` while the run is under way: it reads the log so far and then follows it. To follow another run, start the command again.

Press Ctrl-C to stop. `--port N` and `--no-browser` work as for `preview`.

## Follow a run on a cluster

```shell
slitherflow live my-pipeline_subway.yaml --log ssh://cluster/path/to/pipeline
```

After `ssh://[user@]host[:port]/` comes the path of a log file, or of a pipeline folder (its newest log is used). A path under your home folder on the cluster starts with `~`: `ssh://cluster/~/my-pipeline`.

slitherFlow uses your own `ssh`, so your keys, agent and `~/.ssh/config` apply. Give the cluster a `Host` entry so the short name works:

```
Host cluster
    HostName login.cluster.example.edu
    User your-username
```

You log in once, at startup, in the terminal. slitherFlow opens one shared connection and sends everything through it (reading the log, asking the scheduler), so a password or two-factor prompt does not come back on every check. If your `~/.ssh/config` sets both `ControlPath` (to anything but `none`) and `ControlMaster` (to anything but `no`) for the host, slitherFlow uses your shared connection instead of opening its own; with only one of the two set, it opens its own. On Windows, whose ssh cannot share a connection, each command logs in on its own (reading the log, then each scheduler check), so set up an ssh key or agent first to avoid being asked every time.

If the connection drops, the box says so and slitherFlow reconnects and carries on from where it was. If the shared connection itself had to be reopened, you may be asked to log in again in the terminal; the box keeps its warning until the connection is back. Commands on the cluster run under `sh`, so any login shell (bash, zsh, tcsh, fish) works.

## SLURM: queued and running

On SLURM, the log doesn't say which jobs are waiting and which are running, so slitherFlow asks `squeue` for the run's jobs (run where the log is: on the cluster, over SSH). Queued jobs show as a dashed ring and "queued" in the box. With the default `--scheduler auto` this happens when the log has a `SLURM run ID:` line. The box's queued and running counts are SLURM jobs, so a job group counts once. Use `--scheduler slurm` to insist on it, or `--scheduler none` to turn it off. If `squeue` can't be run, slitherFlow says so in the box and carries on without it. Without `squeue`, the box shows how many jobs have been submitted and haven't finished yet (again, a job group counts once), and a station's ring only pulses for a job the log names as started.

To go easy on the scheduler it asks once every 20 seconds. Change that with `--queue-interval SECONDS`; values below 15 are raised to 15.

## Job details

Click a station to keep its panel open, then **Details** for its jobs: what they asked for (cores, memory, time limit), how long they are taking, what is still waiting and why, and roughly when the station will be done. The status box shows roughly how long the whole run has left, once five jobs have finished.

What is shown at once costs nothing extra: it comes from the log and from the `squeue` call already made. On SLURM, opening **Details** also asks `sacct` (and `sstat`, for running jobs) what the station's jobs used: peak memory and CPU time, and how each finished (for example `TIMEOUT` or `OUT_OF_MEMORY`, so a failed attempt shows why). That happens only while a Details section is open, at most once a minute, and only for that station's 200 jobs most worth checking (running jobs nearest a limit, then the latest to finish); `sstat`, which asks each job's compute node, only for the 50 running jobs nearest their time limit. A station with thousands of jobs lists the most telling 200 first; **Show more** loads the rest, 200 at a time. Amber marks a job that has used more than 90% of its memory or time.

A group job runs several rules as one SLURM job, so its figures are the whole group's: it appears under each of its rules, labelled with its group. Without SLURM, Details shows the times from the log, and, for a rule that has a `benchmark:` file, what its jobs used (see below).

### Benchmark files (runs without SLURM)

If a rule has a [`benchmark:`](https://snakemake.readthedocs.io/en/stable/snakefiles/rules.html#benchmark-rules) file, Snakemake names it in the log, and on a run without SLURM **Details** reads those files to show each finished job's run time, peak memory (`max_rss`) and CPU time. They are read when Details opens (and once a minute while it stays open), for the rule's 200 latest finished jobs, in one command where the log is. A rule without benchmark files shows the times from the log only.

### Why did a job fail?

A failed job's row in **Details** has a **Log** button. It shows the end of that job's log (the last 80 lines, 16 KB at most) under the table; press it again to hide it. The log is the one the run's log named for the job: the SLURM log from its submission line, or, for a job run on this computer, the rule's `log:` file. A relative path is taken from the pipeline's folder (the one holding the log's `.snakemake` folder). The file is read with one `tail` where the log is (on the cluster, over the shared SSH connection), only when you press the button.

## Where is the time going?

On SLURM, when jobs are queued the box adds a line summing up why, from the reasons `squeue` gives (most common first), for example `42 queued: 30 Priority, 12 Resources`. `Priority` means other jobs are ahead in line; `Resources` means the cluster has no room for the job yet.

slitherFlow also times how long each SLURM job waited in the queue: from when its submission line appeared in the log to when `squeue` first reported it running (it subtracts the run time `squeue` reports, so the figure is good to about one queue check). It only times jobs submitted while it is watching: jobs already in the log when it started count as unknown, not as short waits. A station's **Details** shows a **Waited** line (typical and longest wait), and the **Time** button at the foot of the box recolours the stations by the share of a typical job's time spent waiting, wait ÷ (wait + run): in five steps of one blue, from close to the map's background for mostly running to far from it for mostly waiting (on a light map, pale to deep; on a dark one, dim to bright). A small legend shows while it is on; stations with no timed jobs are left plain. A group job's wait counts for each of its rules.

None of this costs the scheduler anything: it comes from the `squeue` call already made every `--queue-interval` seconds.

## Tuning the resources you ask for

The **Tuning** button at the foot of the box opens a report with one row per rule that has finished jobs: how many finished, what they asked for (cores, memory, time limit), their peak memory, typical and longest run time, CPU use (CPU time ÷ (run time × cores)), typical wait in the queue, and a suggestion: memory 3× the peak and a time limit 2× the longest job, rounded up. A memory request more than 5× the peak, or under 1.5× it, is marked. **Copy as YAML** copies the suggestions as a block for a [Snakemake profile](https://snakemake.readthedocs.io/en/stable/executing/cli.html#profiles):

```yaml
set-resources:
  align:
    mem_mb: 10240
    runtime: 180
```

Read the suggestions as a starting point: they come from a sample, and a rule whose inputs vary in size may need more.

The report is made only when you open it. On SLURM it asks `sacct` about the last try of each rule's 30 latest finished jobs (fewer each when there are many rules: 2,000 jobs at most in all, asked 200 at a time), and the report says how many jobs each row is from. It is kept for 5 minutes, and if several pages ask at once they share one lookup. Group jobs are left out, as their figures are the whole group's. Without SLURM, the run times come from the log, and memory from the rules' benchmark files (up to 400, read in one command) where there are any.

## Following a controller job's log

If you run Snakemake itself as a cluster job, give `--log` the console log of that job (the file its output goes to) instead of Snakemake's own. These repeat every message with a prefix such as `INFO:snakemake.logging:`; slitherFlow ignores the repeats, so both kinds of log work.

## What it can't show

- **Real dependencies.** Dots follow the lines drawn on your map, not Snakemake's job graph.
- **Code for rules from modules.** A rule that comes from a `module` has no code on the page. Its station still shows progress, and pointing at it shows its job counts, as long as the station's name or its `rule:` key matches the rule.
- **Jobs of rules that aren't on the map.** They count in the totals, and the box says how many there are, but nothing is drawn for them.
- **Schedulers other than SLURM.** Without one, the box counts submitted jobs, not queued and running ones.
- **A second run.** Start the command again for a new run.

A job that Snakemake retries (`--retries`) isn't a failure: its station stays amber and the box counts it as retried.

When the run ends, the box says whether it finished, failed, or was stopped (Ctrl-C or a kill of Snakemake).

<!-- A screenshot of a live map could go here. -->
