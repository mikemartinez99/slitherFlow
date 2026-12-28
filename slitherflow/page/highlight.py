"""Snakemake code as colored, wrapping HTML."""
import re
from html import escape

from ..scan.files import DIRECTIVES

TOKEN_RE = re.compile(
    r'(?P<comment>#[^\n]*)'
    r'|(?P<string>[rRfFbBuU]{0,2}(?:"""[\s\S]*?"""|\'\'\'[\s\S]*?\'\'\'|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'))'
    r'|^(?P<rule>\s*(?:rule|checkpoint|use\s+rule))\b'
    r'|^(?P<dindent>\s+)(?P<directive>[A-Za-z_]\w*)(?=\s*:)', re.M)


SPAN_RE = re.compile(r'<span class="(\w+)">|</span>')


def wrapped(code_html):
    """Code (as HTML from `highlight`) laid out to wrap: each line is a block whose wrapped part is indented past
    the line's own indent. The leading spaces and the line breaks are kept, hidden, so copying the code gives it
    back exactly as written. A highlight that runs over several lines (a multi-line string) is closed at the end
    of each line and opened again on the next."""
    out, open_cls = [], None
    lines = code_html.split("\n")
    for k, line in enumerate(lines):
        reopen = f'<span class="{open_cls}">' if open_cls else ""
        indent = len(line) - len(line.lstrip(" "))     # in a multi-line string too: the spaces are text either way
        for m in SPAN_RE.finditer(line):
            open_cls = m.group(1)                   # None after a </span>; highlight's spans don't nest
        body = (f'<span class="sf-ind">{" " * indent}</span>' if indent else "") + reopen + line[indent:] + \
            ("</span>" if open_cls else "") + ('<span class="sf-ind">\n</span>' if k < len(lines) - 1 else "")
        out.append(f'<span class="sf-ln" style="--i:{indent}ch">{body}</span>')
    return "".join(out)


def highlight(code):
    """Snakemake code as HTML, with comments, strings, `rule` and directive names (`input:`, `shell:` ...) marked
    for coloring."""
    out, pos = [], 0
    for m in TOKEN_RE.finditer(code):
        out.append(escape(code[pos:m.start()], quote=False))
        if m.group("comment"):
            out.append(f'<span class="c">{escape(m.group(), quote=False)}</span>')
        elif m.group("string"):
            out.append(f'<span class="s">{escape(m.group(), quote=False)}</span>')
        elif m.group("rule"):
            out.append(f'<span class="k">{escape(m.group(), quote=False)}</span>')
        elif m.group("directive") in DIRECTIVES:
            out.append(escape(m.group("dindent")) + f'<span class="k">{m.group("directive")}</span>')
        else:
            out.append(escape(m.group(), quote=False))
        pos = m.end()
    out.append(escape(code[pos:], quote=False))
    return "".join(out)
