# Quick start

<script>
  // These sections moved to another page; forward old links to them.
  if (location.hash === "#show-every-optional-step" || location.hash === "#if-the-scanned-map-is-nearly-empty") location.replace("../guide/drafting/" + location.hash);
</script>

## Draw your first map

Give slitherFlow the folder you normally run Snakemake from:

```shell
slitherflow /path/to/my-pipeline --png
```

It writes three files to the folder you're in:

| File | What it is |
|---|---|
| `my-pipeline_subway.yaml` | The map as text, for you to edit |
| `my-pipeline_subway.svg` | The map, as an SVG |
| `my-pipeline_subway.png` | The map, as a PNG |

If Snakemake needs a config file or profile to run your pipeline, add those arguments after `--`:

```shell
slitherflow /path/to/my-pipeline --png -- --configfile config/test.yaml
```

Now open the YAML file and change something, such as a station's `name`. Then give slitherFlow the file to draw the map again:

```shell
slitherflow my-pipeline_subway.yaml --png --pdf
```

[Editing the map](guide/editing.md) shows what else you can change. If steps are missing because your config switches them off, see [Show every optional step](guide/drafting.md#show-every-optional-step).

!!! note
    Giving slitherFlow the folder again keeps your edits. To throw them away and start from a new draft, add `--overwrite-spec`.

If you've used slitherFlow before, `slitherflow auto` and `slitherflow render` [still work](reference/cli.md#older-commands).

<span id="try-it-on-the-bundled-example"></span>

## Try it without a pipeline

You can draw a map from a saved rule graph, without Snakemake or the pipeline itself. This one is from the GDSC miRNA-seq pipeline:

```shell
curl -LO https://raw.githubusercontent.com/mikemartinez99/slitherFlow/main/examples/mirnaseq/rulegraph.dot
slitherflow auto GDSC-miRNAseq-analysis-pipeline --rulegraph rulegraph.dot --png
```

There's no pipeline folder here, only a name for the map's title, so the command needs the word `auto`.

You should get this:

![miRNA-seq draft map](examples/mirnaseq/mirnaseq_draft.png)

It's a start, but names like "Mirbase padded aln" come straight from the rule names, and there are no tools or output files yet. You add those by [editing the map](guide/editing.md).
