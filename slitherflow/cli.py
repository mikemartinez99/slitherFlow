"""The `slitherflow` command. Each command is one function here, and `build_parser` says what options it takes.

    slitherflow PROJECT              the same as `slitherflow auto PROJECT` (see `add_command`)
    slitherflow SPEC.yaml            the same as `slitherflow render SPEC.yaml`

    slitherflow auto    PROJECT      rule graph -> draft spec -> map, in one step
    slitherflow draft   PROJECT      rule graph -> draft spec
    slitherflow render  SPEC.yaml    spec -> map
    slitherflow live    SPEC.yaml    follow a running pipeline on its map
"""
import argparse
import os
import shlex
import subprocess
import sys
from pathlib import Path

from . import __version__
from .draft import spec_from_rulegraph
from .maps import RsvgMissing, draw
from .page import files_outside, match_rules, rule_sources, source_link
from .rulegraph import rulegraph_from_project
from .scan import mark_not_run, rulegraph_from_files
from .style import DEFAULT_PALETTE, DEFAULT_THEME, PALETTES, THEME_CHOICES

USAGE = """slitherflow PIPELINE_FOLDER [options]     draw a map of a pipeline
       slitherflow MAP.yaml [options]            redraw a map after editing it
       slitherflow live MAP.yaml --log LOG       follow a run on its map"""

HELP = """slitherFlow draws subway maps of Snakemake pipelines.

1. Give it the folder you normally run Snakemake in:

       slitherflow path/to/my-pipeline --png

   This writes my-pipeline_subway.yaml (the map as text), .svg and .png to the folder you are in.

2. Edit my-pipeline_subway.yaml, then give it that file to draw the map again:

       slitherflow my-pipeline_subway.yaml --png
"""

MORE_HELP = """common options, after the folder or YAML file:
  --png, --pdf          also write a PNG or PDF (needs rsvg-convert)
  --html                also write a page where pointing at a station shows its Snakemake rule
  --theme dark          light, dark or auto
  --portrait            draw the map down the page instead of across it
  -o FILE.svg           where to write the map

for a folder only:
  --scan                show every rule, including ones your config switches off (doesn't run Snakemake)
  -- ARGS               pass the rest to Snakemake, e.g. -- --configfile config/test.yaml

For every option: slitherflow auto --help (for a folder), slitherflow render --help (for a YAML file)
"""

COMMANDS = ("auto", "draft", "render", "live")
YAML_SUFFIXES = (".yaml", ".yml")


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    snakemake_args = []
    if "--" in argv:                                 # everything after `--` goes to snakemake
        k = argv.index("--")
        argv, snakemake_args = argv[:k], argv[k + 1:]
    parser = build_parser()
    if not argv:
        parser.print_help(sys.stderr)
        sys.exit(2)
    args = parser.parse_args(add_command(argv))
    args.snakemake_args = snakemake_args
    args.command(args)


def add_command(argv):
    """`slitherflow FOLDER` means `slitherflow auto FOLDER`, and `slitherflow MAP.yaml` means `slitherflow render MAP.yaml`."""
    first = argv[0]
    if first in COMMANDS or first in ("-h", "--help", "--version"):
        return argv
    if first.startswith("-"):
        sys.exit(f"put the pipeline folder or YAML file first, then the options: slitherflow my-pipeline {first}")
    path = Path(first)
    if path.is_dir():
        return ["auto"] + argv
    if not path.exists():
        sys.exit(f"no folder, YAML file or command called '{first}' (see slitherflow --help)")
    if path.suffix.lower() in YAML_SUFFIXES:
        return ["render"] + argv
    sys.exit(f"'{first}' isn't a folder or a .yaml file: give the folder you run Snakemake in, or a map's YAML file")


# ==== Commands ======================================================================================================

def auto(args):
    dot = get_rulegraph(args)
    svg = Path(args.output or f"{project_name(args)}_subway.svg")
    args.spec = svg.with_suffix(".yaml")
    kept = args.spec.exists() and not args.overwrite_spec
    if kept:
        print(f"keeping existing spec {args.spec} (use --overwrite-spec to redraft it)")
    else:
        write_draft(dot, args, args.spec)
    args.output = svg
    render(args)
    suggest("To change the map, edit", args.spec, "then draw it again", redraw_options(args, kept))


def draft(args):
    spec = Path(args.output or f"{project_name(args)}_subway.yaml")
    write_draft(get_rulegraph(args), args, spec)
    suggest("Edit", spec, "then draw the map", [])


def render(args):
    """Draw a spec to SVG (and PNG / PDF / HTML), then report overlaps."""
    svg = Path(args.output) if args.output else Path(args.spec).with_suffix(".svg")
    html = args.html
    if svg.suffix.lower() == ".html" and args.output:            # `-o map.html`: the page, with the SVG next to it
        svg, html = svg.with_suffix(".svg"), True
    if args.command is render and args.project and not html:     # `auto` always has a project
        sys.exit("--project only works with --html")
    project = Path(args.project) if args.project else Path(args.spec).resolve().parent
    if html and not project.is_dir():
        sys.exit(f"project directory not found: {project}")
    m = draw(args.spec, palette=args.palette, theme=args.theme, orientation=args.orientation)
    if html:
        try:
            source_link(m.spec.get("repo"), project)             # a bad `repo:` stops here, before anything is written
        except ValueError as e:
            sys.exit(str(e))
    print(f"wrote {m.save(svg)}")
    for wanted, suffix in [(args.png, ".png"), (args.pdf, ".pdf")]:
        if wanted:
            try:
                print(f"wrote {m.save(svg.with_suffix(suffix))}")
            except RsvgMissing as e:
                print(e, file=sys.stderr)
    if html:
        write_page(m, svg.with_suffix(".html"), project)
    report_overlaps(m.problems, args.strict)


def live(args):
    if not args.log:
        sys.exit("give --log (a log file, 'latest', or ssh://host/path)")
    from .live import serve_live                                 # only this command needs it
    serve_live(spec=args.spec, project=args.project, log=args.log, scheduler=args.scheduler,
               queue_interval=args.queue_interval, palette=args.palette, theme=args.theme,
               orientation=args.orientation, port=args.port, open_browser=not args.no_browser, replay=args.replay)


# ==== Steps of the commands =========================================================================================

def project_name(args):
    return Path(args.project).resolve().name


def get_rulegraph(args):
    """The project's rule graph as DOT text: a saved one, one made by reading its files, or Snakemake's own."""
    if args.compare and not args.scan:
        sys.exit("--compare only works with --scan")
    if args.scan and args.snakemake_args and not args.compare:
        sys.exit("--scan doesn't run Snakemake, so it can't take Snakemake arguments after `--` "
                 "(add --compare to run it as well)")
    if args.rulegraph:
        dot = Path(args.rulegraph).read_text(encoding="utf-8")
    elif args.scan:
        dot = rulegraph_from_files(args.project)
    else:
        dot = rulegraph_from_project(args.project, args.snakemake, args.snakemake_args)
    if args.compare:
        dot, marked = mark_not_run(dot, rulegraph_from_project(args.project, args.snakemake, args.snakemake_args))
        print(f"--compare: {len(marked)} rule(s) found by --scan aren't used by the current config, marked "
              f"optional" + (": " + ", ".join(marked) if marked else ""), file=sys.stderr)
    if args.save_rulegraph:
        Path(args.save_rulegraph).write_text(dot, encoding="utf-8")
        print(f"wrote {args.save_rulegraph}")
    return dot


def write_draft(dot, args, path):
    spec = spec_from_rulegraph(dot, title=project_name(args), palette=args.palette or DEFAULT_PALETTE)
    Path(path).write_text(spec, encoding="utf-8")
    print(f"wrote {path}")


def redraw_options(args, kept_spec):
    """The options that make `render` draw the same files as `auto` just did."""
    options = [f"--{name}" for name in ("png", "pdf", "strict") if getattr(args, name)]
    if args.html or args.output.suffix.lower() == ".html":
        options += ["--html", "--project", args.project]
    elif args.output != args.spec.with_suffix(".svg"):
        options += ["-o", str(args.output)]
    if args.palette and kept_spec:                               # a new draft has it as `palette:`, to edit there
        options += ["--palette", args.palette]
    if args.theme:
        options += ["--theme", args.theme]
    return options + (["--portrait"] if args.orientation else [])


def suggest(edit, spec, then, options):
    """Say what to do next, with the exact command to copy."""
    # Run as `python -m slitherflow`, a plain `slitherflow` may be missing, or be another installed version.
    ran = Path(sys.argv[0])
    as_module = ran.name == "__main__.py" and ran.parent.name == "slitherflow"
    command = [Path(sys.executable).name, "-m", "slitherflow"] if as_module else ["slitherflow"]
    if spec.suffix.lower() not in YAML_SUFFIXES or str(spec).startswith("-"):
        command.append("render")
    words = command + [str(spec)] + options
    line = subprocess.list2cmdline(words) if os.name == "nt" else " ".join(shlex.quote(word) for word in words)
    print(f"\n{edit} {spec}, {then} with:\n\n    {line}")


def report_overlaps(problems, strict):
    if not problems:
        print("no overlaps found")
        return
    print(f"\n{len(problems)} possible overlap(s):", file=sys.stderr)
    for problem in problems:
        print(f"  - {problem}", file=sys.stderr)
    print("Move stations with x: / gap:, change row:, or nudge outputs with dx:/dy: in the spec.", file=sys.stderr)
    if strict:
        sys.exit(1)


def write_page(m, path, project):
    """Write the interactive page, and say which stations have no code on it and why."""
    def warn(message):
        print(message, file=sys.stderr)

    sources = rule_sources(project)
    with_code, without, missing = m.rules(project, sources)
    print(f"wrote {m.save(path, project=project, sources=sources)} (rule code for {len(with_code)} of "
          f"{len(with_code) + len(without)} stations)")
    for outside in files_outside(project):
        warn(f"  - a file in {project} links to {outside}, outside it, so its rules were left off the page")
    if not sources:
        warn(f"  no Snakefile or .smk file with rules found in {project}: pass the pipeline's folder with --project")
        return
    for name, rule in missing:
        warn(f"  - station '{name}': no rule '{rule}' in {project}")
    found, _ = match_rules(m.canvas.hotspots, sources)
    for name, rule in found.values():
        if rule and sources[rule].get("script_outside"):
            warn(f"  - station '{name}': rule '{rule}' runs {sources[rule]['script_outside']}, which points "
                 f"outside {project}, so the script was left off the page")
    rest = [name for name in without if name not in {name for name, _ in missing}]
    if rest:
        warn(f"  no matching rule for: {', '.join(rest)} (add `rule: <name>` to these stations)")


# ==== Options =======================================================================================================

def build_parser():
    parser = argparse.ArgumentParser(prog="slitherflow", usage=USAGE, description=HELP, epilog=MORE_HELP,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", action="version", version=f"slitherflow {__version__}")
    commands = parser.add_subparsers(dest="cmd", required=True, prog="slitherflow", title="commands", metavar="COMMAND")

    p = commands.add_parser("auto", help="draw a map of a pipeline: what giving just a folder does",
                            description="Draw a map of a pipeline. The first time, this also writes the map's YAML "
                                        "file; after that it keeps yours. It asks Snakemake which rules your config "
                                        "uses (`snakemake --rulegraph --nolock`), and passes it anything after `--`.")
    p.set_defaults(command=auto)
    add_rulegraph_options(p)
    p.add_argument("-o", "--output", help="map .svg (default: <project>_subway.svg); the spec is written next to it")
    p.add_argument("--overwrite-spec", action="store_true", help="replace an existing spec (default: keep your edits)")
    add_look_options(p)
    add_output_options(p)

    p = commands.add_parser("draft", help="only write the YAML file, without drawing the map")
    p.set_defaults(command=draft)
    add_rulegraph_options(p)
    p.add_argument("-o", "--output", help="spec .yaml (default: <project>_subway.yaml)")
    add_palette_option(p)

    p = commands.add_parser("render", help="draw a map from its YAML file: what giving just a YAML file does")
    p.set_defaults(command=render)
    p.add_argument("spec", help="YAML spec")
    p.add_argument("-o", "--output", help="map .svg (default: next to the spec)")
    add_look_options(p)
    add_output_options(p)
    p.add_argument("--project", metavar="DIR",
                   help="with --html: the Snakemake project to take rule code from (default: the spec's folder)")

    p = commands.add_parser("live", help="follow a Snakemake run on the map, in your browser",
                            description="Follow a Snakemake run on the map, in your browser. On the page, Filter (in the "
                                        "run's box) follows one sample or other wildcard value through the map.")
    p.set_defaults(command=live)
    p.add_argument("spec", help="YAML spec")
    add_look_options(p, default_theme="auto; the page has a button to switch")
    add_live_options(p)
    return parser


def add_rulegraph_options(p):
    p.add_argument("project", help="Snakemake project directory (where `snakemake` normally runs)")
    p.add_argument("--snakemake", default="snakemake", help="snakemake executable (default: on PATH)")
    source = p.add_mutually_exclusive_group()
    source.add_argument("--rulegraph", metavar="DOT",
                        help="use a saved `snakemake --rulegraph` file instead of running it")
    source.add_argument("--scan", action="store_true",
                        help="read every Snakefile and .smk file under PROJECT instead of running Snakemake: "
                             "shows every rule, whatever the config (best effort; see the docs)")
    p.add_argument("--compare", action="store_true",
                   help="with --scan: also run `snakemake --rulegraph` (with any Snakemake arguments after `--`) "
                        "and mark the rules it leaves out as optional")
    p.add_argument("--save-rulegraph", metavar="DOT", help="also save the rule graph that was used (DOT format)")


def add_palette_option(p):
    p.add_argument("--palette", choices=list(PALETTES), metavar="NAME",
                   help=f"line colors: {', '.join(PALETTES)} (default: the spec's `palette:`, else {DEFAULT_PALETTE})")


def add_look_options(p, default_theme=DEFAULT_THEME):
    """Options that win over the spec's own `palette:`, `theme:` and `orientation:`."""
    add_palette_option(p)
    p.add_argument("--theme", choices=THEME_CHOICES, metavar="THEME",
                   help=f"{', '.join(THEME_CHOICES)}: auto follows the viewer's light/dark setting (SVG only; "
                        f"PNG and PDF come out light) (default: the spec's `theme:`, else {default_theme})")
    p.add_argument("--portrait", dest="orientation", action="store_const", const="portrait",
                   help="draw the map running down the page instead of across it (default: the spec's "
                        "`orientation:`, else landscape)")


def add_output_options(p):
    p.add_argument("--png", action="store_true", help="also write a PNG (3x) with rsvg-convert")
    p.add_argument("--pdf", action="store_true", help="also write a vector PDF with rsvg-convert")
    p.add_argument("--strict", action="store_true", help="exit 1 if any overlaps are found (for CI)")
    p.add_argument("--html", action="store_true",
                   help="also write a self-contained .html page where hovering over a station shows its Snakemake rule")


def add_live_options(p):
    p.add_argument("--project", metavar="DIR",
                   help="the Snakemake project to take rule code from (default: the spec's folder)")
    p.add_argument("--log", metavar="LOG",
                   help="the run's log: a file, 'latest' (the newest in PROJECT/.snakemake/log), or "
                        "ssh://[user@]host[:port]/path to a log file or pipeline folder on another computer")
    p.add_argument("--scheduler", choices=["auto", "slurm", "none"], default="auto",
                   help="auto, slurm or none: slurm tells queued jobs from running ones with squeue; auto uses it "
                        "if the log is from a SLURM run (default: auto)")
    p.add_argument("--queue-interval", type=int, default=20, metavar="SECONDS",
                   help="seconds between squeue calls; values below 15 are raised to 15 (default: 20)")
    p.add_argument("--replay", action="store_true",
                   help="read the log once and play the run back on a timeline, instead of following it "
                        "(no squeue: queued jobs can't be shown)")
    p.add_argument("--port", type=int, default=8000, help="port on localhost (default: 8000, or a free one)")
    p.add_argument("--no-browser", action="store_true", help="don't open a browser; just print the address")
