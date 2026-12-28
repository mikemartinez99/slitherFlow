"""Find a project's Snakemake files, and the blocks in them."""
import re
from pathlib import Path

SKIP_DIRS = {".snakemake", ".git", "test", "tests", ".test", ".tests", "__pycache__", "node_modules"}

DIRECTIVES = {
    "input", "output", "params", "log", "benchmark", "threads", "resources", "priority", "version", "message",
    "shell", "run", "script", "notebook", "wrapper", "cwl", "conda", "container", "singularity", "envmodules",
    "shadow", "group", "wildcard_constraints", "cache", "handover", "default_target", "localrule", "retries",
    "name", "template_engine", "pathvars",
}

RULE_RE = re.compile(r"^(\s*)(rule|checkpoint)\s+([A-Za-z_]\w*)\s*:")
INCLUDE_RE = re.compile(r"""^\s*include\s*:\s*(['"])(.+?)\1""")


def snakemake_files(project):
    """The project's Snakefiles and .smk files: the main Snakefile first, then included files in the order they
    are included, then any others (sorted). Hidden folders, .snakemake and test folders are skipped."""
    project = Path(project)
    found = sorted(p for p in project.rglob("*")
                   if p.is_file() and (p.name == "Snakefile" or p.suffix == ".smk")
                   and not any(part in SKIP_DIRS or part.startswith(".")
                               for part in p.relative_to(project).parts[:-1]))
    mains = [p.resolve() for p in (project / "Snakefile", project / "workflow" / "Snakefile") if p in found]
    found = [p.resolve() for p in found]
    ordered = []

    def visit(path):
        if path in ordered or path not in found:
            return
        ordered.append(path)
        for line in read_lines(path):
            m = INCLUDE_RE.match(line)
            if m:
                visit((path.parent / m.group(2)).resolve())

    for main in mains:
        visit(main)
    return ordered + [p for p in found if p not in ordered]


def read_lines(path):
    return path.read_text(encoding="utf-8", errors="replace").splitlines()


def indent_of(line):
    return len(line) - len(line.lstrip())


def block_end(lines, start, indent):
    """Index just past the block that starts at lines[start] (lines indented deeper than `indent`)."""
    for i in range(start + 1, len(lines)):
        if lines[i].strip() and indent_of(lines[i]) <= indent:
            return i
    return len(lines)
