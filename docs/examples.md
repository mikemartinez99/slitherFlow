# Examples

These maps are all in the repository, along with the rule graphs they came from, so you can rebuild them without Snakemake.

## Before and after

Compare the CUT&RUN draft ([`cutrun_draft.yaml`](https://github.com/mikemartinez99/slitherFlow/blob/main/examples/cutrun/cutrun_draft.yaml)) with the finished map ([`cutrun.yaml`](https://github.com/mikemartinez99/slitherFlow/blob/main/examples/cutrun/cutrun.yaml)).

=== "Draft, straight from slitherFlow"

    ![CUT&RUN draft](examples/cutrun/cutrun_draft.png)

=== "After editing"

    ![CUT&RUN finished](examples/cutrun/cutrun.png)

## miRNA-seq

Started from `--scan`, with optional steps dashed. Spec: [`mirnaseq.yaml`](https://github.com/mikemartinez99/slitherFlow/blob/main/examples/mirnaseq/mirnaseq.yaml).

![miRNA-seq finished](examples/mirnaseq/mirnaseq.png)

??? example "The untouched draft"
    Lots of branches, and an end station that isn't MultiQC. Spec: [`mirnaseq_draft.yaml`](https://github.com/mikemartinez99/slitherFlow/blob/main/examples/mirnaseq/mirnaseq_draft.yaml).

    ![miRNA-seq draft](examples/mirnaseq/mirnaseq_draft.png)

## CUT&RUN

The CUT&RUN draft after editing. Spec: [`cutrun.yaml`](https://github.com/mikemartinez99/slitherFlow/blob/main/examples/cutrun/cutrun.yaml).

![CUT&RUN finished](examples/cutrun/cutrun.png)

??? example "The untouched draft"
    What slitherFlow writes by itself, including two `feeds` connectors. Spec: [`cutrun_draft.yaml`](https://github.com/mikemartinez99/slitherFlow/blob/main/examples/cutrun/cutrun_draft.yaml).

    ![CUT&RUN draft](examples/cutrun/cutrun_draft.png)

## Rebuild the examples

From the cloned `slitherFlow` folder (with pixi, put `pixi run` in front of each command):

```shell
slitherflow draft GDSC-CUT-RUN-pipeline --rulegraph examples/cutrun/rulegraph.dot -o examples/cutrun/cutrun_draft.yaml
slitherflow examples/cutrun/cutrun_draft.yaml --png --pdf

slitherflow draft GDSC-miRNAseq-analysis-pipeline --rulegraph examples/mirnaseq/rulegraph.dot -o examples/mirnaseq/mirnaseq_draft.yaml
slitherflow examples/mirnaseq/mirnaseq_draft.yaml --png --pdf
```

The palette pictures in [Change colors](guide/editing.md#change-colors) are the CUT&RUN draft, drawn once per palette:

```shell
for p in okabe-ito tol-bright tol-vibrant tol-muted ibm tab10; do
  slitherflow examples/cutrun/cutrun_draft.yaml -o examples/palettes/$p.svg --palette $p --png
done
```

The [dark mode](guide/output.md#light-and-dark-themes) examples are the finished CUT&RUN map in the other themes:

```shell
slitherflow examples/cutrun/cutrun.yaml -o examples/themes/cutrun_dark.svg --theme dark --png
slitherflow examples/cutrun/cutrun.yaml -o examples/themes/cutrun_auto.svg --theme auto
```

The [portrait](guide/output.md#portrait-maps) example, added by [Tom Willis](https://github.com/twillis209) in [#15](https://github.com/mikemartinez99/slitherFlow/pull/15), is the finished CUT&RUN spec with `orientation: portrait`, without the pinned `x` values and the output nudge (`dy`) it had for landscape:

```shell
slitherflow examples/portrait/cutrun_portrait.yaml --png --pdf
```

The [interactive page](guide/interactive.md) screenshot is the finished miRNA-seq map with only the Trimming station given a `rule:`. Draw its page from a clone of the [GDSC miRNA-seq pipeline](https://github.com/Dartmouth-Data-Analytics-Core/GDSC-miRNAseq-analysis-pipeline), then open it at `examples/interactive/mirnaseq_interactive.html#rule=trimming` and take the screenshot:

```shell
slitherflow examples/interactive/mirnaseq_interactive.yaml --html --project path/to/GDSC-miRNAseq-analysis-pipeline
```

`examples/mirnaseq/rulegraph_scan.dot` is the graph `--scan` found for the miRNA-seq pipeline, which the finished map started from. Pass it to `--rulegraph` the same way to see that draft.

When you use `--rulegraph`, the project name is only used for the map's title.
