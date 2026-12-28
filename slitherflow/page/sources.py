"""Find each rule's code in a project's Snakemake files, as written, with any script it runs."""
import io
import re
import tokenize
from pathlib import Path

from ..scan.files import RULE_RE, block_end, indent_of, snakemake_files

MAX_SCRIPT_LINES = 400          # longer `script:` files are cut short on the page
MAX_SCRIPT_BYTES = 200_000      # and bigger ones are left out
SCRIPT_RE = re.compile(r"""^\s+script\s*:\s*(?:\n\s*)?(['"])([^'"\n]+)\1""", re.M)
# `use rule a as b with:` (or `use rule a from module as b`): a rule b made from a, changed by any `with:` block
USE_RE = re.compile(r"^(\s*)use\s+rule\s+([A-Za-z_]\w*)\s+(from\s+[A-Za-z_]\w*\s+)?as\s+([A-Za-z_]\w*)")


def rule_sources(project):
    """Every rule in the project's Snakefiles and .smk files: {name: {"file", "line", "code", "script"}}.

    "file" is relative to the project, "line" counts from 1, and "code" is the rule's block as written. "script" is
    (path, text, cut_short) for a rule whose `script:` names a file that exists in the project, else None; a rule
    whose `script:` is a file outside the project has "script_outside": the path as written. A rule made with
    `use rule a as b` also has "base": a, if a is a rule in the project. A rule defined more than once (say on both
    sides of an `if`) keeps its first definition. Rules that only exist in a module (`use rule * from m`) aren't
    found, nor are rules in a file that links to one outside the project (see `files_outside`)."""
    project = Path(project).resolve()
    rules, bases = {}, {}
    linked = set(files_outside(project))
    for path in snakemake_files(project):
        if path in linked:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        lines = [line.rstrip("\r") for line in text.split("\n")]    # as tokenize counts lines (not at form feeds)
        ends = BlockEnds(text, lines)
        i = 0
        while i < len(lines):
            m, use = RULE_RE.match(lines[i]), USE_RE.match(lines[i])
            if not (m or use):
                i += 1
                continue
            indent, name = (len(m.group(1)), m.group(3)) if m else (len(use.group(1)), use.group(4))
            end = ends.after(i, indent)
            code = "\n".join(lines[i:end])
            if name not in rules:
                script, outside = _script(code, path.parent, project)
                rules[name] = {"file": _relative(path, project), "line": i + 1, "code": _dedent(lines[i:end], indent),
                               "script": script}
                if outside:
                    rules[name]["script_outside"] = outside
                if use and not use.group(3):
                    bases[name] = use.group(2)
            i = end
    for name, base in bases.items():
        if base in rules and base != name:
            rules[name]["base"] = base
    for name in bases:                              # a script comes from the nearest rule up the chain that has one
        seen, r = {name}, name
        while not (rules[name]["script"] or rules[name].get("script_outside")) and rules[r].get("base") \
                and rules[r]["base"] not in seen:
            r = rules[r]["base"]
            seen.add(r)
            rules[name]["script"] = rules[r]["script"]
            if rules[r].get("script_outside"):
                rules[name]["script_outside"] = rules[r]["script_outside"]
    return rules


def files_outside(project):
    """The project's Snakefiles and .smk files that are links to files outside it (as the files they link to).
    `rule_sources` leaves their rules out, so a page sent to others holds only the pipeline's own files."""
    project = Path(project).resolve()
    return [path for path in snakemake_files(project) if not path.is_relative_to(project)]


SKIP_TOKENS = {tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT,
               tokenize.ENDMARKER}


class BlockEnds:
    """Where a rule's block ends. A rule runs until the next line of code indented no deeper than the `rule` line,
    as Python reads it: comments, the text of a multi-line string (a heredoc in `shell:`) and the rest of a bracket
    don't end it, wherever they start. Comment lines just before the next code at the rule's indent belong to what
    follows, not to the rule."""

    def __init__(self, text, lines):
        self.lines = lines
        self.code = []          # (row, col) of the first token of each statement, rows from 0
        self.complete = True
        starting = True         # the next code token starts a statement (not a continued line or a bracket's rest)
        try:
            for tok in tokenize.generate_tokens(io.StringIO(text).readline):
                if tok.type == tokenize.NEWLINE:
                    starting = True
                elif tok.type not in SKIP_TOKENS:
                    if starting:
                        self.code.append(tok.start)
                    starting = False
        except (tokenize.TokenError, IndentationError, SyntaxError):
            self.complete = False
        self.code = [(r - 1, c) for r, c in self.code]

    def after(self, i, indent):
        """The index just past the block starting at lines[i], whose first line is indented by `indent`."""
        end = next((r for r, c in self.code if r > i and c <= indent), None)
        if end is None:
            end = len(self.lines) if self.complete else block_end(self.lines, i, indent)
        while end > i + 1 and (not self.lines[end - 1].strip() or (
                self.lines[end - 1].lstrip().startswith("#")
                and indent_of(self.lines[end - 1]) <= indent)):
            end -= 1
        return end


def _relative(path, project):
    try:
        return path.relative_to(project).as_posix()
    except ValueError:
        return str(path)


def _dedent(lines, indent):
    """A rule nested under an `if` keeps its own indentation relative to the `rule` line."""
    return "\n".join(line[indent:] if line[:indent].strip() == "" else line for line in lines)


def _script(code, folder, project):
    """The file a rule's `script:` names (relative to the Snakefile the rule is in, as Snakemake reads it), as
    (script, outside): script is (path, text, cut_short) or None. A script outside the project is left out, so a
    page sent to others holds only the pipeline's own files; outside is then its path as written, else None."""
    m = SCRIPT_RE.search(code)
    if not m or "{" in m.group(2):                 # a path built from wildcards or params can't be followed
        return None, None
    path = (folder / m.group(2)).resolve()
    if not path.is_file():
        return None, None
    if not path.is_relative_to(project):
        return None, m.group(2)
    if path.stat().st_size > MAX_SCRIPT_BYTES:
        return None, None
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    return (path.relative_to(project).as_posix(), "\n".join(lines[:MAX_SCRIPT_LINES]),
            len(lines) > MAX_SCRIPT_LINES), None
