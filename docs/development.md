# Development

## Running the tests

From a [clone](installation.md#from-a-clone-for-development):

```shell
pixi run -e test-py314 test
```

Use `test-py39` to test on the oldest supported Python version. Without pixi, run:

```shell
pip install ".[test]"
pytest
```

The tests don't need Snakemake or rsvg-convert. They check that:

- the example maps still render exactly as committed;
- every rule in each saved rule graph gets a station, and no connection is dropped;
- the right end station is picked;
- nothing overlaps;
- bad specs fail with a useful message;
- `--scan` follows each pattern it claims to, using the small made-up workflow in `tests/data/scan_project`;
- the dark and auto themes only change colors;
- the parts of the code stay separate: drawing a map never loads the code for `slitherflow live`.

If you change how maps are drawn on purpose, re-render the examples (see [Rebuild the examples](examples.md#rebuild-the-examples)), look at the new images, and commit them along with your change. The same tests run on GitHub for every pull request, and every push to `main`, on Linux, macOS and Windows, with Python 3.9 and 3.14.

They also measure how much of the Python code the tests run, and send it to [Codecov](https://codecov.io/gh/mikemartinez99/slitherFlow). To see it yourself, with the lines each file misses in `coverage.xml`:

```shell
pixi run -e test-py314 coverage
```

## Building these docs

The site is built with [MkDocs](https://www.mkdocs.org/) and the [Material](https://squidfunk.github.io/mkdocs-material/) theme, and published to GitHub Pages on every push to `main`.

```shell
pip install ".[docs]"
mkdocs serve        # live preview at http://127.0.0.1:8000
```

The pages live in `docs/`. The `examples/` and `logo/` folders are symlinked into it, so the site always shows the same images the tests check.

## How the code works

A pipeline becomes a map in these steps. Each has its own file, and only uses what the ones before it worked out:

```text
 Snakemake project
   │   rulegraph.py   run Snakemake (or scan/ reads the files)
   ▼
 rule graph           which rules there are, and which feed which
   │   draft.py       choose the trunk, the lines and their rows
   ▼
 spec                 the YAML file, which people edit
   │   model.py       look up every name, fill in defaults, report mistakes
   ▼
 model                Station, Line and Terminus objects
   │   layout.py      give everything an x and a y
   ▼
 layout
   │   drawing.py     draw it, back to front
   ▼
 SVG                  maps.py checks for overlaps and saves it
```

The command line starts in `cli.py`, with one function per command. Both it and Python code draw maps with `draw()`, in `maps.py`.

| File | What it does |
|---|---|
| `cli.py` | The `slitherflow` command: what to do with a folder or a YAML file, and the `auto`, `draft`, `render` and `live` commands |
| `rulegraph.py` | Gets a rule graph from Snakemake, and reads one |
| `scan/` | `--scan`: works out the rule graph by reading Snakefiles and `.smk` files |
| `draft.py` | Turns a rule graph into a starter spec. The `Draft` class lists its steps |
| `model.py` | Reads a spec. The only file that knows its layout keys and their defaults |
| `layout.py` | Decides where everything goes. Its docstring lists the steps, in order |
| `drawing.py` | Draws a layout: lines, stations, labels, output icons and the legend |
| `portrait.py` | Everything that is different on a portrait map, for both layout and drawing |
| `render.py` | Runs the three above, for `maps.py` |
| `canvas.py` | SVG shapes and text. Also records what was drawn where |
| `overlaps.py` | The overlap check, from what the canvas recorded |
| `style.py` | Palettes, themes, sizes and spacing |
| `maps.py` | `draw()` and `Map`: load a spec, draw it, check it and save it |
| `page/` | `--html`: finds each rule's code and fills in `page.html` |
| `live/` | `slitherflow live`. Separate from everything else: its `__init__.py` says what each file does |

### Where to make a change

| To change | Look in |
|---|---|
| A color, a size or a default distance | `style.py` (portrait's are at the top of `portrait.py`) |
| A new key in the YAML | `model.py` to read it, then `layout.py` or `drawing.py` to use it, and the [spec reference](reference/spec.md) |
| Where stations, lines or labels go | The step for it in `layout.py`, and `portrait.py` if it overrides that step |
| How something looks | `drawing.py`, or `canvas.py` for the shape itself |
| Which rules end up on which line in a draft | `draft.py` |
| A connection that `--scan` misses | `scan/paths.py`, which works out file names. It has one method for each kind of Python expression |
| The interactive page's look or behavior | `page/page.html` |
| A command or option | `cli.py`, and the [commands reference](reference/cli.md) |

### Things worth knowing

- Portrait maps are laid out like landscape ones and turned when they're drawn. Until then, x runs along the pipeline and y across it. Everything specific to portrait is in `portrait.py`, so you can ignore it when reading `layout.py` and `drawing.py`.
- A station's `push` is extra room put before it so that a line can reach it. Pushing one station moves others, so `place_lines` starts over until nothing needs pushing.
- The live page is the interactive page with more on top. It replaces a few exact phrases in `page/page.html`, listed as `LIVE_WORDING` in `live/page.py`. If you reword one of those, you'll get an error until you update the list.
- The JavaScript tests for `live/` need [Node](https://nodejs.org/). Without it they're skipped, so check for skipped tests if you change that code.

## A note on AI

AI tools were used to help structure and write the code in this repository. All of its outputs, including every map shown here, were checked by Mike Martinez before being committed.
