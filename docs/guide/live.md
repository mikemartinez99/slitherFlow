# Follow a run live

`slitherflow live` shows a Snakemake run on your map as it happens. Stations fill in as their jobs finish, and a box in the corner counts what's done, running, queued and failed.

It only watches. It reads Snakemake's log, and on SLURM it also asks the scheduler about your jobs. It doesn't change your pipeline or install anything on the cluster, and you run Snakemake the way you always do.

## Follow a run on this computer

You need a map first, so [draw one](../quickstart.md) if you haven't. Start your pipeline, then run this in another terminal:

```shell
slitherflow live my-pipeline_subway.yaml --log latest --project ~/my-pipeline
```

- `--log latest` follows the newest log in the pipeline's `.snakemake/log` folder. You can also give it a particular log file.
- `--project` is the pipeline's folder. Without it, slitherFlow uses the folder the YAML file is in.

You can start it partway through a run, and it will catch up. It follows one run at a time, so run the command again for the next one. Press Ctrl-C to stop.

If port 8000 doesn't suit you, choose another with `--port N`. `--no-browser` prints the address without opening it.

## Follow a run on a cluster

If you can `ssh` to the cluster, you can follow a run there from your own computer:

```shell
slitherflow live my-pipeline_subway.yaml --log ssh://cluster/path/to/pipeline
```

After the host name comes the path of the pipeline's folder, or of one log file. For a path in your home folder on the cluster, use `~`, as in `ssh://cluster/~/my-pipeline`.

`cluster` here is a name from your `~/.ssh/config`:

```
Host cluster
    HostName login.cluster.example.edu
    User your-username
```

You can also write the address out in full, as `ssh://user@host:port/path`. You log in once, in the terminal, when it starts. If the connection drops, the box says so, and slitherFlow reconnects and carries on.

??? info "More about the connection"
    slitherFlow uses your own `ssh`, so your keys and settings apply. It opens one shared connection and sends everything through it, which is why you aren't asked for a password or two-factor code each time. If that connection has to be reopened, you may need to log in again in the terminal.

    If your `~/.ssh/config` already shares connections to that host (it sets both `ControlPath` and `ControlMaster`), slitherFlow uses yours.

    On Windows, `ssh` can't share a connection, so every check logs in again. Set up an ssh key or agent first.

    Commands on the cluster run under `sh`, whatever your login shell is.

??? info "If Snakemake itself runs as a cluster job"
    Give `--log` the file that job's output goes to. Those logs repeat every message with a prefix such as `INFO:snakemake.logging:`, and slitherFlow skips the repeats.

## Read the map

| Station | Meaning |
|---|---|
| Empty | Nothing has happened yet |
| Dashed gray ring | Jobs are queued, but none are running (SLURM only) |
| Pulsing amber ring | A job is running. The ring fills as jobs finish |
| Steady amber ring | Some jobs are done, and none are running |
| Green | All its jobs are done |
| Red | A job failed and wasn't retried |
| Faded | Its rule has no jobs in this run |

A faded station usually means its outputs are already up to date. If you expected it to run, check that its `rule:` key matches the rule's name. A job that Snakemake retries doesn't count as a failure.

Point at a station to see its job counts, or click it to keep the panel open. From there, **Show code** shows the rule and **Details** lists its jobs. You can zoom, move around and link to a step as on the [interactive page](interactive.md), and the half-moon button switches between light and dark.

A dot runs along the line each time a job finishes. The dots follow the lines on your map, not Snakemake's own list of which job needs which.

??? info "Big maps"
    A wide map opens zoomed in on the stations with jobs running. Press Fit to see all of it. When the labels are too small to read, slitherFlow enlarges the ones for stations with jobs running, queued or failed, and fades the rest. Point at any other station to enlarge its label.

??? info "Job groups"
    If you use [job groups](https://snakemake.readthedocs.io/en/stable/executing/grouping.html), stations in the same group get the same lettered badge, and pointing at one highlights the others. The box counts each group's cluster jobs.

    slitherFlow learns the groups as the run goes. Snakemake doesn't say how many group jobs there will be, so there's no total. SLURM also shortens long lists of rules, so until a group's jobs finish, a panel may say "and maybe others".

## The buttons in the box

| Button | What it does |
|---|---|
| **Notify** | Sends a browser notification when jobs fail and when the run ends |
| **Follow** | Keeps the running stations in view |
| **Save** | Downloads the page as it is now |
| **Time** | Colors stations by how long their jobs wait in the queue |
| **Tuning** | Suggests how much memory and time to ask for |
| **Filter** | Follows one sample through the map |

The last three have their own sections below.

<span id="watching-from-another-tab"></span>
**Notify** needs your browser's permission the first time. If you said no and changed your mind, allow notifications for the page in the browser's site settings and click it again. The tab's title also shows progress, such as `38% · My pipeline`, with a `✗` if something failed and a `✓` once the run has finished.

<span id="following-the-action"></span>
**Follow** works best if you zoom in until you can read the labels first. It keeps your zoom and turns off when you move the map yourself.

<span id="saving-a-snapshot"></span>
**Save** gives you one HTML file you can keep or send to someone. It opens without slitherFlow, but it won't update, and it has no Details.

## Queued and running jobs on SLURM

<span id="slurm-queued-and-running"></span>
Snakemake's log says which jobs were submitted, but not which have started, so slitherFlow asks `squeue`. It does this by itself when the log shows a SLURM run. To go easy on the scheduler, it asks once every 20 seconds. You can change that with `--queue-interval SECONDS`, but not to less than 15.

If `squeue` can't be run, the box says so and counts submitted jobs instead. `--scheduler none` turns it off, and `--scheduler slurm` turns it on even if the log doesn't mention SLURM. Other schedulers aren't supported, so with those you'll see submitted jobs too.

A job group is one SLURM job, so it counts once.

## Job details

**Details** lists a station's jobs: the cores, memory and time they asked for, how long they've been running, and why any are still waiting. Once enough jobs have finished, it also estimates when the station will be done. The box does the same for the whole run after five jobs.

On SLURM, it also shows the memory and CPU time jobs really used, and how each one ended, such as `TIMEOUT` or `OUT_OF_MEMORY`. Amber marks a job that used more than 90% of its memory or time.

<span id="benchmark-files-runs-without-slurm"></span>
Without SLURM, you get run times from the log. For memory and CPU time as well, give the rule a [`benchmark:`](https://snakemake.readthedocs.io/en/stable/snakefiles/rules.html#benchmark-rules) file, and slitherFlow reads it.

??? info "What this asks of the scheduler"
    Opening Details runs `sacct`, and `sstat` for running jobs. That only happens while Details is open, at most once a minute, and for up to 200 of that station's jobs. `sstat` has to ask each job's compute node, so it's only used for the 50 running jobs nearest their time limit.

    If a station has thousands of jobs, the 200 most worth checking come first, and **Show more** loads the rest. A job group's figures are for the whole group, and appear under each of its rules.

### Why did a job fail?

Press **Log** on a failed job's row in Details to see the last 80 lines of its log. That's the SLURM log, or for a job on this computer, the rule's `log:` file.

## Where is the time going?

When jobs are queued on SLURM, the box says why, for example `42 queued: 30 Priority, 12 Resources`. `Priority` means other jobs are ahead of yours, and `Resources` means the cluster has no room yet.

The **Time** button colors each station by how much of a typical job's time goes on waiting. The further the color is from the background, the longer the wait compared with the run. Details gives the actual times, typical and longest.

slitherFlow can only time jobs submitted while it's watching, so stations with none stay plain. The times are good to about one check of the queue. None of this asks anything extra of the scheduler.

## Tuning the resources you ask for

**Tuning** compares what each rule's jobs asked for with what they used, and suggests new settings: three times the peak memory, and twice the longest run time. It marks memory requests that are more than 5 times the peak, or less than 1.5 times.

**Copy as YAML** gives you the suggestions ready to paste into a [Snakemake profile](https://snakemake.readthedocs.io/en/stable/executing/cli.html#profiles):

```yaml
set-resources:
  align:
    mem_mb: 10240
    runtime: 180
```

Treat them as a starting point. They're based on the jobs that have finished so far, and a rule whose inputs vary a lot in size may need more.

??? info "Where the numbers come from"
    On SLURM, one `sacct` lookup covers up to 30 of each rule's latest finished jobs, and 2,000 jobs in all. The report shows how many jobs each row is based on, and is kept for 5 minutes. Job groups are left out, because their figures cover several rules.

    Without SLURM, run times come from the log, and memory from up to 400 `benchmark:` files.

## Follow one sample

Click **Filter** and type a sample's name, or any other wildcard value. Each station then counts only that sample's jobs, and stations with none are faded. **Clear** goes back to the whole run.

Values have to match in full, so `A` finds `sample=A` but not `sample=A_1`. Snakemake doesn't say in advance how many jobs each sample has, so until the run ends you'll see "at least" next to the totals.

??? info "If your SLURM log doesn't list wildcards"
    Some SLURM logs only show each job's log folder, such as `slurm_logs/rule_align/A_1/`. slitherFlow then takes the values from the folder's name, where it can't tell how they were joined, so `A_1`, `A` and `1` all match. Jobs inside a job group aren't listed separately in those logs, so the filter can't find them.

## Replay a run

Add `--replay` to play back a run from its log, whether it has finished or not:

```shell
slitherflow live my-pipeline_subway.yaml --log latest --replay
```

A bar under the map lets you play, pause, change the speed and drag to any point. At the starting speed, the whole run takes about a minute.

The log doesn't record the queue, so a replay can't show which jobs were queued, and it has no Details. On a big run, slow it down to see the dots move. Very long logs take a few seconds to load.

<span id="what-it-cant-show"></span>

## What isn't on the map

- Rules that aren't on your map still count in the totals, and the box says how many jobs they have.
- Rules from a Snakemake `module` show their progress but not their code.
- The map's `footnote` is left off, since you wrote it for the finished figure.

The live run map was contributed by [Tom Willis](https://github.com/twillis209) in [#17](https://github.com/mikemartinez99/slitherFlow/pull/17).
