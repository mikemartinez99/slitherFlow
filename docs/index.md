# slitherFlow <img src="logo/slitherflow_hex.png" alt="slitherFlow logo" align="right" width="140"/>

**Subway maps for Snakemake pipelines.**

slitherFlow draws a Snakemake pipeline as a subway map, like the nf-core pipeline diagrams. It reads your pipeline's rule graph and writes a first draft of the map as a YAML file. You edit that file, to rename steps, move lines or add output files, and draw the map again until it looks right.

[![Subway map of the GDSC miRNA-seq pipeline: isomiR, alignment, QC, UMI and spike-in lines run from the input FASTQ to a MultiQC report](examples/mirnaseq/mirnaseq.png)](examples/mirnaseq/mirnaseq.png)

*The [GDSC miRNA-seq pipeline](https://github.com/Dartmouth-Data-Analytics-Core/GDSC-miRNAseq-analysis-pipeline), drawn with slitherFlow. Click to enlarge.*

## Try it

```shell
pixi global install -c conda-forge -c bioconda --git https://github.com/mikemartinez99/slitherFlow.git --expose slitherflow
slitherflow /path/to/my-pipeline --png       # draft a map
slitherflow my-pipeline_subway.yaml --png    # draw it again after editing the YAML
```

If you don't use pixi, you can [install with pip](installation.md#with-pip). The [quick start](quickstart.md) goes through these steps, and has an example to try if you don't have a pipeline to hand.

## What you can do with it

- [Edit the draft](guide/editing.md): rename steps, add tools and output files, change colors, connect lines.
- [Include optional steps](guide/drafting.md#show-every-optional-step) that your config switches off.
- [Save it](guide/output.md) as SVG, PNG or PDF, in light or dark, across the page or down it.
- [Make a web page](guide/interactive.md) that shows the Snakemake rule behind each station.
- [Watch a run](guide/live.md) on the map while it happens, on your computer or an HPC. New in 1.4, contributed by [Tom Willis](https://github.com/twillis209) in [#17](https://github.com/mikemartinez99/slitherFlow/pull/17).
- [Work in a notebook](guide/python.md), where maps show up under the cell.

Every command, option and YAML key is listed under [Commands](reference/cli.md) and [Spec reference](reference/spec.md).
