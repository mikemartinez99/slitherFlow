"""slitherFlow: subway maps for Snakemake pipelines.

    slitherflow auto    PROJECT_DIR [-o map.svg] [--scan [--compare] | --rulegraph FILE.dot] [--palette NAME] [--theme T] [--portrait] [--png] [--pdf] [--html] [-- SNAKEMAKE ARGS]
    slitherflow draft   PROJECT_DIR [-o spec.yaml] [--scan [--compare] | --rulegraph FILE.dot] [--palette NAME] [-- SNAKEMAKE ARGS]
    slitherflow render  SPEC.yaml   [-o map.svg] [--palette NAME] [--theme T] [--portrait] [--png] [--pdf] [--strict]
                                    [--html [--project DIR]]
    slitherflow preview SPEC.yaml   [--palette NAME] [--theme T] [--portrait] [--port N] [--no-browser]
    slitherflow live    SPEC.yaml   [--project DIR] --log LOG [--scheduler auto|slurm|none]
                                    [--queue-interval SECONDS]
                                    [--palette NAME] [--theme T] [--portrait] [--port N] [--no-browser]

By default `auto` and `draft` run `snakemake --rulegraph --nolock` inside PROJECT_DIR, which shows the rules your
current config uses; anything after `--` is passed to Snakemake (e.g. `-- --configfile config/test.yaml`).
With --scan they read every Snakefile and .smk file instead, so optional rules show up whatever the config,
and Snakemake isn't needed. Add --compare to also run `snakemake --rulegraph` and dash the rules your current
config doesn't use. `preview` opens a live view of a map in your browser that redraws every time you save the
spec. --html also writes a page where hovering over a station shows its Snakemake rule. `live` follows a running
pipeline on the map in your browser, from its Snakemake log. Needs Python 3 + PyYAML;
--png/--pdf need rsvg-convert.
"""
import argparse
import sys
from pathlib import Path

from . import __version__
from .draft import spec_from_rulegraph
from .livemap import serve_live
from .interactive import files_outside, match_rules, rule_sources, source_link
from .maps import RsvgMissing, draw
from .preview import serve
from .rulegraph import rulegraph_from_project
from .scan import mark_not_run, rulegraph_from_files
from .style import DEFAULT_PALETTE, DEFAULT_THEME, PALETTES, THEME_CHOICES


def write_draft(dot_text, project_name, out, palette=None):
    spec_text = spec_from_rulegraph(dot_text, title=project_name, palette=palette or DEFAULT_PALETTE)
    Path(out).write_text(spec_text, encoding="utf-8")
    print(f"wrote {out}")


def render_file(spec_path, out, png=False, pdf=False, strict=False, palette=None, theme=None, orientation=None,
                html=False, project=None):
    """Draw a spec file to SVG (and PNG / PDF / HTML), then report overlaps. --palette, --theme and --portrait win
    over the spec's own. The HTML page takes its rule code from `project` (default: the spec's folder)."""
    if out and Path(out).suffix.lower() == ".html":     # `-o map.html`: the page, with the SVG next to it
        out, html = Path(out).with_suffix(".svg"), True
    if html:                                        # check before writing anything
        project = Path(project) if project else Path(spec_path).resolve().parent
        if not project.is_dir():
            sys.exit(f"project directory not found: {project}")
    m = draw(spec_path, palette=palette, theme=theme, orientation=orientation)
    if html:
        try:
            source_link(m.spec.get("repo"), project)    # a bad `repo:` stops here, before anything is written
        except ValueError as e:
            sys.exit(str(e))
    out = Path(out) if out else Path(spec_path).with_suffix(".svg")
    print(f"wrote {m.save(out)}")
    for wanted, suffix in [(png, ".png"), (pdf, ".pdf")]:
        if wanted:
            try:
                print(f"wrote {m.save(out.with_suffix(suffix))}")
            except RsvgMissing as e:
                print(e, file=sys.stderr)
    if html:
        write_html(m, out.with_suffix(".html"), project)
    problems = m.problems
    if problems:
        print(f"\n{len(problems)} possible overlap(s):", file=sys.stderr)
        for p in problems:
            print(f"  - {p}", file=sys.stderr)
        print("Move stations with x: / gap:, change row:, or nudge outputs with dx:/dy: in the spec.", file=sys.stderr)
        if strict:
            sys.exit(1)
    else:
        print("no overlaps found")


def write_html(m, out, project):
    sources = rule_sources(project)
    with_code, without, missing = m.rules(project, sources)
    print(f"wrote {m.save(out, project=project, sources=sources)} (rule code for {len(with_code)} of "
          f"{len(with_code) + len(without)} stations)")
    for path in files_outside(project):
        print(f"  - a file in {project} links to {path}, outside it, so its rules were left off the page",
              file=sys.stderr)
    if not sources:
        print(f"  no Snakefile or .smk file with rules found in {project}: pass the pipeline's folder with "
              f"--project", file=sys.stderr)
        return
    for name, rule in missing:
        print(f"  - station '{name}': no rule '{rule}' in {project}", file=sys.stderr)
    found, _ = match_rules(m.canvas.hotspots, sources)
    for name, rule in found.values():
        if rule and sources[rule].get("script_outside"):
            print(f"  - station '{name}': rule '{rule}' runs {sources[rule]['script_outside']}, which points "
                  f"outside {project}, so the script was left off the page", file=sys.stderr)
    named = {name for name, _ in missing}
    rest = [name for name in without if name not in named]
    if rest:
        print(f"  no matching rule for: {', '.join(rest)} (add `rule: <name>` to these stations)", file=sys.stderr)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    extra = []
    if "--" in argv:                        # everything after `--` goes to snakemake
        k = argv.index("--")
        argv, extra = argv[:k], argv[k + 1:]

    ap = argparse.ArgumentParser(prog="slitherflow", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", action="version", version=f"slitherflow {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def palette_opt(p):
        p.add_argument("--palette", choices=list(PALETTES), metavar="NAME",
                       help=f"line colours: {', '.join(PALETTES)} (default: the spec's `palette:`, else "
                            f"{DEFAULT_PALETTE})")

    def theme_opt(p, default=DEFAULT_THEME):
        p.add_argument("--theme", choices=THEME_CHOICES, metavar="THEME",
                       help=f"{', '.join(THEME_CHOICES)}: auto follows the viewer's light/dark setting (SVG only; "
                            f"PNG and PDF come out light) (default: the spec's `theme:`, else {default})")

    def orientation_opt(p):
        p.add_argument("--portrait", dest="orientation", action="store_const", const="portrait",
                       help="draw the map running down the page instead of across it (default: the spec's "
                            "`orientation:`, else landscape)")

    def render_opts(p):
        p.add_argument("--png", action="store_true", help="also write a PNG (3x) with rsvg-convert")
        p.add_argument("--pdf", action="store_true", help="also write a vector PDF with rsvg-convert")
        p.add_argument("--strict", action="store_true", help="exit 1 if any overlaps are found (for CI)")
        p.add_argument("--html", action="store_true",
                       help="also write a self-contained .html page where hovering over a station shows its "
                            "Snakemake rule")

    def project_opts(p):
        p.add_argument("project", help="Snakemake project directory (where `snakemake` normally runs)")
        p.add_argument("--snakemake", default="snakemake", help="snakemake executable (default: on PATH)")
        source = p.add_mutually_exclusive_group()
        source.add_argument("--rulegraph", metavar="DOT", help="use a saved `snakemake --rulegraph` file instead of running it")
        source.add_argument("--scan", action="store_true",
                            help="read every Snakefile and .smk file under PROJECT instead of running Snakemake: "
                                 "shows every rule, whatever the config (best effort; see the docs)")
        p.add_argument("--compare", action="store_true",
                       help="with --scan: also run `snakemake --rulegraph` (with any Snakemake arguments after `--`) "
                            "and mark the rules it leaves out as optional")
        p.add_argument("--save-rulegraph", metavar="DOT", help="also save the rule graph that was used (DOT format)")

    p = sub.add_parser("auto", help="rule graph -> starter spec -> map, in one step")
    project_opts(p)
    p.add_argument("-o", "--output", help="map .svg (default: <project>_subway.svg); the spec is written next to it")
    p.add_argument("--overwrite-spec", action="store_true", help="replace an existing spec (default: keep your edits)")
    palette_opt(p)
    theme_opt(p)
    orientation_opt(p)
    render_opts(p)

    p = sub.add_parser("draft", help="write a starter spec from the project's rule graph")
    project_opts(p)
    p.add_argument("-o", "--output", help="spec .yaml (default: <project>_subway.yaml)")
    palette_opt(p)

    p = sub.add_parser("render", help="draw a map from a spec")
    p.add_argument("spec", help="YAML spec")
    p.add_argument("-o", "--output", help="map .svg (default: next to the spec)")
    palette_opt(p)
    theme_opt(p)
    orientation_opt(p)
    render_opts(p)
    p.add_argument("--project", metavar="DIR",
                   help="with --html: the Snakemake project to take rule code from (default: the spec's folder)")

    p = sub.add_parser("preview", help="live view of a map in your browser, redrawn every time you save the spec")
    p.add_argument("spec", help="YAML spec")
    palette_opt(p)
    theme_opt(p)
    orientation_opt(p)
    p.add_argument("--port", type=int, default=8000, help="port on localhost (default: 8000, or a free one)")
    p.add_argument("--no-browser", action="store_true", help="don't open a browser; just print the address")

    p = sub.add_parser("live", help="follow a Snakemake run on the map, in your browser",
                       description="Follow a Snakemake run on the map, in your browser. On the page, Filter (in the "
                                   "run's box) follows one sample or other wildcard value through the map.")
    p.add_argument("spec", help="YAML spec")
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
    palette_opt(p)
    theme_opt(p, "auto; the page has a button to switch")
    orientation_opt(p)
    p.add_argument("--port", type=int, default=8000, help="port on localhost (default: 8000, or a free one)")
    p.add_argument("--no-browser", action="store_true", help="don't open a browser; just print the address")

    a = ap.parse_args(argv)
    if a.cmd == "live":
        if not a.log:
            sys.exit("give --log (a log file, 'latest', or ssh://host/path)")
        serve_live(spec=a.spec, project=a.project, log=a.log, scheduler=a.scheduler,
                   queue_interval=a.queue_interval, palette=a.palette, theme=a.theme,
                   orientation=a.orientation, port=a.port, open_browser=not a.no_browser, replay=a.replay)
        return
    if a.cmd == "render":
        if a.project and not (a.html or (a.output or "").lower().endswith(".html")):
            sys.exit("--project only works with --html")
        render_file(a.spec, a.output, a.png, a.pdf, a.strict, a.palette, a.theme, a.orientation, a.html, a.project)
        return
    if a.cmd == "preview":
        serve(a.spec, palette=a.palette, theme=a.theme, port=a.port, open_browser=not a.no_browser,
              orientation=a.orientation)
        return

    if a.compare and not a.scan:
        sys.exit("--compare only works with --scan")
    name = Path(a.project).resolve().name
    if a.rulegraph:
        dot = Path(a.rulegraph).read_text(encoding="utf-8")
    elif a.scan:
        if extra and not a.compare:
            sys.exit("--scan doesn't run Snakemake, so it can't take Snakemake arguments after `--` "
                     "(add --compare to run it as well)")
        dot = rulegraph_from_files(a.project)
        if a.compare:
            dot, marked = mark_not_run(dot, rulegraph_from_project(a.project, a.snakemake, extra))
            print(f"--compare: {len(marked)} rule(s) found by --scan aren't used by the current config, marked "
                  f"optional" + (": " + ", ".join(marked) if marked else ""), file=sys.stderr)
    else:
        dot = rulegraph_from_project(a.project, a.snakemake, extra)
    if a.save_rulegraph:
        Path(a.save_rulegraph).write_text(dot, encoding="utf-8")
        print(f"wrote {a.save_rulegraph}")
    if a.cmd == "draft":
        write_draft(dot, name, a.output or f"{name}_subway.yaml", a.palette)
        return
    svg_out = Path(a.output or f"{name}_subway.svg")
    spec_out = svg_out.with_suffix(".yaml")
    if spec_out.exists() and not a.overwrite_spec:
        print(f"keeping existing spec {spec_out} (use --overwrite-spec to redraft it)")
    else:
        write_draft(dot, name, spec_out, a.palette)
    render_file(spec_out, svg_out, a.png, a.pdf, a.strict, a.palette, a.theme, a.orientation, a.html, a.project)
