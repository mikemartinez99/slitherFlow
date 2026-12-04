# Customizing your map

To customize the map, edit the YAML file and re-render it:

```shell
slitherflow render my-pipeline_subway.yaml --png --pdf
```

The examples below take pieces of the miRNA-seq draft and improve them. For every option, see the [spec reference](../reference/spec.md).

!!! tip "Edit with a live preview"
    Instead of re-rendering after every change, open a live view of the map:

    ```shell
    slitherflow preview my-pipeline_subway.yaml
    ```

    It opens in your browser and redraws every time you save the YAML. It lists any overlaps, or the error in the spec if there is one. Point at the map to read off the `x` and `row` there, and click to copy `x: <number>`, ready to paste into a station. Press Ctrl-C in the terminal to stop it.

## Rename steps and add tools

Every station has a `name` and a `tool`. The tool is shown in smaller grey text under the name.

```yaml
  isomirs:
    name: "Isomir quantification"      # the name shown in the legend
    row: 1
    stations:
      - {name: "Collapse reads", tool: "seqcluster"}
      - {name: "Hairpin alignment", tool: "Bowtie"}
      - {name: "Isomir annotation", tool: "miRtop"}
```

You can rename line IDs too (`line2` → `isomirs`). Just update every place that refers to them.

## Show output files

Add `outputs` to a station to draw a file icon connected to it:

```yaml
      - name: "Isomir table"
        tool: "R"
        outputs: [{file: "TSV", label: "Isomir counts"}]
```

If an icon lands in an awkward spot, nudge it with `dx` and `dy`.

## Mark optional steps

A station with `optional: true` is drawn with a dashed circle. A line with `optional: true` is drawn dashed, and "(optional)" is added to its legend entry.

```yaml
      - {name: "PCA", tool: "R", optional: true}

  fastqc_config:
    name: "FastQC config"
    optional: true
    from: input            # starts from the raw input instead of the trunk
    row: 1.6
    stations: [{name: "Make config", tool: "Python"}]
```

## Change colours

Lines use the colour-blind-friendly [Okabe-Ito palette](../reference/spec.md#colour-palettes) by default. To recolour every line at once, pick another palette (or list your own colours):

```yaml
palette: tol-bright      # okabe-ito, tol-bright, tol-vibrant, tol-muted, ibm or tab10
```

To try one without editing the spec, use `slitherflow render my-pipeline_subway.yaml --palette tol-vibrant`.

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

`okabe-ito`, the `tol-` palettes and `ibm` are colour-blind safe; `tab10` isn't. See [Colour palettes](../reference/spec.md#colour-palettes) for every colour in each one.

Set `color` on a line to give just that line its own colour:

```yaml
  genome:
    name: "Alignment"
    color: "#0072B2"
```

## Dark mode

Pick a theme for everything that isn't a line (the background, stations, labels and icons):

```yaml
theme: dark
```

or set it on the command line, which wins over the spec:

```shell
slitherflow render my-pipeline_subway.yaml --theme dark --png
```

=== "light (default)"

    ![CUT&RUN map, light theme](../examples/cutrun/cutrun.png)

=== "dark"

    ![CUT&RUN map, dark theme](../examples/themes/cutrun_dark.png)

| Theme | What it does |
|---|---|
| `light` | Dark text on white. The default. |
| `dark` | Light text on GitHub's dark background. PNG and PDF come out dark too. |
| `auto` | Follows the viewer's light or dark setting, in a browser or on GitHub. Only the SVG can switch; PNG and PDF come out light. |

Use `auto` for a map in a README or on a website, so it matches the page around it. On GitHub, show the SVG rather than the PNG:

```markdown
![My pipeline](docs/my-pipeline_subway.svg)
```

!!! note
    The last colour in the default `okabe-ito` palette is black, which doesn't show up on a dark background. On a dark map with eight or more lines, give that line its own `color`, or pick another [palette](#change-colours).

## Branches

A branch splits off a station partway along another line. It uses its parent line's colour and legend entry, unless you give it its own `name` and `color`.

```yaml
  mature:
    from: {line: genome, station: "miRBase alignment"}
    row: -0.6
    stations: [{name: "Mature stats", tool: "samtools"}]
```

## Connect lines together

By default a line just stops at its last station. Use `to` to send it somewhere:

- `to: terminus`: the line runs into the end station.
- `to: {line: peaks, station: "Peak filtering"}`: the line joins a station on another line.

When a step also feeds into a station on a different line, add `feeds` to that step. This one is from the CUT&RUN draft, where the filtered alignments also go straight into the FRiP calculation:

```yaml
    - {name: "Filter alignment", tool: "", rule: filter_alignment, feeds: [{line: line1, station: "Calc frip"}]}
```

## The end station

The terminus is the big station at the right edge of the map, usually something like a MultiQC report. Add `file` to give it an output icon:

```yaml
terminus: {name: "MultiQC", sublabel: "QC report", row: 1, file: "HTML"}
```

## Titles, notes and style

```yaml
title: "GDSC miRNA-seq pipeline"
subtitle: "v1.0  ·  Snakemake"
input: {label: "Input", sublabel: "Single-end", file: "FASTQ"}
footnote: "PCA runs only when there are enough samples."

style: {font: "Helvetica", line_width: 8}
```

## Show each step's code

`--html` also writes an interactive page next to the map. When you point at a station, it shows the Snakemake rule behind that station. Click a station to keep its rule open: you can then scroll it, copy the code, or copy a link to that step. Press Esc or × to close it. The page fills the window: zoom with the + / − / Fit buttons, a pinch, Ctrl or ⌘ + scroll, a double-click or the `+`, `-` and `0` keys, and drag, scroll or use the arrow keys to move around a big map. The ? button (or the `?` key) lists all of this on the page. Printing the page prints the whole map. On a phone, a wide map starts at its left end, big enough to read; Fit shows the whole map.

```shell
slitherflow render my-pipeline_subway.yaml --html --project path/to/pipeline
slitherflow auto path/to/pipeline --html          # auto already knows where the pipeline is
```

- **What the page shows:** each rule's code as written, with its file and line. If the rule runs a `script:`, the page shows the script too. Nothing from outside the project folder goes on the page: a script there, or a Snakefile or .smk file that links to a file there, is left out, and `slitherflow` says which. For a rule made with `use rule a as b with:`, the page also shows rule `a`. Rules that only exist inside a `module` (`use rule * from other_workflow`) aren't found.
- **How stations find their rule:** by their `rule:` key, which drafts now fill in:

    ```yaml
      - {name: "Trimming", tool: "cutadapt", rule: trim_reads}
    ```

    A station without one is matched by its name, if it is still the rule's name (`trim_reads`) or the draft's version of it (`Trim reads`). The command lists any stations it couldn't match.
- **Where the code comes from:** `--project` is the folder with the `Snakefile` (or `workflow/Snakefile`). Without it, `render` looks in the spec's folder.
- **What you can do with the page:** it is one self-contained file, with nothing loaded from the internet. You can email it, attach it to a paper or put it on a website.
- **Linking to a step:** a page address ending in `#rule=<rule name>`, such as `map.html#rule=trim_reads`, opens the page zoomed in on that step with its rule shown. **Copy link** gives you this address.
- **Linking to the code:** add your repository's address to the spec, and each rule's file and line on the page links to that line on GitHub or GitLab:

    ```yaml
    repo: https://github.com/me/my-pipeline
    ```

    The links go to the commit the pipeline is at when you write the page, if you have pushed that commit, so the lines match. Otherwise they go to the repository's default branch, where the lines may have moved. To link to a branch or tag instead, give `repo: {url: https://github.com/me/my-pipeline, ref: v1.0}`.

!!! note
    The page holds a copy of the code from when it was written, so write it again after you change the pipeline. Anyone you give the page to can read that code. The SVG, PNG and PDF don't change. Hovering only works when the page is opened in a browser, not when it is shown as an image (as GitHub shows a README's images).

## Before and after

For a complete before-and-after, compare the CUT&RUN draft ([`cutrun_draft.yaml`](https://github.com/mikemartinez99/slitherFlow/blob/main/examples/cutrun/cutrun_draft.yaml)) with the finished map ([`cutrun.yaml`](https://github.com/mikemartinez99/slitherFlow/blob/main/examples/cutrun/cutrun.yaml)).

=== "Draft, straight from `auto`"

    ![CUT&RUN draft](../examples/cutrun/cutrun_draft.png)

=== "After editing"

    ![CUT&RUN finished](../examples/cutrun/cutrun.png)
