# Editing the map

Your map is a YAML file, which slitherFlow calls the spec. Change the file, then draw the map again:

```shell
slitherflow my-pipeline_subway.yaml --png --pdf
```

If anything on the map overlaps, or there's a mistake in the YAML, it tells you what and where.

This page covers the changes you're most likely to make, with examples from the miRNA-seq and CUT&RUN maps. The [spec reference](../reference/spec.md) lists everything else.

## Stations

### Rename steps and add tools

Give each station a readable `name`, and a `tool` to show in gray under it:

```yaml
  isomirs:
    name: "Isomir quantification"      # the name shown in the legend
    row: 1
    stations:
      - {name: "Collapse reads", tool: "seqcluster"}
      - {name: "Hairpin alignment", tool: "Bowtie"}
      - {name: "Isomir annotation", tool: "miRtop"}
```

The draft calls its lines `line1`, `line2` and so on. You can rename those too, as `isomirs` is here, if you also change every place that mentions them.

### Show output files

Add `outputs` to draw a file icon next to a station:

```yaml
      - name: "Isomir table"
        tool: "R"
        outputs: [{file: "TSV", label: "Isomir counts"}]
```

If an icon lands in an awkward spot, nudge it with `dx` and `dy`.

### Mark optional steps

Add `optional: true` to a station to give it a dashed circle, or to a line to draw the whole line dashed and say so in the legend.

```yaml
      - {name: "PCA", tool: "R", optional: true}

  fastqc_config:
    name: "FastQC config"
    optional: true
    from: input            # starts from the raw input instead of the trunk
    row: 1.6
    stations: [{name: "Make config", tool: "Python"}]
```

## Lines

<span id="change-colours"></span><!-- keeps older links to this section working -->

### Change colors

The default colors are the [Okabe-Ito palette](../reference/spec.md#color-palettes), which is safe for color-blind readers. To change them all at once, name another palette or list your own colors:

```yaml
palette: tol-bright      # okabe-ito, tol-bright, tol-vibrant, tol-muted, ibm or tab10
```

To try one without editing the file, use `slitherflow my-pipeline_subway.yaml --palette tol-vibrant`.

Here's the CUT&RUN draft in each palette:

=== "okabe-ito"

    ![CUT&RUN draft drawn with the okabe-ito palette](../examples/palettes/okabe-ito.png)

=== "tol-bright"

    ![CUT&RUN draft drawn with the tol-bright palette](../examples/palettes/tol-bright.png)

=== "tol-vibrant"

    ![CUT&RUN draft drawn with the tol-vibrant palette](../examples/palettes/tol-vibrant.png)

=== "tol-muted"

    ![CUT&RUN draft drawn with the tol-muted palette](../examples/palettes/tol-muted.png)

=== "ibm"

    ![CUT&RUN draft drawn with the ibm palette](../examples/palettes/ibm.png)

=== "tab10"

    ![CUT&RUN draft drawn with the tab10 palette](../examples/palettes/tab10.png)

All of these are color-blind safe except `tab10`.

To change one line, set its `color`:

```yaml
  genome:
    name: "Alignment"
    color: "#0072B2"
```

### Branches

A branch splits off partway along another line. It shares that line's color and legend entry, unless you give it its own `name` and `color`.

```yaml
  mature:
    from: {line: genome, station: "miRBase alignment"}
    row: -0.6
    stations: [{name: "Mature stats", tool: "samtools"}]
```

### Connect lines together

A line stops at its last station unless you use `to` to send it somewhere:

- `to: terminus` takes it to the end station.
- `to: {line: peaks, station: "Peak filtering"}` joins it to a station on another line.

If a step partway along a line is also used by another line, connect the two with `feeds`. In the CUT&RUN draft, the filtered alignments also go into the FRiP calculation:

```yaml
    - {name: "Filter alignment", tool: "", rule: filter_alignment, feeds: [{line: line1, station: "Calc frip"}]}
```

### The end station

The `terminus` is the big station at the right-hand end, often a MultiQC report. Add `file` to give it an output icon:

```yaml
terminus: {name: "MultiQC", sublabel: "QC report", row: 1, file: "HTML"}
```

<span id="titles-notes-and-style"></span>

## Title and style

```yaml
title: "GDSC miRNA-seq pipeline"
subtitle: "v1.0  ·  Snakemake"
input: {label: "Input", sublabel: "Single-end", file: "FASTQ"}
footnote: "PCA runs only when there are enough samples."

style: {font: "Helvetica", line_width: 8}
```

To move things around, see [Layout](layout.md). For dark mode, portrait maps and READMEs, see [Output formats](output.md).
