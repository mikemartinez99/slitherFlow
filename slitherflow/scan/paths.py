"""Work out which files a rule's `input:` and `output:` could name, without running any code, and whether two rules
could be talking about the same file.

`PathFinder.values(expression)` gives everything an expression could be, as a set of

- path patterns: strings, in which {sample} is a wildcard and ANY stands for text that can't be worked out;
- references to another rule's output: ("rule", name) tuples.
"""
import ast
import itertools
import re
import string
import sys

ANY = "\x00"                     # stands for any text we can't work out (config values, sample sheet lookups)
MAX_VALUES = 64                  # cap on the patterns one expression can expand to

# functions that wrap a path without changing which file it names
PASS_THROUGH = {"directory", "temp", "temporary", "protected", "ancient", "touch", "pipe", "service", "ensure",
                "report", "local", "unpack", "str", "storage", "update", "before_update", "lookup", "expand"}


def strings(values):
    return {v for v in values if isinstance(v, str)}


def combinations(choices):
    """Every way to pick one from each of `choices`, up to MAX_VALUES."""
    return itertools.islice(itertools.product(*choices), MAX_VALUES)


def union(sets):
    return set().union(*sets)


class PathFinder:
    """`known` in the methods below is {name: values} for a helper function's own variables. `active` holds the
    variables and functions being worked out, so that one defined in terms of itself doesn't go on for ever."""

    def __init__(self, workflow):
        self.workflow = workflow
        self.variables = {}                          # name -> its values, once worked out

    def values(self, node, known=None, active=()):
        # one method for each kind of syntax: a `"..."` goes to _Constant, a `[...]` to _List, and so on
        method = getattr(self, "_" + type(node).__name__, None)
        found = method(node, known or {}, active) if method else set()
        return set(itertools.islice(found, MAX_VALUES))

    def _all(self, nodes, known, active):
        return union(self.values(node, known, active) for node in nodes)

    # ---- plain values ----------------------------------------------------------------------------------------------

    def _Constant(self, node, known, active):
        return {node.value} if isinstance(node.value, str) else set()

    def _JoinedStr(self, node, known, active):       # f"..."
        parts = [{str(part.value)} if isinstance(part, ast.Constant)
                 else strings(self.values(part.value, known, active)) or {ANY} for part in node.values]
        return {"".join(texts) for texts in combinations(parts)}

    def _Name(self, node, known, active):
        name = node.id
        if name in known:
            return known[name]
        if name in active:
            return set()
        if name not in self.workflow.variables and name in self.workflow.functions:
            return self.call_function(name, [], [], known, active)         # `input: get_input`
        if name not in self.variables:
            self.variables[name] = self._all(self.workflow.variables.get(name, []), {}, active + (name,))
        return self.variables[name]

    # ---- things made of other things: whatever any part could be ---------------------------------------------------

    def _List(self, node, known, active):
        return self._all(node.elts, known, active)

    _Tuple = _Set = _List

    def _Dict(self, node, known, active):
        return self._all(node.values, known, active)

    _BoolOp = _Dict                                  # a or b

    def _IfExp(self, node, known, active):
        return self._all([node.body, node.orelse], known, active)

    def _ListComp(self, node, known, active):
        return self.values(node.elt, known, active)

    _SetComp = _GeneratorExp = _ListComp

    def _Starred(self, node, known, active):
        return self.values(node.value, known, active)

    def _Lambda(self, node, known, active):
        return self.values(node.body, known, active)

    def _BinOp(self, node, known, active):
        left, right = self.values(node.left, known, active), self.values(node.right, known, active)
        if isinstance(node.op, ast.Mod):             # "x/%s.bam" % sample
            return left
        if not isinstance(node.op, ast.Add):
            return set()
        lists = (ast.List, ast.Tuple, ast.ListComp)
        if isinstance(node.left, lists) or isinstance(node.right, lists) or not (left and right):
            return left | right
        return {a + b for a, b in combinations([strings(left), strings(right)])}

    # ---- references to rules, and calls ----------------------------------------------------------------------------

    def _Attribute(self, node, known, active):
        found = self.rule_reference(node, active)
        return set() if found is None else found

    def _Subscript(self, node, known, active):
        found = self.rule_reference(node, active)
        return self.values(node.value, known, active) if found is None else found

    def _Call(self, node, known, active):
        found = self.rule_reference(node, active)
        return self.call(node, known, active) if found is None else found

    def rule_reference(self, node, active):
        """The values of rules.x.output..., checkpoints.x.get(...).output... or rules.x.input...; None if `node` isn't
        one of those."""
        parts = attribute_chain(node)
        if len(parts) < 3 or parts[0] not in ("rules", "checkpoints"):
            return None
        rule = parts[1]
        if "output" in parts[2:]:
            return {("rule", rule)}
        if parts[0] != "rules" or parts[2] != "input":
            return None
        key = ("rules", rule, "input")               # whatever that rule reads
        if rule not in self.workflow.rules or key in active:
            return set()
        return self._all(self.workflow.rules[rule].inputs, {}, active + (key,))

    def call(self, node, known, active):
        function = node.func
        is_method = isinstance(function, ast.Attribute)
        name = function.attr if is_method else function.id if isinstance(function, ast.Name) else None
        args = [self.values(arg, known, active) for arg in node.args]
        if name == "expand" and args:
            return self.expand(args[0], node.keywords, known, active)
        if name in PASS_THROUGH:
            return args[0] if args else set()
        if name == "format" and is_method:           # "x/{sample}.bam".format(sample=s) still names the same files
            return self.values(function.value, known, active)
        if name == "multiext" and args:
            endings = union(args[1:]) if len(args) > 1 else {""}
            return {path + end for path in strings(args[0]) for end in strings(endings)}
        if name == "join" and is_method and args:    # os.path.join(a, b, ...)
            return {"/".join(parts) for parts in combinations([strings(arg) or {ANY} for arg in args])}
        if name in self.workflow.functions and name not in active:
            return self.call_function(name, args, node.keywords, known, active)
        return union(args)                           # unknown function: whatever went into it

    def expand(self, patterns, keywords, known, active):
        """expand("model/{name}.parquet", name=["nodes", "edges"]): fill in every combination of the keyword
        values we can work out (as `product` does; `zip` gives a subset of these). A keyword we can't work out
        (config, sample sheet), or a {field} with no keyword, stays a wildcard; {{x}} becomes the wildcard {x}."""
        choices = {}
        for keyword in keywords:
            if keyword.arg not in (None, "allow_missing"):
                values = strings(self.values(keyword.value, known, active))
                if values:
                    choices[keyword.arg] = sorted(values)
        found = set()
        for pattern in patterns:
            try:
                parts = list(string.Formatter().parse(pattern))
            except (TypeError, ValueError):          # a rule reference, or not a format string: keep it as it is
                found.add(pattern)
                continue
            fields = sorted({name for _, name, _, _ in parts if name in choices})
            for combination in combinations([choices[name] for name in fields]):
                found.add(fill_in(parts, dict(zip(fields, combination))))
        return found

    def call_function(self, name, args, keywords, known, active):
        """What a helper function defined in the project could return, given what its arguments could be
        (arguments we don't know become ANY)."""
        inside = active + (name,)
        found = set()
        for function in self.workflow.functions[name]:
            params = [arg.arg for arg in function.args.args]
            defaults = function.args.defaults
            local = {param: {ANY} for param in params}
            for param, default in zip(params[len(params) - len(defaults):], defaults):
                local[param] = self.values(default, known, active) or {ANY}
            for param, values in zip(params, args):
                local[param] = values or {ANY}
            for keyword in keywords:
                if keyword.arg in params:
                    local[keyword.arg] = self.values(keyword.value, known, active) or {ANY}
            assigned = assignments(function, params)
            for _ in range(2):                       # twice, so a variable built from another picks up its values
                for variable, expressions in assigned.items():
                    local[variable] = self._all(expressions, local, inside) or {ANY}
            for node in ast.walk(function):
                if isinstance(node, ast.Return) and node.value is not None:
                    found |= self.values(node.value, local, inside)
        return found


def assignments(function, params):
    """{variable: [every value assigned to it]} inside a function: `x = ...`, `x += ...`, `x["key"] = ...`,
    `x.append(...)` and `x.extend(...)`. Its parameters are left out."""
    found = {}

    def note(target, values):
        if isinstance(target, ast.Name) and target.id not in params:
            found.setdefault(target.id, []).extend(values)

    for node in ast.walk(function):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("append", "extend"):
            note(node.func.value, node.args)
        elif isinstance(node, (ast.Assign, ast.AugAssign)):
            for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                note(target.value if isinstance(target, ast.Subscript) else target, [node.value])
    return found


def attribute_chain(node):
    """['rules', 'x', 'output'] for rules.x.output[0], rules.x.output and the like; [] for anything else."""
    parts = []
    while not isinstance(node, ast.Name):
        if isinstance(node, ast.Attribute):
            parts.append(node.attr)
            node = node.value
        elif isinstance(node, ast.Subscript):
            node = node.value
        elif isinstance(node, ast.Call):
            node = node.func
        else:
            return []
    return [node.id] + parts[::-1]


def fill_in(parts, values):
    """A format string, as string.Formatter().parse gives it, with the fields in `values` filled in and the others
    left as wildcards."""
    text = ""
    for literal, field, spec, _ in parts:
        text += literal                              # Formatter has already turned {{ }} into { }
        if field is None:
            continue
        if field not in values:
            text += "{" + field + "}"
            continue
        try:
            text += format(values[field], spec or "")
        except ValueError:
            text += values[field]
    return text


# ==== Could two patterns name the same file? ========================================================================

WILDCARD = r"\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}"        # {sample} or {sample,[a-z]{2}}
UNKNOWN_RE = re.compile(f"({WILDCARD}|{ANY}+)")


def tokens(pattern):
    """A path pattern as a tuple of literal characters, with None for each wildcard or unknown stretch."""
    out = []
    for k, piece in enumerate(UNKNOWN_RE.split(pattern)):
        if k % 2 == 0:                               # split() alternates the text between with what it split on
            out.extend(piece)
        elif not out or out[-1] is not None:
            out.append(None)
    return tuple(out)


def literal_length(toks):
    return sum(1 for t in toks if t is not None)


def can_match_same_file(p, q):
    """Is there a file name that both patterns match? None = any text without a /, as in a glob's *."""
    n, m = len(p), len(q)
    memo = {}

    def go(i, j):
        if (i, j) in memo:
            return memo[i, j]
        if i == n and j == m:
            r = True
        elif i < n and p[i] is None:          # a wildcard takes nothing more, or one more character (not a /)
            r = go(i + 1, j) or (j < m and q[j] != "/" and go(i, j + 1))
        elif j < m and q[j] is None:
            r = go(i, j + 1) or (i < n and p[i] != "/" and go(i + 1, j))
        else:
            r = i < n and j < m and p[i] == q[j] and go(i + 1, j + 1)
        memo[i, j] = r
        return r

    limit = sys.getrecursionlimit()
    sys.setrecursionlimit(max(limit, (n + m) * 2 + 100))
    try:
        return go(0, 0)
    finally:
        sys.setrecursionlimit(limit)
