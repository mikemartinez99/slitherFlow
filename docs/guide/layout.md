# Layout tips

slitherFlow spaces stations automatically, but you can take control when you need to.

## Moving things around

| Key | Applies to | Effect |
|---|---|---|
| `row` | line | Moves a whole line up or down. Negative rows are above the trunk, and fractions are fine. |
| `x` | station | Pins a station to an exact horizontal position. Stations with an `x` are never moved automatically. |
| `gap` | station | Adds extra space before a station, while keeping the automatic spacing. |
| `label: above` / `below` | station | Forces the side of a station's label. |
| `dx`, `dy` | output icon | Nudges a file icon. |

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

## Overlap check

Every render checks for overlapping labels, icons and lines, and prints anything it finds. With `--strict`, it exits with an error instead, which is useful in CI.

!!! note
    The check estimates text widths, so always look at the final image too.

## Tips

- A line that joins another line comes in at 45° if there's room (at 90° on a portrait map). Give it a `row` just outside the line it joins. Where lines cross, the joining line gets a white outline so the crossing reads like a bridge.
- If branches crowd each other, spread them out with `row`, or space out their stations with `x` or `gap`.
- To change spacing across the whole map, override `spacing`, `branch_spacing` or `row_height` under [`style`](../reference/spec.md#style).
- PNGs are rendered at 3× resolution, so they're good enough for print. The SVG and PDF are vector files, and the text in them stays editable.
