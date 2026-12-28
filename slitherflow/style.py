"""Colors, sizes and spacing, and the estimate of how wide text comes out. Portrait's own sizes are in portrait.py."""
import sys

# Named line palettes, each in the order lines are given colors. A spec picks one with `palette: <name>` (or gives
# its own list of colors); okabe-ito is the default.
PALETTES = {
    # Okabe & Ito (2008): color-blind safe
    "okabe-ito": ["#009E73", "#E69F00", "#CC79A7", "#D55E00", "#56B4E9", "#0072B2", "#F0E442", "#000000"],
    # Paul Tol's qualitative schemes: color-blind safe
    "tol-bright": ["#4477AA", "#EE6677", "#228833", "#CCBB44", "#66CCEE", "#AA3377", "#BBBBBB"],
    "tol-vibrant": ["#0077BB", "#EE7733", "#009988", "#CC3311", "#33BBEE", "#EE3377", "#BBBBBB"],
    "tol-muted": ["#332288", "#88CCEE", "#44AA99", "#117733", "#999933", "#DDCC77", "#CC6677", "#882255", "#AA4499"],
    # IBM Design Library: color-blind safe, five colors
    "ibm": ["#648FFF", "#DC267F", "#FE6100", "#785EF0", "#FFB000"],
    # matplotlib's default cycle (tab10): familiar, but not color-blind safe
    "tab10": ["#1F77B4", "#FF7F0E", "#2CA02C", "#D62728", "#9467BD", "#8C564B", "#E377C2", "#7F7F7F", "#BCBD22",
              "#17BECF"],
}
DEFAULT_PALETTE = "okabe-ito"
PALETTE = PALETTES[DEFAULT_PALETTE]


def palette_colors(choice):
    """The colors for a spec's `palette:` value: a palette name, a list of colors, or None for the default."""
    if choice is None:
        return PALETTE
    if isinstance(choice, str):
        if choice.lower() in PALETTES:
            return PALETTES[choice.lower()]
        sys.exit(f"palette '{choice}' is not one of: {', '.join(PALETTES)} (or give a list of colors)")
    if isinstance(choice, list) and choice and all(isinstance(c, str) and c.strip() for c in choice):
        return [c.strip() for c in choice]
    sys.exit('palette must be a palette name or a non-empty list of colors, e.g. ["#4477AA", "#EE6677"]')


# The colors of everything that isn't a line, by role:
#   background   the page, the inside of stations and file icons, and the "bridge" casing where lines cross
#   ink          station outlines, station names and titles
#   muted        tool text, sublabels and output labels
#   faint        the dotted connectors to output icons
#   rule         the line above the legend
# A spec picks a theme with `theme: light | dark | auto`. `auto` draws in light colors, plus a stylesheet that
# switches to the dark ones when the viewer's system (or GitHub) is in dark mode.
THEMES = {
    "light": {"background": "#ffffff", "ink": "#1f2328", "muted": "#59636e", "faint": "#8c959f", "rule": "#d0d7de"},
    "dark": {"background": "#0d1117", "ink": "#e6edf3", "muted": "#9198a1", "faint": "#6e7681", "rule": "#3d444d"},
}
THEME_CHOICES = ["light", "dark", "auto"]
DEFAULT_THEME = "light"
THEME_ROLES = list(THEMES["light"])


def theme_colors(choice):
    """The colors for a spec's `theme:` value (None means the default). `auto` starts from the light ones."""
    choice = DEFAULT_THEME if choice is None else str(choice).lower()
    if choice not in THEME_CHOICES:
        sys.exit(f"theme '{choice}' is not one of: {', '.join(THEME_CHOICES)}")
    return THEMES["light" if choice == "auto" else choice]


STYLE = {
    "font": "'Helvetica Neue', Helvetica, Arial, sans-serif",
    **THEMES["light"],
    "line_width": 7,        # width of every line
    "gap": 10,              # spacing between parallel lines on the trunk
    "spacing": 170,         # distance between trunk stations
    "branch_spacing": 140,  # distance between stations on a branch
    "row_height": 130,      # vertical distance per row (row 1 = one row below the trunk)
    "corner": 22,           # corner radius of 90-degree bends
    "dash": "16 9",         # optional lines
    "margin": 48,
    "station_radius": 11,
}

LABEL_OFFSET = 34            # station center -> station name baseline
TOOL_OFFSET = 17             # station name -> tool line
ICON_W, ICON_H = 46, 58
FEED_LANE = 90               # shortest straight run of a `feeds:` connector between its two bends


def text_width(s, size, bold=False):
    """Rough rendered width of Helvetica text (good enough for layout and overlap checks)."""
    return len(s) * size * (0.58 if bold else 0.53)   # calibrated on rsvg-convert renders
