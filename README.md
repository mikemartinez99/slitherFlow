# slitherFlow <img src="logo/slitherflow_hex.png" alt="slitherFlow logo" align="right" width="150"/>

**Subway maps for Snakemake pipelines.**

![Version 1.3](https://img.shields.io/badge/version-1.3-009E73)
![Actively developing](https://img.shields.io/badge/Actively%20developing-009E73)
[![tests](https://github.com/mikemartinez99/slitherFlow/actions/workflows/tests.yml/badge.svg)](https://github.com/mikemartinez99/slitherFlow/actions/workflows/tests.yml)
[![docs](https://img.shields.io/badge/docs-online-0072B2)](https://mikemartinez99.github.io/slitherFlow/)
[![Pixi](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/prefix-dev/pixi/main/assets/badge/v0.json)](https://pixi.sh)
[![License: MIT](https://img.shields.io/github/license/mikemartinez99/slitherFlow)](LICENSE)

slitherFlow turns a Snakemake pipeline into a subway-map figure, like the nf-core pipeline diagrams. It drafts the map from your pipeline's rule graph as a YAML file you can edit, and draws it as SVG, PNG or PDF, or as an interactive page where clicking a station shows the Snakemake rule behind it.

**[Installation](#installation)** · **[Quick start](#quick-start)** · **[Documentation](https://mikemartinez99.github.io/slitherFlow/)** · **[Citing](#citing-slitherflow)** · **[Contributors](#contributors)**

[![Subway map of the GDSC miRNA-seq pipeline: isomiR, alignment, QC, UMI and spike-in lines run from the input FASTQ to a MultiQC report](examples/mirnaseq/mirnaseq.png)](examples/mirnaseq/mirnaseq.png)
<p align="center"><sub><i>The <a href="https://github.com/Dartmouth-Data-Analytics-Core/GDSC-miRNAseq-analysis-pipeline">GDSC miRNA-seq pipeline</a>, drawn with slitherFlow. Click to enlarge.</i></sub></p>

- **Drafts the map for you** from your pipeline's rule graph, with no setup
- **Shows every optional step** with `--scan`, whatever your config switches on
- **Keeps the map as plain YAML**, with a live preview in your browser while you edit
- **Draws SVG, PNG and PDF**, light or dark, across the page or down it
- **Shows the code behind each step** on an [interactive page](https://mikemartinez99.github.io/slitherFlow/guide/interactive/)
- **Follows a run live** on its map, on this computer or a cluster: [`slitherflow live`](https://mikemartinez99.github.io/slitherFlow/guide/live/)

## Installation

With [pixi](https://pixi.sh) (recommended). This brings Snakemake and everything else slitherFlow needs, and you don't need to clone this repository:

```shell
pixi global install -c conda-forge -c bioconda --git https://github.com/mikemartinez99/slitherFlow.git --expose slitherflow
```

<details>
<summary>Without pixi, using pip</summary>

```shell
pip install git+https://github.com/mikemartinez99/slitherFlow.git
```

You'll also want **Snakemake** on your `PATH` (unless you use `--scan` or a saved rule graph), and **rsvg-convert** for PNG and PDF output (`brew install librsvg` or `apt install librsvg2-bin`).

</details>

See [Installation](https://mikemartinez99.github.io/slitherFlow/installation/) in the docs for more.

## Quick start

Run these from anywhere, pointing at the folder you normally run Snakemake from:

```shell
slitherflow auto /path/to/my-pipeline --png        # draft the map: my-pipeline_subway.yaml, .svg and .png
slitherflow preview my-pipeline_subway.yaml        # edit the YAML with a live view in your browser
slitherflow render my-pipeline_subway.yaml --png   # draw the final map
```

Useful options: `--scan` to put every optional step on the map, `--html` for the interactive page, `--theme dark` or `--theme auto` for dark mode, and `--portrait` for a map that runs down the page. The [quick start](https://mikemartinez99.github.io/slitherFlow/quickstart/) and [docs](https://mikemartinez99.github.io/slitherFlow/) cover the rest.

<details>
<summary>What editing the draft looks like</summary>

| Draft, straight from `auto` | After editing |
|---|---|
| ![CUT&RUN draft](examples/cutrun/cutrun_draft.png) | ![CUT&RUN finished](examples/cutrun/cutrun.png) |

</details>

## Contributing

```shell
git clone https://github.com/mikemartinez99/slitherFlow.git
cd slitherFlow
pixi run -e test-py314 test
```

See [Development](https://mikemartinez99.github.io/slitherFlow/development/) for how the code is organized, how to test without pixi, and how to build the docs.

## Citing slitherFlow

> Martinez, M. (2026). *slitherFlow: subway maps for Snakemake pipelines* (Version 1.3.0) [Computer software]. https://github.com/mikemartinez99/slitherFlow

The **Cite this repository** button in the sidebar gives the same reference as BibTeX and other formats.

## Contributors

Thank you to everyone who has added to slitherFlow:

<table>
  <tr>
    <td align="center" valign="top" width="200">
      <a href="https://github.com/brynpickering"><img src="https://github.com/brynpickering.png?size=160" width="80" alt="Bryn Pickering"/><br/><b>Bryn Pickering</b></a><br/>
      <sub>pixi packaging and cross-platform CI (<a href="https://github.com/mikemartinez99/slitherFlow/pull/2">#2</a>)</sub>
    </td>
    <td align="center" valign="top" width="200">
      <a href="https://github.com/YassineAbdelouadoud"><img src="https://github.com/YassineAbdelouadoud.png?size=160" width="80" alt="Yassine Abdelouadoud"/><br/><b>Yassine Abdelouadoud</b></a><br/>
      <sub>rule graph loops (<a href="https://github.com/mikemartinez99/slitherFlow/pull/10">#10</a>) and improvements to <code>--scan</code> (<a href="https://github.com/mikemartinez99/slitherFlow/pull/11">#11</a>)</sub>
    </td>
    <td align="center" valign="top" width="200">
      <a href="https://github.com/twillis209"><img src="https://github.com/twillis209.png?size=160" width="80" alt="Tom Willis"/><br/><b>Tom Willis</b></a><br/>
      <sub>portrait maps (<a href="https://github.com/mikemartinez99/slitherFlow/pull/15">#15</a>) and interactive <code>--html</code> page (<a href="https://github.com/mikemartinez99/slitherFlow/pull/16">#16</a>)</sub>
    </td>
  </tr>
</table>

slitherFlow was inspired by [nf-metro](https://github.com/pinin4fjords/nf-metro), which draws metro-map diagrams for Nextflow and nf-core pipelines.

## A note on AI

AI tools were used to help structure and write the code in this repository. All of its outputs, including every map shown here, were checked by Mike Martinez before being committed.

## License

MIT. See [LICENSE](LICENSE).
