"""The interactive HTML page: hovering over a station shows the Snakemake rule behind it."""
import os
import re
import shutil
import subprocess

import pytest
import yaml

import slitherflow
from slitherflow.cli import main
from slitherflow.interactive import files_outside, highlight, rule_sources, source_link

SNAKEFILE = '''\
include: "rules/align.smk"

rule all:
    input: "results/counts.tsv"

rule trim_reads:
    input: "data/{s}.fq"
    output: "trimmed/{s}.fq"
    shell: "cutadapt -q 20 {input} > {output}"   # keep reads with q >= 20

if config.get("qc"):
    rule fastqc:
        input: "data/{s}.fq"
        output: "qc/{s}.html"
        shell: "fastqc {input}"
'''

ALIGN = '''\
rule align:
    input: "trimmed/{s}.fq"
    output: "aligned/{s}.bam"
    script: "../scripts/align.py"


rule count:
    input: expand("aligned/{s}.bam", s=SAMPLES)
    output: "results/counts.tsv"
    shell: "count {input} > {output}"
'''

SPEC = {
    "title": "Toy",
    "trunk": {"stations": [{"name": "Trim reads", "tool": "cutadapt"},
                           {"name": "Alignment", "tool": "bwa", "rule": "align"}], "lines": ["main"]},
    "lines": {"main": {"name": "Main", "row": 0, "to": "terminus",
                       "stations": [{"name": "Count", "tool": ""}, {"name": "Missing", "rule": "nope"},
                                    {"name": "Unknown step"}]}},
    "terminus": {"name": "All", "rule": "all"},
}


@pytest.fixture
def project(tmp_path):
    (tmp_path / "rules").mkdir()
    (tmp_path / "scripts").mkdir()
    (tmp_path / "Snakefile").write_text(SNAKEFILE, encoding="utf-8")
    (tmp_path / "rules" / "align.smk").write_text(ALIGN, encoding="utf-8")
    (tmp_path / "scripts" / "align.py").write_text("import pysam\nprint('a < b')\n", encoding="utf-8")
    return tmp_path


def test_rule_sources_finds_each_rule_with_its_file_and_line(project):
    rules = rule_sources(project)
    assert set(rules) == {"all", "trim_reads", "fastqc", "align", "count"}
    assert (rules["trim_reads"]["file"], rules["trim_reads"]["line"]) == ("Snakefile", 6)
    assert rules["trim_reads"]["code"].splitlines()[-1].endswith("# keep reads with q >= 20")
    assert (rules["align"]["file"], rules["align"]["line"]) == ("rules/align.smk", 1)
    assert not rules["align"]["code"].endswith("\n")          # blank lines after a rule are not part of it


def test_a_rule_under_an_if_is_shown_without_the_if_indentation(project):
    code = rule_sources(project)["fastqc"]["code"]
    assert code.startswith("rule fastqc:\n    input:")


def test_a_script_rule_carries_its_script(project):
    rules = rule_sources(project)
    path, text, cut = rules["align"]["script"]
    assert path == "scripts/align.py" and "import pysam" in text and not cut
    assert rules["trim_reads"]["script"] is None


def test_highlight_escapes_html_and_marks_directives():
    out = highlight('rule a:\n    shell: "x < y"  # c & d\n')
    assert "<span class=\"k\">rule</span>" in out and "<span class=\"k\">shell</span>" in out
    assert '<span class="s">"x &lt; y"</span>' in out and '<span class="c"># c &amp; d</span>' in out
    assert "<y" not in out


def test_stations_are_matched_by_rule_key_then_by_name(project):
    m = slitherflow.draw(SPEC)
    with_code, without, missing = m.rules(project)
    assert sorted(with_code) == ["Alignment", "All", "Count", "Trim reads"]
    assert sorted(without) == ["Missing", "Unknown step"]
    assert missing == [("Missing", "nope")]


def test_html_page_has_a_hover_area_and_a_panel_for_each_matched_station(project):
    m = slitherflow.draw(SPEC)
    page = m.html(project)
    hot = re.findall(r'<g class="sf-hot" data-panel="(sf-rule-\d+)"', page)
    assert len(hot) == 4
    for pid in hot:
        assert f'<div hidden id="{pid}">' in page
    assert "rules/align.smk:1" in page and "scripts/align.py" in page and "a &lt; b" in page
    assert "<b>rule " not in page                     # the code itself starts with "rule name:"
    assert page.count("<svg") == 1 and "<script src" not in page     # self-contained
    assert "<title>Toy</title>" in page


def test_the_page_can_zoom(project):
    page = slitherflow.draw(SPEC).html(project)
    assert all(f'id="zoom-{b}"' in page for b in ("in", "out", "fit"))
    assert 'svg.setAttribute("viewBox"' in page          # zooming changes the viewBox, so hover areas still line up


def test_rule_keys_leave_the_svg_unchanged():
    """The `rule:` key only feeds the HTML page. (That the SVG matches main's is checked by hand against a main
    checkout: the tests can't see main.)"""
    without_rules = yaml.safe_load(yaml.safe_dump(SPEC))
    for st in [*without_rules["trunk"]["stations"], *without_rules["lines"]["main"]["stations"]]:
        st.pop("rule", None)
    without_rules["terminus"].pop("rule")
    for orientation in (None, "portrait"):
        assert slitherflow.draw(SPEC, orientation=orientation).svg == \
            slitherflow.draw(without_rules, orientation=orientation).svg


def page_groups(page):
    """{rule shown: [[rects (x0, y0, x1, y1)] of each hover area showing it]}, read back from the page."""
    groups = {}
    for rule, body in re.findall(r'<g class="sf-hot" data-panel="sf-rule-\d+" data-rule="([^"]+)"[^>]*>(.*?)</g>', page):
        rects = [(float(x), float(y), float(x) + float(w), float(y) + float(h)) for x, y, w, h in
                 re.findall(r'<rect x="([\d.-]+)" y="([\d.-]+)" width="([\d.]+)" height="([\d.]+)"', body)]
        groups.setdefault(rule, []).append(rects)
    return groups


def inside(box, rects):
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    return any(r[0] <= cx <= r[2] and r[1] <= cy <= r[3] for r in rects)


@pytest.mark.parametrize("orientation", [None, "portrait"])
def test_hover_areas_on_the_page_cover_their_station_and_label(project, orientation):
    m = slitherflow.draw(SPEC, orientation=orientation)      # portrait maps are shifted under the title
    groups = page_groups(m.html(project))
    expect = {"Trim reads": "trim_reads", "Alignment": "align", "Count": "count", "All": "all"}
    assert set(groups) == set(expect.values())
    for name, rule in expect.items():
        [rects] = groups[rule]
        station = next(b for b, _, d in m.canvas.stations if d == f"station '{name}'")
        label = next(b for b, d in m.canvas.texts if d == f"label '{name}'")
        assert inside(station, rects) and inside(label, rects), name


def test_two_stations_with_the_same_name_get_separate_hover_areas(project):
    spec = yaml.safe_load(yaml.safe_dump(SPEC))
    spec["lines"]["side"] = {"name": "Side", "row": 1, "from": "Trim reads", "to": "terminus",
                             "stations": [{"name": "Count", "rule": "trim_reads"}]}
    groups = page_groups(slitherflow.draw(spec).html(project))
    assert len(groups["count"]) == 1 and len(groups["trim_reads"]) == 2    # the second Count shows its rule:


def test_a_rule_key_wins_over_a_matching_name(project):
    spec = yaml.safe_load(yaml.safe_dump(SPEC))
    spec["lines"]["main"]["stations"][0]["rule"] = "align"                 # the station is named "Count"
    assert "count" not in page_groups(slitherflow.draw(spec).html(project))


def test_save_html_needs_a_project(project, tmp_path):
    m = slitherflow.draw(SPEC)
    with pytest.raises(ValueError, match="project="):
        m.save(tmp_path / "map.html")
    assert "sf-hotspots" in m.save(tmp_path / "map.html", project=project).read_text(encoding="utf-8")


def test_render_html_from_the_command_line(project, capsys):
    spec_path = project / "toy.yaml"
    spec_path.write_text(yaml.safe_dump(SPEC), encoding="utf-8")
    main(["render", str(spec_path), "--html"])          # the project defaults to the spec's folder
    out, err = capsys.readouterr()
    assert (project / "toy.html").is_file()
    assert "rule code for 4 of 6 stations" in out
    assert "no rule 'nope'" in err and "Unknown step" in err and "Missing," not in err


def test_project_option_needs_html(project):
    with pytest.raises(SystemExit, match="--project only works with --html"):
        main(["render", str(project / "x.yaml"), "--project", str(project)])


def test_drafts_name_each_station_rule():
    dot = "\n".join(['digraph {', '0[label = "trim_reads"];', '1[label = "yes"];', '2[label = "all"];',
                     "0 -> 1", "1 -> 2", "}"])
    text = slitherflow.spec_from_rulegraph(dot)
    assert "rule: trim_reads" in text and 'rule: "yes"' in text
    spec = yaml.safe_load(text)
    stations = [st for st in spec["trunk"]["stations"]] + [st for ln in spec.get("lines", {}).values()
                                                           for st in ln["stations"]]
    rules = {st["name"]: st["rule"] for st in stations}
    if spec.get("terminus"):
        rules[spec["terminus"]["name"]] = spec["terminus"]["rule"]
    assert all(isinstance(r, str) for r in rules.values())
    assert rules[slitherflow.pretty("trim_reads")] == "trim_reads"


AWKWARD = '''\
rule commented:
    input: "a"
# a comment at column 0, inside the rule
    output: "b"
    script:
        "scripts/align.py"

rule heredoc:
    output: "c"
    shell:
        """
cat <<EOF > {output}
hello
EOF
        """

rule bracket:
    input: expand(
        "x/{s}",
        s=SAMPLES,
)
    output: "d"

# --- a section comment that belongs to what follows ---
checkpoint split:
    output: directory("e")

use rule bracket as bracket2 with:
    output: "f"

use rule commented as commented2
'''


@pytest.fixture
def awkward(project):
    (project / "Snakefile").write_text(AWKWARD, encoding="utf-8")
    return rule_sources(project)


def test_a_comment_at_column_0_does_not_end_a_rule(awkward):
    assert awkward["commented"]["code"].endswith('"scripts/align.py"')
    assert awkward["commented"]["script"][0] == "scripts/align.py"      # a `script:` path on the next line


def test_a_heredoc_or_a_closing_bracket_at_column_0_does_not_end_a_rule(awkward):
    assert awkward["heredoc"]["code"].endswith('"""') and "hello" in awkward["heredoc"]["code"]
    assert awkward["bracket"]["code"].endswith('output: "d"')


def test_a_comment_before_the_next_rule_is_left_out(awkward):
    assert "section comment" not in awkward["bracket"]["code"]


def test_checkpoints_and_use_rule_are_found(awkward):
    assert awkward["split"]["code"].startswith("checkpoint split:")
    assert awkward["bracket2"]["base"] == "bracket" and awkward["bracket2"]["code"].endswith('output: "f"')
    assert awkward["commented2"]["code"] == "use rule commented as commented2"
    assert awkward["commented2"]["script"][0] == "scripts/align.py"     # the script of the rule it's made from


def test_a_use_rule_panel_shows_the_rule_it_is_made_from(project, awkward):
    spec = {"trunk": {"stations": [{"name": "B2", "rule": "bracket2"}], "lines": []}}
    page = slitherflow.draw(spec).html(project)
    assert "made from rule bracket" in page and "s=SAMPLES" in page


def test_a_long_script_is_cut_short(project):
    (project / "scripts" / "align.py").write_text("x = 1\n" * 1000, encoding="utf-8")
    _, text, cut = rule_sources(project)["align"]["script"]
    assert cut and text.count("\n") == 399
    assert "First 400 lines only" in slitherflow.draw(SPEC).html(project)


def test_a_script_outside_the_project_is_left_out(project, tmp_path_factory, capsys):
    rel = outside_script(project, tmp_path_factory)
    align = rule_sources(project)["align"]
    assert align["script"] is None and align["script_outside"] == rel
    assert "private" not in slitherflow.draw(SPEC).html(project)
    assert "private" not in render_html(project)
    assert f"station 'Alignment': rule 'align' runs {rel}, which points outside" in capsys.readouterr().err


def outside_script(project, tmp_path_factory, create=True):
    """Point rule align's script at a file outside the project; returns the path as written in the rule."""
    outside = tmp_path_factory.mktemp("elsewhere")
    if create:
        (outside / "o.py").write_text("print('private')\n", encoding="utf-8")
    rel = os.path.relpath(outside / "o.py", project / "rules")
    (project / "rules" / "align.smk").write_text(ALIGN.replace("../scripts/align.py", rel), encoding="utf-8")
    return rel


def render_html(project, spec=SPEC):
    spec_path = project / "toy.yaml"
    spec_path.write_text(yaml.safe_dump(spec), encoding="utf-8")
    main(["render", str(spec_path), "--html", "--project", str(project)])
    return (project / "toy.html").read_text(encoding="utf-8")


def test_a_missing_script_outside_the_project_is_not_reported(project, tmp_path_factory, capsys):
    outside_script(project, tmp_path_factory, create=False)
    assert "script_outside" not in rule_sources(project)["align"]
    render_html(project)
    assert "points outside" not in capsys.readouterr().err


@pytest.mark.skipif(not hasattr(os, "symlink") or os.name == "nt", reason="needs symlinks")
def test_a_script_that_links_outside_the_project_is_left_out(project, tmp_path_factory, capsys):
    outside = tmp_path_factory.mktemp("elsewhere") / "shared.py"
    outside.write_text("print('private')\n", encoding="utf-8")
    (project / "scripts" / "align.py").unlink()
    (project / "scripts" / "align.py").symlink_to(outside)
    assert rule_sources(project)["align"]["script_outside"] == "../scripts/align.py"
    assert "private" not in render_html(project)
    assert "runs ../scripts/align.py, which points outside" in capsys.readouterr().err


@pytest.mark.skipif(not hasattr(os, "symlink") or os.name == "nt", reason="needs symlinks")
def test_a_smk_that_links_outside_the_project_is_left_out(project, tmp_path_factory, capsys):
    outside = tmp_path_factory.mktemp("elsewhere") / "shared.smk"
    outside.write_text('rule secret:\n    shell: "echo private"\n', encoding="utf-8")
    (project / "rules" / "shared.smk").symlink_to(outside)
    assert files_outside(project) == [outside.resolve()]
    assert "secret" not in rule_sources(project)
    spec = yaml.safe_load(yaml.safe_dump(SPEC))
    spec["trunk"]["stations"][0]["rule"] = "secret"
    page = render_html(project, spec)
    assert "private" not in page and str(outside.parent) not in page
    assert f"links to {outside.resolve()}, outside it" in capsys.readouterr().err


@pytest.mark.skipif(not hasattr(os, "symlink") or os.name == "nt", reason="needs symlinks")
def test_a_snakefile_that_links_outside_is_reported_even_with_no_rules_left(project, tmp_path_factory, capsys):
    outside = tmp_path_factory.mktemp("elsewhere") / "Snakefile"
    outside.write_text('rule secret:\n    shell: "echo private"\n', encoding="utf-8")
    (project / "rules" / "align.smk").unlink()
    (project / "Snakefile").unlink()
    (project / "Snakefile").symlink_to(outside)
    assert rule_sources(project) == {}
    assert "private" not in render_html(project)
    assert f"links to {outside.resolve()}, outside it" in capsys.readouterr().err


def test_an_outside_script_is_reported_for_the_station_whose_rule_uses_it(project, tmp_path_factory, capsys):
    rel = outside_script(project, tmp_path_factory)
    (project / "Snakefile").write_text(SNAKEFILE + "\nuse rule align as align2 with:\n    output: \"x\"\n",
                                       encoding="utf-8")
    assert rule_sources(project)["align2"]["script_outside"] == rel
    spec = yaml.safe_load(yaml.safe_dump(SPEC))
    spec["trunk"]["stations"][1]["rule"] = "align2"        # only align2 is on the map, not align
    assert "private" not in render_html(project, spec)
    err = capsys.readouterr().err
    assert f"station 'Alignment': rule 'align2' runs {rel}" in err and "rule 'align' " not in err


def test_an_outside_script_of_a_rule_not_on_the_map_is_not_reported(project, tmp_path_factory, capsys):
    outside_script(project, tmp_path_factory)
    spec = yaml.safe_load(yaml.safe_dump(SPEC))
    del spec["trunk"]["stations"][1]                       # no station shows rule align
    render_html(project, spec)
    assert "points outside" not in capsys.readouterr().err


def test_links_are_never_made_for_files_outside_the_project(project):
    link = source_link("https://github.com/me/pipe", project)
    assert link("rules/align.smk", 3).endswith("/rules/align.smk#L3")
    assert link("../elsewhere/x.py") is None and link(str(project.parent / "x.py")) is None


def test_nothing_from_the_spec_or_the_code_can_break_out_of_the_page(project):
    (project / "Snakefile").write_text(
        SNAKEFILE.replace("cutadapt -q 20", "echo '</script><script>alert(1)</script></div>'"), encoding="utf-8")
    spec = yaml.safe_load(yaml.safe_dump(SPEC))
    spec["title"] = "__SVG__ </title><script>alert(2)</script>"
    spec["trunk"]["stations"][0].update(name='__PANELS__ "><script>alert(3)</script>', rule="trim_reads")
    page = slitherflow.draw(spec).html(project)
    assert page.count("<script") == 1 and page.count("<svg") == 1
    assert page.count('<div hidden id="sf-rule-') == 4 and "alert(1)" in page


def test_a_number_as_title_or_rule_is_fine(project):
    spec = yaml.safe_load(yaml.safe_dump(SPEC))
    spec["title"] = 2024
    spec["trunk"]["stations"][0]["rule"] = 7
    assert "<title>2024</title>" in slitherflow.draw(spec).html(project)


@pytest.mark.parametrize("theme, cls", [("light", ' class="light"'), ("dark", ' class="dark"'), ("auto", "")])
def test_the_page_follows_the_map_theme(project, theme, cls):
    assert f'<html lang="en"{cls}>' in slitherflow.draw(SPEC, theme=theme).html(project)


def test_a_folder_without_a_snakefile_says_so(tmp_path, capsys):
    spec_path = tmp_path / "toy.yaml"
    spec_path.write_text(yaml.safe_dump(SPEC), encoding="utf-8")
    main(["render", str(spec_path), "--html"])
    assert "no Snakefile or .smk file with rules found" in capsys.readouterr().err


def test_a_missing_project_stops_before_anything_is_written(tmp_path):
    spec_path = tmp_path / "toy.yaml"
    spec_path.write_text(yaml.safe_dump(SPEC), encoding="utf-8")
    with pytest.raises(SystemExit, match="project directory not found"):
        main(["render", str(spec_path), "--html", "--project", str(tmp_path / "nope")])
    assert not (tmp_path / "toy.svg").exists()


def test_auto_writes_the_page_from_the_project(project, tmp_path, capsys):
    main(["auto", str(project), "--scan", "-o", str(tmp_path / "toy.svg"), "--html"])
    assert "sf-hotspots" in (tmp_path / "toy.html").read_text(encoding="utf-8")
    assert "rule code for" in capsys.readouterr().out


TRICKY = '''\
rule fstring:
    output: "a"
    run:
        cmd = f"""
echo {output}
"""
        shell(cmd)

if config.get("x"):
    rule nested:
        input: expand(["x/{s}",
])
        output: "b"

rule continued:
    params: x = 1 + \\
2
    shell: "echo {params.x}"

use rule nested as nested2 with:
    output: "c"

use rule nested2 as nested3 with:
    output: "d"
'''


@pytest.fixture
def tricky(project):
    (project / "Snakefile").write_text(TRICKY, encoding="utf-8")
    return rule_sources(project)


def test_only_the_start_of_a_statement_can_end_a_rule(tricky):
    assert tricky["fstring"]["code"].endswith("shell(cmd)")                 # an f-string body at column 0
    assert tricky["nested"]["code"].endswith('output: "b"')                 # `]),`-style bracket under an `if`
    assert tricky["continued"]["code"].endswith('shell: "echo {params.x}"') # a backslash continuation


def test_a_chain_of_use_rule_shows_every_rule_up_the_chain(project, tricky):
    page = slitherflow.draw({"trunk": {"stations": [{"name": "N3", "rule": "nested3"}], "lines": []}}).html(project)
    assert "made from rule nested2" in page and "made from rule nested<" in page


def test_output_named_html_writes_the_page_and_the_svg(project):
    spec_path = project / "toy.yaml"
    spec_path.write_text(yaml.safe_dump(SPEC), encoding="utf-8")
    main(["render", str(spec_path), "-o", str(project / "out.html"), "--project", str(project)])
    assert (project / "out.html").is_file() and (project / "out.svg").is_file()


def with_repo(repo):
    spec = yaml.safe_load(yaml.safe_dump(SPEC))
    spec["repo"] = repo
    return spec


def git(folder, *args):
    subprocess.run(["git", "-C", str(folder), "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                   check=True, capture_output=True)


def test_each_hover_area_names_its_rule_for_links_to_a_step(project):
    page = slitherflow.draw(SPEC).html(project)
    assert sorted(re.findall(r'class="sf-hot" data-panel="sf-rule-\d+" data-rule="([^"]+)"', page)) == \
        ["align", "all", "count", "trim_reads"]
    assert 'id="panel-copy"' in page and 'id="panel-link"' in page and 'id="panel-close"' in page
    assert "#rule=" in page


def test_without_repo_the_files_are_not_links(project):
    page = slitherflow.draw(SPEC).html(project)
    assert "<a href" not in page and "<span>rules/align.smk:1</span>" in page


def test_repo_links_each_file_and_line_to_the_default_branch_outside_git(project, monkeypatch):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(project.parent))      # even if the tests run inside a repo
    page = slitherflow.draw(with_repo("https://github.com/me/pipe.git/")).html(project)
    assert 'href="https://github.com/me/pipe/blob/HEAD/rules/align.smk#L1"' in page
    assert 'href="https://github.com/me/pipe/blob/HEAD/scripts/align.py"' in page
    assert 'href="https://github.com/me/pipe/blob/HEAD/Snakefile#L6"' in page


def test_repo_ref_and_gitlab(project):
    page = slitherflow.draw(with_repo({"url": "https://gitlab.com/me/pipe", "ref": "v1.0"})).html(project)
    assert 'href="https://gitlab.com/me/pipe/-/blob/v1.0/rules/align.smk#L1"' in page


@pytest.mark.skipif(not shutil.which("git"), reason="needs git")
def test_repo_links_go_to_the_pushed_commit_and_allow_for_a_project_in_a_subfolder(tmp_path_factory, project):
    repo = tmp_path_factory.mktemp("repo")
    shutil.copytree(project, repo / "workflow")
    git(repo, "init", "-q")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "x")
    spec = with_repo("https://github.com/me/pipe")
    assert "/blob/HEAD/workflow/rules/align.smk#L1" in slitherflow.draw(spec).html(repo / "workflow")  # not pushed
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")                                         # pushed
    head = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    assert f"/blob/{head}/workflow/rules/align.smk#L1" in slitherflow.draw(spec).html(repo / "workflow")


@pytest.mark.parametrize("repo", ["javascript:alert(1)", 'https://x.org/"><script>alert(1)</script>', 42,
                                  {"ref": "main"}, "github.com/me/pipe", "https://me:token@github.com/me/pipe",
                                  "https://github.com/me/pipe/tree/main", "https://github.com/me/pipe#readme",
                                  {"url": "https://github.com/me/pipe", "ref": ""}])
def test_a_repo_that_is_not_a_web_address_is_refused(project, repo):
    with pytest.raises(ValueError, match="repo"):
        slitherflow.draw(with_repo(repo)).html(project)


def test_a_bad_ref_stops_the_command_with_its_message(project):
    spec_path = project / "toy.yaml"
    spec_path.write_text(yaml.safe_dump(with_repo({"url": "https://github.com/me/pipe", "ref": ""})),
                         encoding="utf-8")
    with pytest.raises(SystemExit, match="repo's ref must be"):
        main(["render", str(spec_path), "--html", "--project", str(project)])


def test_repo_leaves_the_svg_unchanged():
    assert slitherflow.draw(with_repo("https://github.com/me/pipe")).svg == slitherflow.draw(SPEC).svg


def test_a_bad_repo_stops_before_anything_is_written(project):
    spec_path = project / "toy.yaml"
    spec_path.write_text(yaml.safe_dump(with_repo("https://github.com/me/pipe/tree/main")), encoding="utf-8")
    with pytest.raises(SystemExit, match="repo must be the web address"):
        main(["render", str(spec_path), "--html", "--project", str(project)])
    assert not (project / "toy.svg").exists()


@pytest.mark.skipif(not shutil.which("git"), reason="needs git")
def test_repo_links_ignore_a_git_dir_set_for_another_repository(tmp_path_factory, project, monkeypatch):
    other = tmp_path_factory.mktemp("other")
    git(other, "init", "-q")
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))                  # as in a git hook
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(project.parent))
    assert "/blob/HEAD/rules/align.smk#L1" in slitherflow.draw(with_repo("https://github.com/me/pipe")).html(project)


def test_each_hover_area_is_highlighted_by_one_box_around_all_of_it(project):
    page = slitherflow.draw(SPEC).html(project)
    groups = re.findall(r'<g class="sf-hot" [^>]*>(.*?)</g>', page)
    assert groups
    for body in groups:
        glows = re.findall(r'<rect x="([\d.-]+)" y="([\d.-]+)" width="([\d.]+)" height="([\d.]+)" rx="6" '
                           r'class="sf-glow"/>', body)
        assert len(glows) == 1                   # the hit boxes overlap: tinting each would darken the overlaps
        x, y, w, h = map(float, glows[0])
        for bx, by, bw, bh in re.findall(r'<rect x="([\d.-]+)" y="([\d.-]+)" width="([\d.]+)" height="([\d.]+)" '
                                         r'rx="4"/>', body):
            assert x <= float(bx) and y <= float(by) and float(bx) + float(bw) <= x + w + 0.1 \
                and float(by) + float(bh) <= y + h + 0.1
    assert ".sf-hot:hover .sf-glow" in page and ".sf-hot:hover rect" not in page


def test_wrapped_code_gives_back_exactly_what_was_written(project, awkward):
    """Each line is a block with its indent hidden (so long lines wrap under it); the text, as Copy code reads it,
    must still be the code exactly, and every line's highlight spans must be closed within it."""
    from html import unescape
    from slitherflow.interactive import highlight, wrapped
    codes = [r["code"] for r in awkward.values()] + [SNAKEFILE, ALIGN, TRICKY, '  x = """a\n\n   b"""\n\ty\n']
    for code in codes:
        html = wrapped(highlight(code))
        assert unescape(re.sub(r"<[^>]+>", "", html)) == code
        lines = html.split('<span class="sf-ln"')[1:]
        assert len(lines) == code.count("\n") + 1
        for line in lines:
            assert line.count("<span") == line.count("</span>") - 1      # balanced, plus the line's own close


def test_a_line_is_indented_by_its_own_leading_spaces(project):
    from slitherflow.interactive import highlight, wrapped
    html = wrapped(highlight('rule a:\n    shell: "x"\n'))
    assert '<span class="sf-ln" style="--i:4ch"><span class="sf-ind">    </span><span class="k">shell</span>' in html
    assert 'white-space: pre-wrap' in slitherflow.draw(SPEC).html(project)


def test_the_page_lists_its_controls_and_prints_the_whole_map(project):
    page = slitherflow.draw(SPEC).html(project)
    assert 'id="help-button"' in page and 'id="help" role="dialog"' in page and "<kbd>?</kbd>" in page
    assert "ArrowLeft" in page                                   # the arrow keys pan
    assert "@media print" in page and 'addEventListener("beforeprint"' in page
