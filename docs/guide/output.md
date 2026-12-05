# Output formats

## Files

| Flag | File | Notes |
|---|---|---|
| (always) | `.svg` | Vector; text stays editable |
| `--png` | `.png` | Rendered at 3× resolution, good enough for print |
| `--pdf` | `.pdf` | Vector; text stays editable |
| `--html` | `.html` | An [interactive page](interactive.md) that shows each step's code |

## Light and dark themes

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
    The last colour in the default `okabe-ito` palette is black, which doesn't show up on a dark background. On a dark map with eight or more lines, give that line its own `color`, or pick another [palette](editing.md#change-colours).

## Portrait maps

Add `orientation: portrait` to the spec, or pass `--portrait` to `render`, `auto` or `preview`, and the map runs down the page instead of across it. This suits a single journal column, a poster or a phone screen. Nothing else in the spec changes meaning:

- `x` is still the position along the map, which is now downwards.
- A negative `row` is still "above" the trunk, which is now to its left. Labels sit beside stations instead of above or below them.
- An output icon's `dx` and `dy` are on the page: `dx` moves it right and `dy` moves it down.

Labels beside stations are wider than they are tall, so stations sit closer together (`spacing: 110`, `branch_spacing: 100`) and rows further apart: at least `row_height: 230` per row, and more where wide labels face each other across the gap. Because rows are so far apart, lines don't change rows at 45° as they do in landscape, which would leave long empty diagonals. Instead, trunk lines, branches, joining lines and feeds cross straight over to their row with rounded 90° turns. A label moves to the other side of its line when something meets its station, and a station is pushed further down if a line crossing the rows would run through it. When lines meet a station on both sides, the one on its label's side crosses a little before or after the station and comes in with a short 45° leg. Trunk stations don't get this yet: if a line and a feed leave a trunk station on opposite sides, one of them crosses its label, and the overlap check says so.

A spec tuned for landscape may need retuning: remove its `x` values and output `dx`/`dy` nudges first, and see what the automatic layout does. Busy maps can still need a hand where branches, feeds and output icons crowd each other; the overlap check lists anything that collides.

![The CUT&RUN map drawn in portrait](../examples/portrait/cutrun_portrait.png){ width="520" }

This is [`examples/portrait/cutrun_portrait.yaml`](https://github.com/mikemartinez99/slitherFlow/blob/main/examples/portrait/cutrun_portrait.yaml): the CUT&RUN spec with `orientation: portrait`, without the pinned `x` values and the output nudge (`dy`) it had for landscape.

Portrait maps were contributed by [Tom Willis](https://github.com/twillis209) in [#15](https://github.com/mikemartinez99/slitherFlow/pull/15).

