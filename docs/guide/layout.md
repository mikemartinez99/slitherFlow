# Layout

<script>
  // These sections moved to another page; forward old links to them.
  if (location.hash === "#portrait-maps") location.replace("../output/" + location.hash);
</script>

slitherFlow places everything for you. When the result is crowded, or just not how you'd draw it, these keys in the YAML file move things.

## Moving things around

| Key | Applies to | Effect |
|---|---|---|
| `row` | line | Moves the whole line up or down. Negative rows are above the trunk. Fractions work, such as `-0.6`. |
| `x` | station | Puts the station at an exact horizontal position, and keeps it there. |
| `gap` | station | Adds space before the station. |
| `label: above` / `below` | station | Picks which side its label goes on. |
| `dx`, `dy` | output icon | Moves the icon right and down, in pixels. |

## Overlap check

Each time it draws a map, slitherFlow lists any labels, icons and lines that overlap. It has to estimate how wide text is, so look at the map yourself too.

With `--strict`, an overlap is an error, which is useful if you draw the map in CI.

## Tips

- If branches crowd each other, give them different `row`s first. If that isn't enough, space out their stations with `gap`.
- When one line joins another, put it on a `row` just outside the line it joins. It then comes in at 45° if there's room, or at 90° on a [portrait map](output.md#portrait-maps).
- If the whole map is too tight or too spread out, change `spacing`, `branch_spacing` or `row_height` under [`style`](../reference/spec.md#style).
