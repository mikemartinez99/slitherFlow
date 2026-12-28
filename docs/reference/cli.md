# Commands

```text
slitherflow PROJECT [options] [-- SNAKEMAKE ARGS]
slitherflow SPEC.yaml [options]
slitherflow draft PROJECT [options] [-- SNAKEMAKE ARGS]
slitherflow live SPEC.yaml --log LOG [options]
slitherflow --version
```

What slitherFlow does depends on what you give it. That comes first, before any options:

- **A pipeline's folder** (`PROJECT`): writes a draft spec, draws it, and prints the command that draws it again after you edit it. If the spec is already there, your edits are kept.
- **A map's `.yaml` file** (`SPEC.yaml`): draws it.

`draft` writes the spec without drawing it, and `live` [follows a run](#live-run-map-live).

`slitherflow --help` shows the common options, and `slitherflow PROJECT --help` or `slitherflow SPEC.yaml --help` shows all of them.

If your pipeline's folder has the same name as a command, such as `draft`, write it as `./draft`.

## Getting the rule graph

These work when you give it a folder, with or without `draft`:

| Option | Meaning |
|---|---|
| `PROJECT` | The Snakemake project folder (where you normally run `snakemake`). Its name becomes the map's title. |
| *(default)* | Runs `snakemake --rulegraph --nolock` in `PROJECT`, so it's safe to use while the pipeline is running. |
| `--scan` | Reads the Snakefiles directly instead of running Snakemake, so every optional rule shows up. See [Show every optional step](../guide/drafting.md#show-every-optional-step). |
| `--compare` | With `--scan`: also runs `snakemake --rulegraph` and marks the rules your current config doesn't use as optional. See [Show every optional step](../guide/drafting.md#show-every-optional-step). |
| `--rulegraph FILE.dot` | Uses a saved `snakemake --rulegraph` output instead of running Snakemake. `PROJECT` is then only used for the title. If you don't have the folder, use `slitherflow auto NAME --rulegraph FILE.dot`. |
| `--save-rulegraph FILE.dot` | Keeps a copy of the rule graph that was used, from Snakemake or from `--scan`. |
| `--snakemake PATH` | Uses a specific Snakemake executable (default: `snakemake` on your `PATH`). |
| `-- ARGS…` | Everything after `--` is passed to Snakemake, e.g. `-- --configfile config/test.yaml`. With `--scan`, only together with `--compare`. |

`--scan` and `--rulegraph` can't be used together.

## Output

The middle column says which options work when you give it a folder, a YAML file, or a command.

| Option | Works with | Meaning |
|---|---|---|
| `-o`, `--output` | folder | The map `.svg` (default: `<project>_subway.svg`). The spec is written next to it with a `.yaml` suffix. |
| `-o`, `--output` | `draft` | The spec `.yaml` (default: `<project>_subway.yaml`). |
| `-o`, `--output` | YAML | The map `.svg` (default: next to the spec). |
| `--overwrite-spec` | folder | Replace an existing spec. By default it's kept, so your edits are safe. |
| `--palette NAME` | folder, `draft`, YAML | Line colors: `okabe-ito` (default), `tol-bright`, `tol-vibrant`, `tol-muted`, `ibm` or `tab10`. A new draft gets `palette: NAME`; with a YAML file (or a folder whose spec is kept) it overrides the spec's `palette:` without changing the file. See [Color palettes](spec.md#color-palettes). |
| `--theme THEME` | folder, YAML, `live` | `light` (default), `dark`, or `auto` to follow the viewer's light/dark setting (SVG only: PNG and PDF come out light). Overrides the spec's `theme:` without changing the file. See [Dark mode](../guide/output.md#light-and-dark-themes). |
| `--portrait` | folder, YAML, `live` | Draw the map running down the page instead of across it. Overrides the spec's `orientation:` without changing the file (there's no `--landscape`: to draw a portrait spec across the page, remove its `orientation:`). See [Portrait maps](../guide/output.md#portrait-maps). |
| `--png` | folder, YAML | Also write a PNG at 3× resolution. Needs `rsvg-convert`. |
| `--pdf` | folder, YAML | Also write a vector PDF. Needs `rsvg-convert`. |
| `--html` | folder, YAML | Also write an `.html` page where pointing at a station shows its Snakemake rule. See [Show each step's code](../guide/interactive.md). |
| `--project DIR` | YAML | With `--html`: the Snakemake project to take the rule code from (default: the spec's folder). |
| `--strict` | folder, YAML | Exit with an error if the [overlap check](../guide/layout.md#overlap-check) finds anything. Useful in CI. |

## Live run map (`live`)

`slitherflow live SPEC --log LOG` serves the map on your own computer (at `http://127.0.0.1:8000/`), opens it in your browser and follows a Snakemake run on it. See [Follow a run live](../guide/live.md).

| Option | Meaning |
|---|---|
| `--log LOG` | The run's log: a file, `latest` (the newest `.snakemake/log/*.snakemake.log` in the project), or `ssh://[user@]host[:port]/path` to a log file or a pipeline folder on another computer (`ssh://host/~/path` is under its home folder) |
| `--project DIR` | The Snakemake project to take rule code from (default: the spec's folder) |
| `--scheduler auto\|slurm\|none` | `slurm` tells queued jobs from running ones with `squeue`. `auto` (default) uses it if the log has a `SLURM run ID:` line |
| `--queue-interval SECONDS` | Seconds between `squeue` calls (default: 20; values below 15 are raised to 15) |
| `--palette NAME`, `--theme THEME`, `--portrait` | As [above](#output) |
| `--port N` | The port to use (default: 8000, or any free port if 8000 is taken) |
| `--no-browser` | Don't open a browser; just print the address |

`--log` is required. Press Ctrl-C to stop. `live` only watches the run: it writes no files.

## Older commands

These still work, with the same options, so you don't need to change your scripts:

| Older command | Now |
|---|---|
| `slitherflow auto PROJECT` | `slitherflow PROJECT` |
| `slitherflow render SPEC.yaml` | `slitherflow SPEC.yaml` |

`auto` is still needed with `--rulegraph` if you don't have the pipeline's folder, and `render` if the spec's name doesn't end in `.yaml` or `.yml`.

`slitherflow preview` has been removed. Draw the map again after each edit instead, or [edit it in a notebook](../guide/python.md#editing-in-a-notebook), which shows the map under each cell.
