"""The command line, end to end (no Snakemake needed: every test uses a saved rule graph)."""
import os

import pytest

import slitherflow
from conftest import EXAMPLES

DOT = str(EXAMPLES / "mirnaseq" / "rulegraph.dot")


def test_auto_writes_spec_and_map(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    slitherflow.main(["auto", "my-pipeline", "--rulegraph", DOT])
    assert (tmp_path / "my-pipeline_subway.yaml").exists()
    assert (tmp_path / "my-pipeline_subway.svg").read_text(encoding="utf-8").startswith("<svg")


def test_auto_keeps_an_edited_spec(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    slitherflow.main(["auto", "my-pipeline", "--rulegraph", DOT])
    spec = tmp_path / "my-pipeline_subway.yaml"
    spec.write_text(spec.read_text(encoding="utf-8").replace('title: "my-pipeline"', 'title: "Edited title"'), encoding="utf-8")
    slitherflow.main(["auto", "my-pipeline", "--rulegraph", DOT])
    assert "Edited title" in spec.read_text(encoding="utf-8")
    assert "Edited title" in (tmp_path / "my-pipeline_subway.svg").read_text(encoding="utf-8")

    slitherflow.main(["auto", "my-pipeline", "--rulegraph", DOT, "--overwrite-spec"])
    assert "Edited title" not in spec.read_text(encoding="utf-8")


def test_draft_and_render(tmp_path):
    spec, svg = tmp_path / "spec.yaml", tmp_path / "map.svg"
    slitherflow.main(["draft", "my-pipeline", "--rulegraph", DOT, "-o", str(spec)])
    slitherflow.main(["render", str(spec), "-o", str(svg)])
    assert svg.read_text(encoding="utf-8").startswith("<svg")


def test_strict_fails_on_overlaps(tmp_path):
    spec = tmp_path / "crowded.yaml"
    spec.write_text(
        'trunk: {stations: [{name: "Trimming"}], lines: [a]}\n'
        'lines:\n'
        '  a: {row: 0, stations: [{name: "A long station name", x: 600}, {name: "Another long name", x: 610}]}\n', encoding="utf-8")
    slitherflow.main(["render", str(spec)])                       # without --strict: warns, carries on
    with pytest.raises(SystemExit) as exc:
        slitherflow.main(["render", str(spec), "--strict"])
    assert exc.value.code == 1


def test_palette_flag(tmp_path):
    spec, svg = tmp_path / "spec.yaml", tmp_path / "map.svg"
    slitherflow.main(["draft", "my-pipeline", "--rulegraph", DOT, "-o", str(spec), "--palette", "tol-muted"])
    assert "palette: tol-muted" in spec.read_text(encoding="utf-8")
    slitherflow.main(["render", str(spec), "-o", str(svg)])
    assert slitherflow.PALETTES["tol-muted"][0] in svg.read_text(encoding="utf-8")
    slitherflow.main(["render", str(spec), "-o", str(svg), "--palette", "ibm"])     # the flag wins over the spec
    text = svg.read_text(encoding="utf-8")
    assert slitherflow.PALETTES["ibm"][0] in text and slitherflow.PALETTES["tol-muted"][0] not in text


def test_unknown_palette_flag_is_rejected(tmp_path):
    with pytest.raises(SystemExit):
        slitherflow.main(["draft", "my-pipeline", "--rulegraph", DOT, "-o", str(tmp_path / "s.yaml"), "--palette", "nope"])


SPEC = EXAMPLES / "mirnaseq" / "mirnaseq.yaml"


def test_live_needs_a_log():
    with pytest.raises(SystemExit, match="give --log .*'latest'.*ssh://host/path"):
        slitherflow.main(["live", str(SPEC)])


def test_live_wires_up_serve_live(monkeypatch):
    seen = {}
    monkeypatch.setattr("slitherflow.cli.serve_live", lambda **kw: seen.update(kw))
    slitherflow.main(["live", str(SPEC), "--log", "x.log", "--no-browser"])
    assert seen["open_browser"] is False
    assert seen["scheduler"] == "auto" and seen["queue_interval"] == 20 and seen["port"] == 8000
    assert seen["project"] is None and seen["log"] == "x.log"
    assert seen["replay"] is False
    slitherflow.main(["live", str(SPEC), "--log", "x.log", "--no-browser", "--replay"])
    assert seen["replay"] is True


@pytest.mark.skipif(os.name == "nt", reason="needs SIGTERM and a bash fake ssh")
def test_live_tidies_up_on_sigterm(tmp_path):
    """A SIGTERM ends `live` as Ctrl-C does: the ssh connection's folder and the remote tail go."""
    import glob
    import os
    import signal
    import subprocess
    import sys
    import time
    fakessh = os.path.join(os.path.dirname(__file__), "data", "fakessh")
    log = tmp_path / "run.log"
    log.write_text("Building DAG of jobs...\n")
    env = dict(os.environ, SLITHERFLOW_SSH=fakessh, HOME=str(tmp_path))
    before = set(glob.glob("/tmp/sf-*"))
    proc = subprocess.Popen([sys.executable, "-m", "slitherflow", "live", str(SPEC), "--log", f"ssh://host{log}",
                             "--no-browser", "--port", "0"], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            env=env, text=True)
    try:
        line = proc.stdout.readline()                # printed with flush, so it arrives while the server runs
        assert "http://127.0.0.1:" in line
        mine = set(glob.glob("/tmp/sf-*")) - before
        assert mine
        proc.send_signal(signal.SIGTERM)
        out, err = proc.communicate(timeout=10)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.communicate()
    assert proc.returncode == 0, err
    assert "stopped" in out
    for _ in range(40):
        left = [d for d in mine if os.path.exists(d)]
        tails = subprocess.run(["pgrep", "-f", f"tail -c .*{log}"], stdout=subprocess.PIPE).stdout
        if not left and not tails:
            break
        time.sleep(0.05)
    assert not left, left
    assert not tails, tails
