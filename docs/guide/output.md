# Output formats

## Files

| Flag | File | Notes |
|---|---|---|
| (always) | `.svg` | Vector; text stays editable |
| `--png` | `.png` | 3× resolution, sharp enough to print |
| `--pdf` | `.pdf` | Vector; text stays editable |
| `--html` | `.html` | A [web page](interactive.md) that shows each step's code |

## Light and dark themes

A theme sets the color of everything except the lines: the background, stations, labels and icons. Set it in the spec:

```yaml
theme: dark
```

Or on the command line, which wins if both are set:

```shell
slitherflow my-pipeline_subway.yaml --theme dark --png
```

=== "light (default)"

    ![CUT&RUN map, light theme](../examples/cutrun/cutrun.png)

=== "dark"

    ![CUT&RUN map, dark theme](../examples/themes/cutrun_dark.png)

| Theme | What it does |
|---|---|
| `light` | Dark text on white (the default) |
| `dark` | Light text on GitHub's dark background |
| `auto` | Matches the viewer's own light or dark setting. Only the SVG can do this, so PNG and PDF come out light |

`auto` is best for a README or website, because the map matches the page around it. Use the SVG there, not the PNG:

```markdown
![My pipeline](docs/my-pipeline_subway.svg)
```

!!! note
    The eighth color in the default palette is black, which you can't see on a dark background. If a dark map has eight or more lines, give that one its own `color`, or pick another [palette](editing.md#change-colors).

## Portrait maps

Portrait maps run down the page instead of across it, which suits a journal column, a poster or a phone. Add `orientation: portrait` to the spec, or use `--portrait` on the command line.

Your spec still works, but think of it as turned on its side:

- `x` is how far down the map a station is.
- Rows above the trunk are now to its left, and rows below it to its right.
- `label: above` puts a label on the left, and `label: below` on the right.
- An output icon's `dx` and `dy` still mean right and down on the page.

If you've already tuned the map for landscape, remove its `x` values and the `dx` and `dy` nudges first, and see what slitherFlow does by itself. Busy maps may still need some help, and the overlap check tells you where.

??? info "How portrait maps are spaced"
    Labels sit beside the stations, and they're wider than they are tall. So stations are closer together than on a landscape map (`spacing: 110`, `branch_spacing: 100`) and rows are further apart (`row_height: 230`, or more where wide labels face each other).

    Lines change rows with rounded 90° turns, not at 45°, which would leave long empty diagonals. If a line would run through a station, the station moves down. If something meets a station on its label's side, the label moves to the other side. When both sides are taken, one line comes in slightly before or after the station, with a short 45° leg.

    Trunk stations can't do that last part yet. If a line and a feed leave a trunk station on opposite sides, one of them crosses its label, and the overlap check reports it.

![The CUT&RUN map drawn in portrait](../examples/portrait/cutrun_portrait.png){ width="520" }

This is [`examples/portrait/cutrun_portrait.yaml`](https://github.com/mikemartinez99/slitherFlow/blob/main/examples/portrait/cutrun_portrait.yaml), the CUT&RUN map with its landscape `x` values and nudges removed.

Portrait maps were contributed by [Tom Willis](https://github.com/twillis209) in [#15](https://github.com/mikemartinez99/slitherFlow/pull/15).

