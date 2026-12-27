"""What each line of a file does, for showing the English right on the code.

Every fact already knows its line. This turns a module's facts around: line
number -> sentences. The language server (`lsp.py`) shows them.
"""
from __future__ import annotations

from .model import (Module, Function, CHANGES, READS, STOPS, THROWS, PANICS, ERRORS, LOOPS, ALLOCATES,
                    FREES, LOCKS, IO, UNSAFE, CALLS, NUMBERS, RETURNS, DEBUG, DEFERS)
from .render import _cap, _join, param_line, self_line

# most important first: the order in a hover, and which one becomes the end-of-line note
ORDER = [PANICS, THROWS, ERRORS, STOPS, LOCKS, ALLOCATES, IO, UNSAFE, FREES, LOOPS, CHANGES,
         DEFERS, DEBUG, RETURNS, READS, CALLS, NUMBERS]
WARN = {LOCKS, ALLOCATES, IO, PANICS, THROWS, UNSAFE}
# too obvious or too many to print on every line; they are still in the hover
HOVER_ONLY = {DEBUG, RETURNS, READS, CALLS, NUMBERS}


def _on_lines(fn: Function) -> dict[int, dict[str, list[str]]]:
    out: dict[int, dict[str, list[str]]] = {}
    for f in fn.facts:
        for line, text in [(f.line, f.text)] + [(a[0], a[1]) for a in f.also]:
            if line:
                texts = out.setdefault(line, {}).setdefault(f.kind, [])
                if text not in texts:
                    texts.append(text)
    return out


def _sentences(kind: str, texts: list[str], fn: Function) -> list[str]:
    if kind == CHANGES:
        return [("Sets up " if fn.kind == "constructor" else "Changes ") + _join(texts)]
    if kind == READS:
        return ["Looks at " + _join(texts)]
    if kind == RETURNS:
        return ["Gives back " + " or ".join(texts)]
    if kind == CALLS:
        return ["Uses " + _join([f"`{t}`" for t in texts])]
    if kind == NUMBERS:
        return ["Fixed numbers: " + ", ".join(texts)]
    return [_cap(t) for t in texts]


def summary(fn: Function) -> list[str]:
    """The function in a few lines, for a hover on its first line."""
    out = [f"**{fn.qualname}** (lines {fn.start_line}–{fn.end_line})", ""]
    takes = [x for x in [self_line(fn)] + [param_line(fn, p) for p in fn.params] if x]
    if takes:
        out += ["Takes in:"] + takes + [""]
    if fn.returns_en:
        out += [f"Gives back: {fn.returns_en}", ""]
    changes = list(dict.fromkeys(f.text for f in fn.of(CHANGES)))
    if fn.kind != "constructor":
        out += ["Changes " + (_join(changes) if changes else "nothing outside itself"), ""]
    risks = [f"- ⚠ {_cap(f.text)} (line {f.line})" for k in ORDER if k in WARN for f in fn.of(k)]
    if risks:
        out += ["Watch out:"] + list(dict.fromkeys(risks))
    return out


def hovers(m: Module) -> dict[int, str]:
    """Line number -> Markdown."""
    out: dict[int, list[str]] = {}
    for fn in m.functions:
        for line, kinds in _on_lines(fn).items():
            rows = out.setdefault(line, [])
            for k in ORDER:
                for s in _sentences(k, kinds[k], fn) if k in kinds else []:
                    row = f"- {'⚠ ' if k in WARN else ''}{s}"
                    if row not in rows:
                        rows.append(row)
    for fn in m.functions:
        here = out.get(fn.start_line, [])
        out[fn.start_line] = summary(fn) + ([""] + ["On this line:"] + here if here else [])
    return {n: "\n".join(["**OpenPlain**, line " + str(n), ""] + rows) for n, rows in out.items() if rows}


def hints(m: Module, limit: int = 90) -> dict[int, str]:
    """Line number -> one short note for the end of the line."""
    out: dict[int, str] = {}
    rank: dict[int, int] = {}
    for fn in m.functions:
        for line, kinds in _on_lines(fn).items():
            for i, k in enumerate(ORDER):
                if k not in kinds or k in HOVER_ONLY:
                    continue
                if i < rank.get(line, len(ORDER)):
                    s = ("⚠ " if WARN & kinds.keys() else "") + _sentences(k, kinds[k], fn)[0].replace("`", "")
                    out[line] = s if len(s) <= limit else s[:limit - 1].rstrip() + "…"
                    rank[line] = i
                break
    return out
