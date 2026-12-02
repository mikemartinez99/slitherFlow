"""Load a spec, draw it and check it: the one path shared by the command line, `slitherflow preview` and Python.

In a notebook:

    import slitherflow
    m = slitherflow.draw("my-pipeline_subway.yaml", theme="dark", orientation="portrait")
    m                    # shows the map
    m.problems           # what the overlap check found
    m.save("map.png")    # .svg, .png or .pdf (PNG and PDF need rsvg-convert)
"""
import copy
import shutil
import subprocess
import sys
from pathlib import Path

import yaml

from .overlaps import check_overlaps
from .render import render

# rsvg-convert arguments for each output format: PNGs at 3x, so they are sharp enough to print
CONVERT_ARGS = {".png": ["-f", "png", "-z", "3"], ".pdf": ["-f", "pdf"]}


class RsvgMissing(RuntimeError):
    """rsvg-convert, needed for PNG and PDF output, is not installed."""


def load_spec(path):
    """Read a YAML spec file."""
    spec = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(spec, dict):
        sys.exit(f"{path} is not a map spec: expected YAML keys such as `lines:` (see the spec reference)")
    return spec


def draw(spec, palette=None, theme=None, orientation=None):
    """Draw a spec, given as a dict or as the path of a YAML file, and check it for overlaps.

    palette, theme and orientation override the spec's own `palette:`, `theme:` and `orientation:`. A dict passed in is left unchanged, so the
    same spec can be drawn again after editing it."""
    spec = load_spec(spec) if isinstance(spec, (str, Path)) else copy.deepcopy(spec)
    if palette:
        spec["palette"] = palette
    if theme:
        spec["theme"] = theme
    if orientation:
        spec["orientation"] = orientation
    svg, canvas = render(spec)
    return Map(svg, canvas)


class Map:
    """A drawn map: the SVG text, the canvas it was drawn on, and the overlaps found. Jupyter displays it as the
    map itself."""

    def __init__(self, svg, canvas):
        self.svg = svg
        self.canvas = canvas
        self.problems = check_overlaps(canvas)

    def _repr_svg_(self):
        return self.svg

    def save(self, path):
        """Write the map as .svg, .png or .pdf (by the file's suffix). Returns the path."""
        path = Path(path)
        suffix = path.suffix.lower()
        if suffix == ".svg":
            path.write_text(self.svg, encoding="utf-8")
        elif suffix in CONVERT_ARGS:
            if not shutil.which("rsvg-convert"):
                raise RsvgMissing(f"rsvg-convert not found: cannot write {suffix} (install librsvg, e.g. "
                                  f"`brew install librsvg` or `apt install librsvg2-bin`)")
            subprocess.run(["rsvg-convert", *CONVERT_ARGS[suffix], "-o", str(path)], input=self.svg.encode("utf-8"),
                           check=True)
        else:
            raise ValueError(f"cannot save a map as '{suffix}': use .svg, .png or .pdf")
        return path
