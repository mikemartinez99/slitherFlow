# Drafting the map

slitherFlow drafts a map from your pipeline's rule graph: the list of rules, and which ones feed which. This page covers where that graph comes from and what the draft does with it.

## Where the rule graph comes from

Normally slitherFlow asks Snakemake, by running `snakemake --rulegraph` in your pipeline's folder. You can also get it in other ways:

| Option | Where it looks | What you get |
|---|---|---|
| (none) | Asks Snakemake | The rules your current config runs |
| `--scan` | Reads your `Snakefile` and `.smk` files | Every rule, whatever the config |
| `--scan --compare` | Both | Every rule, with the ones your config skips marked optional |
| `--rulegraph FILE.dot` | A graph you saved earlier | Whatever is in the file |

Anything after `--` goes to Snakemake, for example `-- --configfile config/test.yaml`.

## Show every optional step

Snakemake only reports the rules your current config uses. If rRNA removal is switched off, there's no rRNA step on the map. Use `--scan` to include it:

```shell
slitherflow /path/to/my-pipeline --png --scan
```

This reads the pipeline's files instead of running Snakemake, and connects rules by matching their inputs and outputs. The map is usually busier, since it shows every path the pipeline can take. Rules that don't lead to `rule all`, such as ones that build references, are left out.

Rules inside an `if` block are drawn dashed, as [optional steps](editing.md#mark-optional-steps). Some optional rules can't be spotted by reading the files, because they're always defined but only used with certain settings. To find those too, add `--compare`, which also asks Snakemake and marks every rule your current config doesn't use:

```shell
slitherflow /path/to/my-pipeline --png --scan --compare -- --configfile config/config.yaml
```

??? info "What `--scan` can and can't follow"
    It follows variables, `expand()`, f-strings, helper functions, input functions, `rules.X.output` and `rules.X.input`. Anything that depends on the config is treated like a wildcard. Hidden folders and folders called `test` or `tests` are skipped.

    It can't always follow paths built from a sample sheet at run time, or rules imported with `use rule ... from`. If a connection is missing, add it to the map yourself with [`feeds`](editing.md#connect-lines-together).

    A rule counts as optional if it's inside an `if` block, or in a file that's only included inside one (`if config["dedup"]: include: "rules/dedup.smk"`). A rule defined in both the `if` and the `else` is there either way, so it isn't optional. These need `--compare`: a rule that `rule all` asks for with `expand(...) if config["validate"] else []`, or one that an input function only adds for some settings.

### If the scanned map is nearly empty

`--scan` works back from `rule all`. If it can't tell what `rule all` asks for, for example because the list comes from a function in another module (`input: final_targets(config)`), most of the pipeline drops out. You'll see one of these warnings:

- `none of the N rules found lead to rule all, so there is nothing to draw`
- `only K of the N rules found lead to rule all` (when fewer than a quarter do, in a pipeline of 8 or more rules)

Try it without `--scan`, so that Snakemake works out the targets. If Snakemake can't run on that computer, run `snakemake --rulegraph > rulegraph.dot` where it can, and use that file with `--rulegraph rulegraph.dot`.

## How the draft is built

The draft depends only on how the rules connect, never on what they're called, so it works for any kind of pipeline.

It starts with the **trunk**: the longest chain of steps from the input, up to where the pipeline splits three or more ways. Trunk stations are drawn as pills across several lines. After the trunk, each path becomes its own **line**, alternating above and below. A step that splits off partway along a line becomes a **branch** of it, and steps that start from the raw input or leave the trunk early become side lines.

The **end station** is the final rule that collects from the most others, such as MultiQC. If nothing brings the lines back together, there isn't one, and each line just stops.

Connections that don't fit on a line are drawn as thin [`feeds`](editing.md#connect-lines-together) connectors. Two kinds are left out:

- extra inputs to the end station, because every QC file going into MultiQC would bury the map
- loops, where a rule feeds itself or an earlier rule for another wildcard value. These can't be drawn left to right, so the draft lists them in a comment at the end of the YAML file

Side lines are drawn solid, with `# optional: true` ready to uncomment if those steps only run for some configs. Only `--scan` marks steps as optional for you.

!!! info "Rule `all` is never on the map"
    If your pipeline runs MultiQC inside `rule all`, as the miRNA-seq pipeline does, the draft won't show it. Add it back as the [end station](editing.md#the-end-station).
