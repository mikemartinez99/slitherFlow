"""Which rule a job belongs to when the log doesn't say.

For a rule with a `message:`, Snakemake logs this in place of the block that names the rule:

    Job 2: Trimming a reads with cutadapt.
    Reason: Missing output files: trim_a.txt

    names = MessageRules(rule_sources(project))
    names.rule_for("Trimming a reads with cutadapt.", ["trim_a.txt"])      # "trim", or None if it can't tell

The rule is the one whose `message:` could read like that and whose `output:` could be those files. Both are needed:
two rules may share a message, and a job isn't always run for a missing file.

The log leaves out the job's wildcards too, for the filter:

    names.wildcards("trim", "Trimming a reads with cutadapt.", ["trim_a.txt"])      # {"wildcards": "s=a"}

They are read from the missing files, matched to the rule's `output:` as Snakemake does it, else from the message.
"""
import ast
import re
import string

from ..scan.files import DIRECTIVES

DIRECTIVE = re.compile(r"^[ \t]+(%s)[ \t]*:" % "|".join(sorted(DIRECTIVES)), re.M)
WILDCARD = re.compile(r"\{\s*(\w+)\s*(?:,\s*((?:[^{}]|\{\d+(?:,\d*)?\})*))?\}")   # {sample} or {sample,regex}
SAID = re.compile(r"\{wildcards(?:\.(\w+)|\[(\w+)\])\}|\{[^{}]*\}")               # in a message, or any other field
ONE_FILE = {"temp", "protected", "directory", "touch", "ensure", "pipe", "service", "report", "repeat", "local"}
STRING = re.compile(r"""(?<![A-Za-z])[rR]?("[^"\n]*"|'[^'\n]*')""")


class MessageRules:
    def __init__(self, sources):
        self.sources, self.found = sources, {}          # rule -> [output patterns], message pattern: with wildcards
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

    def wildcards(self, rule, text, missing=()):
        """{"wildcards": "a=1, b=2"} of a job of `rule`, written as the log does; with "partial" when they come from
        the message, which may not have them all. {} if they can't be told."""
        if rule not in self.sources:
            return {}
        if rule not in self.found:
            limits = _limits(_directive(self.sources, rule, "wildcard_constraints"))
            outputs = [_capture(t, WILDCARD, limits) for t in _templates(_directive(self.sources, rule, "output"))]
            self.found[rule] = ([o for o in outputs if o],
                                _capture([_message(_directive(self.sources, rule, "message"))], SAID, {}))
        outputs, message = self.found[rule]
        said = _agreed(message, " ".join(text.split())) if message else {}
        best, most = [], 0
        for output in outputs:
            for name in missing:
                values = _agreed(output, name)
                if not values or any(values.get(k, v) != v for k, v in said.items()):
                    continue
                fits = sum(any(_fits(o, m, values) for o in outputs) for m in missing)
                if fits > most:
                    best, most = [], fits
                if fits == most and values not in best:
                    best.append(values)
        values = best[0] if len(best) == 1 else said
        all_known = len(best) == 1 and all(set(groups) <= set(values) for *_, groups in outputs)
        return {"wildcards": ", ".join(f"{k}={v}" for k, v in values.items()),
                **({} if all_known else {"partial": True})} if values else {}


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


def _templates(code):
    """The files an `output:` names, each as a list of its text and None for a part only known when it runs. Strings
    in a call that makes other names of them (expand, multiext) are left out."""
    try:
        call = ast.parse(f"f({code.strip()}\n)", mode="eval").body
    except (ValueError, SyntaxError):
        return []
    todo, out = [*call.args, *(k.value for k in call.keywords)], []
    while todo:
        node = todo.pop(0)
        if isinstance(node, (ast.List, ast.Tuple)):
            todo += node.elts
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in ONE_FILE:
                todo += node.args[:1]
        else:
            out.append(_parts(node))
    return out


def _parts(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, ast.JoinedStr):
        return [p for v in node.values for p in _parts(v)]
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _parts(node.left) + _parts(node.right)
    return [None]


def _limits(code):
    """The regexes of a rule's `wildcard_constraints:`, where they are written out."""
    try:
        call = ast.parse(f"f({code.strip()}\n)", mode="eval").body
    except (ValueError, SyntaxError):
        return {}
    return {k.arg: k.value.value for k in call.keywords
            if isinstance(k.value, ast.Constant) and isinstance(k.value.value, str)}


def _capture(template, field, limits):
    """(regex, the same but lazy or None, {wildcard: its group}) for a template (see _templates), or None if it has no
    wildcards. Like Snakemake's, a wildcard takes all it can. With parts that aren't known, how much that is can't be
    told, so there is a lazy regex to compare with."""
    exact, groups, regexes = field is WILDCARD and None not in template, {}, []
    for lazy in ("", "?"):
        groups, regex = {}, ""
        for text in template:
            if text is None:
                regex += ".*" + lazy
                continue
            text, at = " ".join(text.split()) if field is SAID else text, 0
            for m in field.finditer(text):
                regex += re.escape(text[at:m.start()])
                name, at = m.group(1) or (m.group(2) if field is SAID else None), m.end()
                if not name:
                    regex += ".*" + lazy
                elif name in groups:
                    regex += f"(?P={groups[name]})"
                else:
                    groups[name] = f"w{len(groups)}"
                    limit = (m.group(2) if field is WILDCARD else None) or limits.get(name)
                    regex += f"(?P<{groups[name]}>{limit or '.+' + lazy})"
            regex += re.escape(text[at:])
        try:
            regexes.append(re.compile(regex))
        except re.error:                                # a constraint Python can't read on its own
            return None
    return (regexes[0], None if exact else regexes[1], groups) if groups else None


def _agreed(pattern, text):
    """{wildcard: value} for `text`; where the regexes differ on a value, it is left out."""
    greedy, lazy, groups = pattern
    m = greedy.fullmatch(text)
    if not m:
        return {}
    other = lazy.fullmatch(text) if lazy else m
    return {name: m.group(g) for name, g in groups.items() if other and other.group(g) == m.group(g)}


def _fits(pattern, text, values):
    """Whether `text` could be this output of the job with these wildcards."""
    got = _agreed(pattern, text)
    return bool(got) and all(values.get(k) == v for k, v in got.items())
