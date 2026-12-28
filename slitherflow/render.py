"""Draw a spec as SVG: read it into a model, lay the model out, draw the layout."""
import sys

from .drawing import Drawing
from .layout import Layout
from .model import Model
from .portrait import PORTRAIT_STYLE, PortraitDrawing, PortraitLayout
from .style import STYLE, theme_colors

ORIENTATIONS = ["landscape", "portrait"]


def render(spec):
    """Draw a spec (a dict). Returns the SVG text and the Canvas, which records what was drawn where."""
    layout = lay_out(spec)
    drawing_class = PortraitDrawing if layout.portrait else Drawing
    drawing = drawing_class(layout, auto_dark=str(spec.get("theme")).lower() == "auto")
    return drawing.svg(), drawing.canvas


def lay_out(spec):
    """The Layout of a spec: where everything goes, before anything is drawn."""
    orientation = str(spec.get("orientation") or "landscape").lower()
    if orientation not in ORIENTATIONS:
        sys.exit(f"orientation '{spec['orientation']}' is not one of: {', '.join(ORIENTATIONS)}")
    portrait = orientation == "portrait"
    style = {**STYLE, **(PORTRAIT_STYLE if portrait else {}), **theme_colors(spec.get("theme")),
             **(spec.get("style") or {})}                                     # later ones win
    return (PortraitLayout if portrait else Layout)(Model(spec), style)
