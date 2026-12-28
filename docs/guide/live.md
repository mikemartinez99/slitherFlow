# Follow a run live

`slitherflow live` shows a Snakemake run on your map as it happens. Stations fill in as their jobs finish, and a box in the corner counts what's done, running, queued and failed.

[![A bulk RNA-seq run partway through: finished stations are green, running ones glow amber, and the box says how many of the 22 jobs are done](../examples/live/rnaseq_live.png)](../examples/live/rnaseq_live.png)

It only watches. You run Snakemake the way you always do, and you can start or stop slitherFlow at any point without affecting the run.

- [On your own computer](#on-your-own-computer)
- [On an HPC](#on-an-hpc)

*The live run map was contributed by [Tom Willis](https://github.com/twillis209) in [#17](https://github.com/mikemartinez99/slitherFlow/pull/17).*

## On your own computer

**1. Draw a map** of your pipeline, if you don't have one yet:

```shell
cd /path/to/my-pipeline
slitherflow .
```

This writes `my-pipeline_subway.yaml`, named after the folder.

**2. Start your pipeline** as usual.

**3. In a second terminal, follow it** from the same folder:

```shell
slitherflow live my-pipeline_subway.yaml --log latest
```

The page opens in your browser. Press Ctrl-C to stop watching.

`--log latest` follows the newest run in `.snakemake/log`. When you start another run, the page moves on to it once that run lists its jobs. To stay on one run, give its log file instead.

??? info "If the map isn't in the pipeline's folder"
    Add `--project /path/to/my-pipeline`. slitherFlow looks there for the log and for the code behind each station.

## On an HPC

Run slitherFlow on the cluster, next to your pipeline, and open the page in the browser on your own computer.

**1. Install slitherFlow on the cluster.** You only do this once. Activate the environment you run Snakemake from, then:

```shell
pip install git+https://github.com/mikemartinez99/slitherFlow.git
```

??? info "If you can't install into that environment, or you're short of space"
    Put slitherFlow in a folder of its own. It takes about 1 MB, and uses the PyYAML that comes with Snakemake:

    ```shell
    python -m pip install --no-cache-dir --no-deps --target ~/slitherflow git+https://github.com/mikemartinez99/slitherFlow.git
    export PYTHONPATH=~/slitherflow
    ```

    Then write `python -m slitherflow` wherever this page says `slitherflow`. Run the `export` line again each time you log in.

**2. Draw the map** from your pipeline's folder:

```shell
cd /path/to/my-pipeline
slitherflow .
```

**3. Submit your pipeline** as usual, for example with `sbatch job.script.sh`. Wait until the job is running and Snakemake has started its log.

**4. Follow it** from the same folder. Note the name `hostname` prints, because you need it in the next step:

```shell
hostname
slitherflow live my-pipeline_subway.yaml --log latest --port 8765 --no-browser
```

**5. On your own computer, open a tunnel** to that machine in a new terminal:

```shell
ssh -N -L 8765:127.0.0.1:8765 your-username@machine-name
```

Put the name from step 4 in place of `machine-name`. After you log in, nothing more is printed. That's normal, so leave it open.

**6. Open <http://127.0.0.1:8765>** in your browser.

Leave both terminals open while you watch. Closing them doesn't stop your pipeline.

??? info "If the page doesn't open, or looks wrong"
    - **The page doesn't open.** The tunnel has to go to the same machine slitherFlow is running on, so check the name from step 4. If the short name doesn't connect, use the full one, such as `login1.cluster.example.edu`.
    - **The port is different.** If 8765 is taken, slitherFlow picks another and prints it. Use that number in steps 5 and 6.
    - **It shows an old run.** The new one hasn't listed its jobs yet. The page moves on to it by itself when it does.
    - **Waiting jobs show as running.** See [Queued and running jobs on SLURM](#queued-and-running-jobs-on-slurm).

??? info "Who else can see the page"
    The page is only served on the machine slitherFlow runs on. On a shared login node, other people logged in to it could open the page while it's running, and it includes your rules' code. If that matters, follow the run from your own computer instead, as below.

### Without installing anything on the cluster

If slitherFlow is on your own computer, it can read the cluster's log over `ssh`. You need the map and a copy of the pipeline's code on your computer too:

```shell
slitherflow live my-pipeline_subway.yaml --log ssh://cluster/path/to/pipeline --project ~/my-pipeline
```

After the host name comes the path of the pipeline's folder on the cluster, or of one log file. For a folder, it follows the newest run when you start it, so run the command again for the next one. For a path in your home folder there, use `~`, as in `ssh://cluster/~/my-pipeline`. `--project` is the copy on your computer.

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

    If the log lists a group's jobs, they all show as running from when the group is submitted until it ends, because the log doesn't say which one it has got to. For the same reason, Details can't time them one by one.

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

This needs Snakemake 8 or later with its SLURM plugin. If you submit jobs with your own `sbatch` command, as in `--cluster "sbatch ..."` on Snakemake 7, slitherFlow can't match them to the queue. Jobs still waiting then show as running, and each job in a group is counted. `squeue --me` shows what's really running.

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

??? info "If your rules have a `message:`"
    Snakemake then logs the message instead of the job's wildcards, so slitherFlow works them out from the names of the job's missing output files, or from the message if it includes them, as in `{wildcards.sample}`. It can't do that for a rule from a module, or for a job run for another reason, such as changed code, whose message doesn't name the sample. Filter leaves those jobs out.

??? info "If your SLURM log doesn't list wildcards"
    Some SLURM logs only show each job's log folder, such as `slurm_logs/rule_align/A_1/`. slitherFlow then takes the values from the folder's name, where it can't tell how they were joined, so `A_1`, `A` and `1` all match. Jobs inside a job group aren't listed separately in those logs, so the filter can't find them.

## Replay a run

Add `--replay` to play back a run from its log, whether it has finished or not:

```shell
slitherflow live my-pipeline_subway.yaml --log latest --replay
```

A bar under the map lets you play, pause, change the speed and drag to any point. At the starting speed, the whole run takes about a minute.

The log doesn't record the queue, so a replay can't show which jobs were queued, and it has no Details. On a big run, slow it down to see the dots move. Very long logs take a few seconds to load.

## Which Snakemake versions work

Snakemake 7 and later, with or without job groups and `message:` lines. We've tested it on real runs from 7.0 to 9.27.

When a rule has a `message:`, Snakemake logs that instead of the rule's name. slitherFlow works out the rule from your pipeline's code, so `--project` has to be the pipeline's folder, even when you follow a run over `ssh`. If it can't tell, the box says how many jobs it couldn't place.

??? info "Snakemake older than 7.8"
    If two of your rules have exactly the same message, add `--reason` when you start Snakemake. Without it, these versions don't log enough to tell the two apart.

<span id="what-it-cant-show"></span>

## What isn't on the map

- Rules that aren't on your map still count in the totals, and the box says how many jobs they have.
- Rules from a Snakemake `module` show their progress but not their code.
- The map's `footnote` is left off, since you wrote it for the finished figure.
