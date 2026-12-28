# Python and notebooks

You can draw maps from Python too. In a Jupyter notebook, the map shows up under the cell:

```python
import slitherflow

m = slitherflow.draw("my-pipeline_subway.yaml")
m                       # shows the map
```

You can pass `palette`, `theme` and `orientation` (`"portrait"` or `"landscape"`), as on [the command line](../reference/cli.md), and save the result:

```python
m = slitherflow.draw("my-pipeline_subway.yaml", theme="dark", palette="tol-bright")
m.problems              # a list of overlaps, empty if there are none
m.save("map.svg")       # .svg, .png or .pdf (PNG and PDF need rsvg-convert)
m.save("map.html", project="path/to/pipeline")   # point at a station to see its rule
```

## Editing in a notebook

`load_spec` reads the YAML file into a dictionary. Change that, and draw it:

```python
spec = slitherflow.load_spec("my-pipeline_subway.yaml")

spec["lines"]["qc"]["row"] = 1.5
spec["lines"]["peaks"]["stations"][0]["x"] = 1100
slitherflow.draw(spec)
```

This doesn't change the YAML file. When you like the result, copy your changes into it by hand. You could save the dictionary with `yaml.safe_dump`, but that loses the file's comments.

## Functions

| Name | What it does |
|---|---|
| `draw(spec, palette=None, theme=None, orientation=None)` | Draws a spec (a path or a dictionary) and checks it for overlaps. Returns a `Map` |
| `Map.svg`, `Map.problems`, `Map.save(path)` | The SVG text, the overlap messages, and a way to write `.svg`, `.png` or `.pdf` |
| `Map.save(path, project=...)`, `Map.html(project)` | The [interactive page](interactive.md), with each station's rule from the Snakemake project at `project` |
| `Map.rules(project)` | Three lists: stations with code, stations without, and `rule:` keys that don't match a rule |
| `load_spec(path)` | Reads a YAML spec into a dictionary |
| `spec_from_rulegraph(dot_text, title=...)` | A draft spec, as YAML text, from `snakemake --rulegraph` output |
| `main([...])` | Runs a command, e.g. `slitherflow.main(["map.yaml", "--png"])` |
