# Installation

## With pixi (recommended)

[pixi](https://pixi.sh) is a package manager for conda packages. This installs slitherFlow and everything it needs, including Snakemake and the PNG and PDF converter:

```shell
pixi global install -c conda-forge -c bioconda --git https://github.com/mikemartinez99/slitherFlow.git --expose slitherflow
```

It all goes in an environment of its own, so it won't affect your other tools. You can run `slitherflow` from any folder. To check that it worked:

```shell
slitherflow --version
```

!!! note "Using your own Snakemake"
    slitherFlow runs the Snakemake that came with it. If your pipeline needs a particular version or plugins, use your own with `--snakemake PATH`.

## With pip

```shell
pip install git+https://github.com/mikemartinez99/slitherFlow.git
```

You need Python 3.9 or later. pip doesn't install these two tools, so check that you have them:

| Tool | Needed for | How to get it |
|---|---|---|
| **Snakemake** | Reading your pipeline's rule graph | Usually already in your pipeline's environment. Not needed with `--scan` or a saved rule graph. |
| **rsvg-convert** | PNG and PDF output | macOS: `brew install librsvg`. Debian/Ubuntu: `apt install librsvg2-bin`. SVG output works without it. |

## From a clone, for development

If you want to change the code or run the tests:

```shell
git clone https://github.com/mikemartinez99/slitherFlow.git
cd slitherFlow
pixi install
```

Changes you make to the code take effect without reinstalling. To run your copy from another folder, tell pixi where it is:

```shell
cd /path/to/my-pipeline
pixi run --manifest-path /path/to/slitherFlow slitherflow . --png
```

Inside the `slitherFlow` folder, `pixi run slitherflow ...` is enough, or run `pixi shell` once and leave out `pixi run`.

[Development](development.md) covers running the tests and building these docs.
