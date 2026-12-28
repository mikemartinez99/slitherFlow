"""Which rule a job belongs to when the log doesn't say.

For a rule with a `message:`, Snakemake logs this in place of the block that names the rule:

    Job 2: Trimming a reads with cutadapt.
    Reason: Missing output files: trim_a.txt

    names = MessageRules(rule_sources(project))
    names.rule_for("Trimming a reads with cutadapt.", ["trim_a.txt"])      # "trim", or None if it can't tell

The rule is the one whose `message:` could read like that and whose `output:` could be those files. Both are needed:
two rules may share a message, and a job isn't always run for a missing file.
"""
import ast
import re
import string

from ..scan.files import DIRECTIVES

DIRECTIVE = re.compile(r"^[ \t]+(%s)[ \t]*:" % "|".join(sorted(DIRECTIVES)), re.M)
STRING = re.compile(r"""(?<![A-Za-z])[rR]?("[^"\n]*"|'[^'\n]*')""")


class MessageRules:
    def __init__(self, sources):
        self.messages, self.outputs = {}, {}            # rule -> (pattern, its fixed characters) | [patterns]
        for rule in sources:
            message = _pattern(_message(_directive(sources, rule, "message")))
            if message:
                self.messages[rule] = message
            files = [_pattern(s[1:-1]) for s in STRING.findall(_directive(sources, rule, "output"))]
            self.outputs[rule] = [f[0] for f in files if f and f[1]]

    def rule_for(self, text, missing=(), known=()):
        """The rule of a job with message `text`, run because the files `missing` weren't there; None if no rule
        fits, or several do equally well. `known`: the names of the rules in this run, if the log has said."""
        text = " ".join(text.split())
        said = {r for r, (pattern, _) in self.messages.items() if pattern.fullmatch(text)}
        made = {r for r, files in self.outputs.items() if any(f.fullmatch(m) for f in files for m in missing)}
        if known:
            said, made = said & set(known), made & set(known)
        fits = (said & made) or said or made
        if len(fits) > 1:                               # the message with the most fixed text says most
            fixed = {r: self.messages[r][1] if r in said else 0 for r in fits}
            fits = {r for r in fits if fixed[r] == max(fixed.values())}
        return fits.pop() if len(fits) == 1 else None


def _directive(sources, rule, name):
    """What follows `name:` in a rule's code; for a `use rule a as b` without one of its own, a's."""
    seen = set()
    while rule in sources and rule not in seen:
        seen.add(rule)
        code = sources[rule]["code"]
        found = list(DIRECTIVE.finditer(code))
        for m, after in zip(found, found[1:] + [None]):
            if m.group(1) == name:
                return code[m.end():after.start() if after else len(code)]
        rule = sources[rule].get("base")
    return ""


def _message(code):
    try:
        text = ast.literal_eval(f"({code.strip()}\n)")
    except (ValueError, SyntaxError):                   # an f-string or a function: only known when it runs
        return ""
    return text if isinstance(text, str) else ""


def _pattern(template):
    """(regex, fixed characters) for a string with {wildcards} in it, or None."""
    try:
        parts = list(string.Formatter().parse(" ".join(template.split())))
    except ValueError:
        return None
    if not parts:
        return None
    regex = "".join(re.escape(text) + (".*" if field is not None else "") for text, field, _, _ in parts)
    return re.compile(regex), sum(len(text) for text, *_ in parts)
