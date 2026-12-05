# Drafting the map

`slitherflow auto` (or `draft`) writes the first version of your map. This page covers where the rule graph comes from, and how slitherFlow turns it into a map.

## Where the rule graph comes from

| Mode | How | Shows |
|---|---|---|
| Default | Runs `snakemake --rulegraph` in the project | The rules your current config runs |
| `--scan` | Reads every `Snakefile` and `.smk` file | Every rule, whatever the config |
| `--scan --compare` | Both of the above | Every rule, with the ones your config skips marked optional |
| `--rulegraph FILE.dot` | Reads a graph you saved | Whatever is in the file; no Snakemake needed |

Put Snakemake's own arguments after `--`, for example `-- --configfile config/test.yaml`.

## Show every optional step

Snakemake's rule graph only includes the rules your current config uses. If rRNA removal is switched off, for example, the rRNA step won't be on the map. To draw every rule no matter how the pipeline is configured, use `--scan`:

```shell
slitherflow auto /path/to/my-pipeline --png --scan
```

Instead of running Snakemake, this reads every `Snakefile` and `.smk` file in the project (hidden and `test`/`tests` folders are skipped). It works out which rules connect by matching each rule's inputs against other rules' outputs, the same way Snakemake does. It follows variables, `expand()`, f-strings, helper functions, input functions, `rules.X.output` and `rules.X.input`, and anything that depends on the config is treated like a wildcard. Only rules that lead to `rule all` are kept, so helper rules for building references don't clutter the map.

A scanned map shows every path the pipeline can take, so it's usually busier than the default one. Rules defined inside an `if` block, or in a file that's only included inside one (`if config["dedup"]: include: "rules/dedup.smk"`), are marked [`optional: true`](editing.md#mark-optional-steps) and drawn dashed. A rule defined on both sides of an `if`/`else` exists either way, so it isn't marked. Rules that are always defined but only asked for under some settings can't be spotted from the files alone, for example `expand(...) if config["validate"] else []` in `rule all`, or an input function that adds a file for one backend. To catch those, add `--compare`:

```shell
slitherflow auto /path/to/my-pipeline --png --scan --compare -- --configfile config/config.yaml
```

This also runs `snakemake --rulegraph` (with any Snakemake arguments after `--`) and marks every rule your current config doesn't use as optional. It needs Snakemake and a config that resolves, like the default mode.

!!! warning "Best effort"
    Paths built from the sample sheet at run time, or rules imported with `use rule ... from`, can't always be followed. If a connection is missing, compare with `snakemake --rulegraph`, or add it yourself with [`feeds`](editing.md#connect-lines-together).

### If the scanned map is nearly empty

`--scan` only keeps rules that lead to `rule all`. If `rule all` builds its list of targets in a way the scan can't follow, such as a function imported from another module (`input: final_targets(config)`), most or all of the pipeline drops out. slitherFlow warns you when that happens:

- **"none of the N rules found lead to `rule all`, so there is nothing to draw"**: nothing connects to `rule all` at all. The draft then stops with "the rule graph has no source rule".
- **"only K of the N rules found lead to `rule all`"**: on a pipeline with 8 or more rules, fewer than a quarter of them made it onto the map.

Either way, compare with the default mode (`slitherflow auto /path/to/my-pipeline`), which asks Snakemake for the rule graph and so sees the real targets. If Snakemake can't run there, save its graph somewhere it can (`snakemake --rulegraph > rulegraph.dot`) and pass it with `--rulegraph rulegraph.dot`.


## How the draft is built


slitherFlow only looks at the shape of the rule graph. It never guesses from rule names, so it works the same way on any pipeline.

| Part of the map | How it's chosen |
|---|---|
| **Trunk** | The steps every run goes through, drawn as pill-shaped stations across several lines. It follows the longest chain from the input, and stops where the pipeline splits three or more ways. |
| **Lines** | Each branch after the trunk becomes its own line, alternating above and below. |
| **Side lines** | Steps that start from the raw input, or leave the trunk early, become side lines. They're drawn solid, with a commented-out `# optional: true` you can switch on if they only run for some configs. |
| **Optional steps** | Only marked when the scan can tell. With `--scan`, a rule defined inside an `if` block, or in a file that's only included inside one, is drawn dashed. A plain `snakemake --rulegraph` only lists rules your config runs, so nothing in it is marked optional. Add `--compare` to `--scan` to also dash the rules your current config doesn't run. |
| **Branches** | Steps that split off partway along a line are drawn as branches. Branches leaving the same station go to the same side, so the station's label stays readable. |
| **Extra connections** | Any link in the rule graph that isn't already part of a line is drawn as a `feeds` connector. The exception is inputs to the end station, since drawing every QC file going into MultiQC would clutter the map. |
| **Loops** | A rule can feed itself, or an earlier rule, for another wildcard value (a warm start, or a child scenario built from its parent). Snakemake's rule graph then has a loop, which can't be drawn left to right, so the draft leaves out each connection that loops back and lists it in a comment at the end of the spec. |
| **Colours** | Lines take the [Okabe-Ito palette](../reference/spec.md#colour-palettes) in order. The draft writes `palette: okabe-ito` near the top, so you can recolour the whole map in one place; `--palette NAME` picks a different one when drafting. |
| **End station** | The final rule that collects from the most other rules. If no final rule merges branches, the map has no end station, and each line just stops. |

This works the same whether the graph came from Snakemake or from `--scan`.

!!! info "Rule `all` is always skipped"
    If your pipeline runs MultiQC inside rule `all` (as the miRNA-seq pipeline does), MultiQC won't be in the rule graph and won't be on the draft map. You can add it back as the [terminus](editing.md#the-end-station) yourself.
