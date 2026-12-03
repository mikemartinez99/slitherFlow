"""The interactive HTML page: hovering over a station shows the Snakemake rule behind it."""
import re

import pytest
import yaml

import slitherflow
from slitherflow.cli import main
from slitherflow.interactive import highlight, rule_sources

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
    assert page.count("<svg") == 1 and "<script src" not in page     # self-contained
    assert "<title>Toy</title>" in page


def test_rule_keys_and_hover_areas_leave_the_svg_unchanged():
    without_rules = yaml.safe_load(yaml.safe_dump(SPEC))
    for st in [*without_rules["trunk"]["stations"], *without_rules["lines"]["main"]["stations"]]:
        st.pop("rule", None)
    without_rules["terminus"].pop("rule")
    for orientation in (None, "portrait"):
        assert slitherflow.draw(SPEC, orientation=orientation).svg == \
            slitherflow.draw(without_rules, orientation=orientation).svg


@pytest.mark.parametrize("orientation", [None, "portrait"])
def test_hover_areas_cover_their_station(orientation):
    m = slitherflow.draw(SPEC, orientation=orientation)
    cv = m.canvas
    for box, members, desc in cv.stations:
        name = desc.removeprefix("station '").removesuffix("'")
        cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        assert any(n == name and b[0] <= cx <= b[2] and b[1] <= cy <= b[3] for b, _, n, _ in cv.hotspots), name


def test_two_stations_with_the_same_name_get_separate_hover_areas(project):
    spec = yaml.safe_load(yaml.safe_dump(SPEC))
    spec["lines"]["side"] = {"name": "Side", "row": 1, "from": "Trim reads", "to": "terminus",
                             "stations": [{"name": "Count", "rule": "trim_reads"}]}
    page = slitherflow.draw(spec).html(project)
    assert len(re.findall(r'<g class="sf-hot"', page)) == 5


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
