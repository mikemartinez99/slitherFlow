# Quick start

<script>
  // These sections moved to another page; forward old links to them.
  if (location.hash === "#show-every-optional-step" || location.hash === "#if-the-scanned-map-is-nearly-empty") location.replace("../guide/drafting/" + location.hash);
</script>

## Draw your first map

Point slitherFlow at the folder you normally run Snakemake from:

```shell
slitherflow auto /path/to/my-pipeline --png
```

That writes three files to your current folder:

| File | What it is |
|---|---|
| `my-pipeline_subway.yaml` | The draft map, which you'll edit |
| `my-pipeline_subway.svg` | The map |
| `my-pipeline_subway.png` | The map as an image |

If your pipeline needs a particular config file or profile to build its graph, put Snakemake's arguments after `--`:

```shell
slitherflow auto /path/to/my-pipeline --png -- --configfile config/test.yaml
```

Then edit the YAML and re-draw it. See [Editing the map](guide/editing.md).

```shell
slitherflow render my-pipeline_subway.yaml --png --pdf
```

To see each change as you make it, open a live preview in your browser instead. It redraws every time you save the YAML:

```shell
slitherflow preview my-pipeline_subway.yaml
```

!!! note "Your edits are safe"
    Running `auto` again won't overwrite your edits. It only writes a new draft if the YAML file doesn't exist yet, or if you pass `--overwrite-spec`.

If some steps are missing because your config switches them off, see [Show every optional step](guide/drafting.md#show-every-optional-step).

## Try it on the bundled example

The repository includes a saved rule graph from the GDSC miRNA-seq pipeline, so you can try slitherFlow without Snakemake or the pipeline itself. Download it and draw the map:

```shell
curl -LO https://raw.githubusercontent.com/mikemartinez99/slitherFlow/main/examples/mirnaseq/rulegraph.dot
slitherflow auto GDSC-miRNAseq-analysis-pipeline --rulegraph rulegraph.dot --png
```

In a clone, skip the download and pass `--rulegraph examples/mirnaseq/rulegraph.dot` from the `slitherFlow` folder.

The result looks like this:

![miRNA-seq draft map](examples/mirnaseq/mirnaseq_draft.png)

It's a reasonable start, but names like "Mirbase padded aln" come straight from the rule names, and there are no tools or output files yet. [Editing the map](guide/editing.md) covers how to fix that.
