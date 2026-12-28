"""slitherFlow: subway maps for Snakemake pipelines."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("slitherflow")
except PackageNotFoundError:   # running from a source tree that isn't installed
    __version__ = "unknown"

from .canvas import trim_path                                  # noqa: E402,F401
from .cli import main                                          # noqa: E402,F401
from .draft import pretty, spec_from_rulegraph                 # noqa: E402,F401
from .maps import Map, draw, load_spec                         # noqa: E402,F401
from .overlaps import check_overlaps                           # noqa: E402,F401
from .render import render                                     # noqa: E402,F401
from .rulegraph import find_terminus                           # noqa: E402,F401
from .style import PALETTE, PALETTES, STYLE, THEMES, text_width  # noqa: E402,F401

__all__ = ["__version__", "main", "draw", "Map", "load_spec", "render", "spec_from_rulegraph", "check_overlaps",
           "find_terminus", "pretty", "trim_path", "PALETTE", "PALETTES", "STYLE", "THEMES", "text_width"]
