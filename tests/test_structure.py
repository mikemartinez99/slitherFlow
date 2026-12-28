"""The code stays in the parts it is split into (see docs/development.md), and an installed copy has every file."""
import re
import subprocess
import sys

from conftest import ROOT

PACKAGE = ROOT / "slitherflow"


def test_only_the_live_command_loads_the_live_package():
    """Everything but `slitherflow live` works without slitherflow/live/, so nothing in there can break a map."""
    code = ("import sys, slitherflow; slitherflow.draw(sys.argv[1]).html('.'); "
            "print([m for m in sys.modules if m.startswith('slitherflow.live')])")
    spec = ROOT / "examples" / "cutrun" / "cutrun.yaml"
    out = subprocess.run([sys.executable, "-c", code, str(spec)], cwd=ROOT, capture_output=True, text=True)
    assert out.stdout.strip() == "[]", out.stderr


def test_every_package_and_page_file_is_installed():
    """pyproject.toml lists the packages and the files in them that aren't Python: a new one has to be added there."""
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    packages = {".".join(p.parent.relative_to(ROOT).parts) for p in PACKAGE.rglob("__init__.py")}
    assert set(re.findall(r'"([\w.]+)"', re.search(r"packages = \[(.*?)\]", text, re.S).group(1))) == packages
    listed = dict(re.findall(r'^"(slitherflow[\w.]*)" = \["(.*?)"\]$', text, re.M))
    installed = {f for package, glob in listed.items() for f in ROOT.joinpath(*package.split(".")).glob(glob)}
    others = {f for f in PACKAGE.rglob("*") if f.is_file() and f.suffix not in (".py", ".pyc")
              and not f.name.startswith(".")}
    assert installed == others


def test_drawing_does_not_change_the_spec():
    import copy
    import yaml
    import slitherflow
    for name in ("cutrun/cutrun", "portrait/cutrun_portrait"):
        spec = yaml.safe_load((ROOT / "examples" / f"{name}.yaml").read_text(encoding="utf-8"))
        before = copy.deepcopy(spec)
        slitherflow.render(spec)
        assert spec == before
