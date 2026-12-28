# slitherFlow <img src="logo/slitherflow_hex.png" alt="slitherFlow logo" align="right" width="150"/>

**Subway maps for Snakemake pipelines.**

![Version 1.4](https://img.shields.io/badge/version-1.4-009E73)
![Actively developing](https://img.shields.io/badge/Actively%20developing-009E73)
[![tests](https://github.com/mikemartinez99/slitherFlow/actions/workflows/tests.yml/badge.svg)](https://github.com/mikemartinez99/slitherFlow/actions/workflows/tests.yml)
[![codecov](https://codecov.io/gh/mikemartinez99/slitherFlow/graph/badge.svg)](https://codecov.io/gh/mikemartinez99/slitherFlow)
[![docs](https://img.shields.io/badge/docs-online-0072B2)](https://mikemartinez99.github.io/slitherFlow/)
[![Pixi](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/prefix-dev/pixi/main/assets/badge/v0.json)](https://pixi.sh)
[![License: MIT](https://img.shields.io/badge/license-MIT-0072B2)](LICENSE)

slitherFlow draws a Snakemake pipeline as a subway map, like the nf-core pipeline diagrams. It reads your pipeline's rule graph and writes a first draft of the map as a YAML file. You edit that file, to rename steps, move lines or add output files, and draw the map again until it looks right.

**[Installation](#installation)** · **[Quick start](#quick-start)** · **[Documentation](https://mikemartinez99.github.io/slitherFlow/)** · **[Citing](#citing-slitherflow)** · **[Contributors](#contributors)**

[![Subway map of the GDSC miRNA-seq pipeline: isomiR, alignment, QC, UMI and spike-in lines run from the input FASTQ to a MultiQC report](examples/mirnaseq/mirnaseq.png)](examples/mirnaseq/mirnaseq.png)
<p align="center"><sub><i>The <a href="https://github.com/Dartmouth-Data-Analytics-Core/GDSC-miRNAseq-analysis-pipeline">GDSC miRNA-seq pipeline</a>, drawn with slitherFlow. Click to enlarge.</i></sub></p>

Maps come out as SVG, PNG or PDF, in light or dark, across the page or down it. You can also:

- include the steps your config switches off, with [`--scan`](https://mikemartinez99.github.io/slitherFlow/guide/drafting/#show-every-optional-step)
- make a [web page](https://mikemartinez99.github.io/slitherFlow/guide/interactive/) that shows the Snakemake rule behind each station
- [watch a run](https://mikemartinez99.github.io/slitherFlow/guide/live/) move along the map, on your computer or an HPC

## Installation

We recommend [pixi](https://pixi.sh), which also installs Snakemake and the PNG and PDF converter:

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

Give slitherFlow the folder you normally run Snakemake from. Then edit the YAML file it writes, and give it that file to draw the map again:

```shell
slitherflow /path/to/my-pipeline --png       # writes my-pipeline_subway.yaml, .svg and .png
slitherflow my-pipeline_subway.yaml --png    # after editing the YAML
```

`slitherflow --help` lists the common options, and the [docs](https://mikemartinez99.github.io/slitherFlow/) explain them. If you used `slitherflow auto` and `slitherflow render` before, they [still work](https://mikemartinez99.github.io/slitherFlow/reference/cli/#older-commands).

<details>
<summary>A draft, before and after editing</summary>

| Draft | After editing |
|---|---|
| ![CUT&RUN draft](examples/cutrun/cutrun_draft.png) | ![CUT&RUN finished](examples/cutrun/cutrun.png) |

</details>

## Follow a run live

New in 1.4: watch a Snakemake run on your map as it happens. Start your pipeline, then run this from its folder:

```shell
slitherflow live my-pipeline_subway.yaml --log latest
```

[![A bulk RNA-seq run partway through, with finished stations in green and running ones in amber](examples/live/rnaseq_live.png)](examples/live/rnaseq_live.png)

It works on an HPC too. The guide has the steps for [your own computer](https://mikemartinez99.github.io/slitherFlow/guide/live/#on-your-own-computer) and for [an HPC](https://mikemartinez99.github.io/slitherFlow/guide/live/#on-an-hpc).

The live run map was contributed by [Tom Willis](https://github.com/twillis209) in [#17](https://github.com/mikemartinez99/slitherFlow/pull/17).

## Contributing

```shell
git clone https://github.com/mikemartinez99/slitherFlow.git
cd slitherFlow
pixi run -e test-py314 test
```

See [Development](https://mikemartinez99.github.io/slitherFlow/development/) for how the code is organized, how to test without pixi, and how to build the docs.

## Citing slitherFlow

> Martinez, M. (2026). *slitherFlow: subway maps for Snakemake pipelines* (Version 1.4.0) [Computer software]. https://github.com/mikemartinez99/slitherFlow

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
      <sub>portrait maps (<a href="https://github.com/mikemartinez99/slitherFlow/pull/15">#15</a>), the interactive page (<a href="https://github.com/mikemartinez99/slitherFlow/pull/16">#16</a>) and the live run map (<a href="https://github.com/mikemartinez99/slitherFlow/pull/17">#17</a>)</sub>
    </td>
  </tr>
</table>

slitherFlow was inspired by [nf-metro](https://github.com/pinin4fjords/nf-metro), which draws metro-map diagrams for Nextflow and nf-core pipelines.

## A note on AI

AI tools were used to help structure and write the code in this repository. All of its outputs, including every map shown here, were checked by Mike Martinez before being committed.

## License

MIT. See [LICENSE](LICENSE).
