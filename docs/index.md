# slitherFlow <img src="logo/slitherflow_hex.png" alt="slitherFlow logo" align="right" width="140"/>

**Subway maps for Snakemake pipelines.**

slitherFlow turns a Snakemake pipeline into a subway-map figure, in the style of the nf-core pipeline diagrams. It reads your pipeline's rule graph, writes a first draft of the map as a YAML file, and draws it as an SVG (plus PNG or PDF if you want them). You then edit the YAML until the map is to your liking.

[![Subway map of the GDSC miRNA-seq pipeline: isomiR, alignment, QC, UMI and spike-in lines run from the input FASTQ to a MultiQC report](examples/mirnaseq/mirnaseq.png)](examples/mirnaseq/mirnaseq.png)

*The [GDSC miRNA-seq pipeline](https://github.com/Dartmouth-Data-Analytics-Core/GDSC-miRNAseq-analysis-pipeline), drawn with slitherFlow. Click to enlarge.*

## What slitherFlow does

<div class="grid cards" markdown>

- **Drafts the map for you**

    ---

    From your pipeline's rule graph, with no setup.

- **Shows every optional step**

    ---

    With [`--scan`](guide/drafting.md#show-every-optional-step) or whatever your pipeline config passes.

- **Keeps maps as plain YAML**

    ---

    So the map is fully flexible and [customizable](guide/editing.md).

- **Writes SVG, PNG, and PDF**

    ---

    With fully editable vector text.

- **Draws light or dark maps**

    ---

    Or an SVG that [follows the viewer's setting](guide/output.md#light-and-dark-themes), for READMEs and websites.

- **Previews as you edit**

    ---

    A [live view](guide/editing.md#edit-with-a-live-preview) in your browser that redraws every time you save the YAML.

- **Shows the code behind each step**

    ---

    An [interactive page](guide/interactive.md) where pointing at a station shows its Snakemake rule.

- **Works from Python**

    ---

    [Draw maps in a notebook](guide/python.md) and see them inline.

</div>

## In four commands

```shell
pixi global install -c conda-forge -c bioconda --git https://github.com/mikemartinez99/slitherFlow.git --expose slitherflow
slitherflow auto /path/to/my-pipeline --png        # draft a map
slitherflow preview my-pipeline_subway.yaml        # edit the YAML with a live view in your browser
slitherflow render my-pipeline_subway.yaml --png   # draw the final map
```

No pixi? See [Installation](installation.md) for installing with pip.

## Where to next

<div class="grid cards" markdown>

- **[Get started](installation.md)**: install slitherFlow and draw your first map.
- **[Drafting the map](guide/drafting.md)**: where the rule graph comes from, `--scan`, and how the draft is built.
- **[Editing the map](guide/editing.md)**: rename steps, add tools and outputs, connect lines, change colours.
- **[Output formats](guide/output.md)**: PNG and PDF, dark mode, portrait maps, maps in a README.
- **[Interactive page](guide/interactive.md)**: a page where pointing at a station shows its Snakemake rule.
- **[Follow a run live](guide/live.md)**: watch a running Snakemake pipeline, on this computer or a cluster, on its map.
- **[Reference](reference/cli.md)**: every command, option and YAML key.

</div>
