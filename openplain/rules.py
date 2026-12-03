"""Rules written in plain English, checked against the code.

This is the part that lets a person own the code without reading it: you
write what must stay true, an AI can change the code however it likes, and
`openplain check` tells you whether your rules still hold.

A rule that OpenPlain does not understand is reported as UNCLEAR and
counts as a failure. It never silently passes.
"""
from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass, field

from .model import (Module, Function, CHANGES, ALLOCATES, LOCKS, IO, PANICS, THROWS, ERRORS,
                    UNSAFE, CALLS)

HELP = """Rule forms OpenPlain understands (one per line, # starts a comment):
  <function> must be real-time safe          (no memory allocation, locks, I/O or crashes)
  <function> must not allocate memory
  <function> must not lock
  <function> must not do I/O                 (files, console, network)
  <function> must not crash                  (panic, abort, assert, throw)
  <function> must not fail                   (crash, throw, or hand back an error)
  <function> must not change anything
  <function> must not change <a>, <b> and <c>
  <function> only changes <a>, <b> and <c>
  <function> must not call <name>
  <function> must not use unsafe code
  <function> must exist
  <function> must stay under <N> lines
<function> can be a name (process), a full name (Limiter.process), a pattern
(*.process, *process*) or "every function". "never", "should not" and
"must never" all mean "must not"."""

_VERB_FIX = {"allocates": "allocate", "locks": "lock", "changes": "change", "calls": "call",
             "crashes": "crash", "throws": "throw", "panics": "panic", "fails": "fail",
             "does": "do", "prints": "print", "uses": "use", "touches": "touch",
             "takes": "take", "waits": "wait", "aborts": "abort", "blocks": "block"}

PATTERNS = [
    (r"^(?P<fn>.+?) (?:must be|is) real-?time[- ]safe$", "realtime"),
    (r"^(?P<fn>.+?) must not (?:allocate|allocate memory|use the heap|allocate any memory)$", "no_alloc"),
    (r"^(?P<fn>.+?) must not (?:lock|take (?:a )?locks?|use locks|wait on (?:a )?locks?|block)$", "no_lock"),
    (r"^(?P<fn>.+?) must not (?:do (?:any )?i/?o|do file or console i/?o|touch files|print|use files|"
     r"use the network|read or write files)$", "no_io"),
    (r"^(?P<fn>.+?) must not (?:crash|panic|throw|abort)$", "no_crash"),
    (r"^(?P<fn>.+?) must not fail$", "no_fail"),
    (r"^(?P<fn>.+?) must not change anything$", "pure"),
    (r"^(?P<fn>.+?) must not change (?P<arg>.+)$", "no_change"),
    (r"^(?P<fn>.+?) (?:must only change|may only change|only changes|can only change|changes only) (?P<arg>.+)$", "only_changes"),
    (r"^(?P<fn>.+?) must not call (?P<arg>.+)$", "no_call"),
    (r"^(?P<fn>.+?) must not use unsafe(?: code| blocks)?$", "no_unsafe"),
    (r"^(?P<fn>.+?) must exist$", "exists"),
    (r"^(?P<fn>.+?) must (?:stay|be) (?:under|shorter than) (?P<arg>\d+) lines(?: long)?$", "max_lines"),
]


@dataclass
class Result:
    rule: str
    status: str                  # KEPT | BROKEN | UNCLEAR
    details: list[str] = field(default_factory=list)


def normalize(rule: str) -> str:
    s = rule.strip().rstrip(".").replace("`", "")
    s = " ".join(s.split())
    s = re.sub(r"\b(must never|should never|should not|shouldn't|must not|mustn't|may not|"
               r"cannot|can't|can not|never)\b", "must not", s, flags=re.I)
    s = re.sub(r"\bmust not must not\b", "must not", s, flags=re.I)

    def fix(m):
        w = m.group(2)
        return m.group(1) + _VERB_FIX.get(w.lower(), w)
    s = re.sub(r"(must not )(\w+)", fix, s, flags=re.I)
    return s


def _split_list(arg: str) -> list[str]:
    parts = re.split(r",|\band\b|\bor\b", arg)
    out = []
    for p in parts:
        p = p.strip()
        p = re.sub(r"^(its own|own|the contents of|contents of|the global|global|the|its)\s+", "", p, flags=re.I)
        p = re.sub(r"^(its own|own|the contents of|the)\s+", "", p, flags=re.I)
        p = p.replace("->", ".").replace("this.", "").replace("self.", "")
        if p:
            out.append(p)
    return out


def _touches(fact_key: str, name: str) -> bool:
    """Does a CHANGES fact key refer to the thing the user named?"""
    kind, _, target = fact_key.split("@")[0].partition(":")
    name_l = name.lower()
    t = target.lower()
    if t == name_l:
        return True
    if "." in t:
        parent, child = t.split(".", 1)
        return name_l in (parent, child)
    return False


def select(modules: list[Module], selector: str) -> list[tuple[Module, Function]]:
    sel = selector.strip()
    if sel.lower() in ("every function", "all functions", "everything", "every method", "*"):
        sel = "*"
    file_part = None
    if ":" in sel and not sel.startswith("*") and "::" not in sel:
        file_part, sel = sel.split(":", 1)
    sel_l = sel.lower().replace("::", ".")
    out = []
    for m in modules:
        if file_part and not (m.path == file_part or m.path.endswith("/" + file_part)):
            continue
        for f in m.functions:
            q = f.qualname.lower().replace("::", ".")
            if fnmatch.fnmatch(q, sel_l) or fnmatch.fnmatch(f.name.lower(), sel_l):
                out.append((m, f))
    return out


def _where(fn: Function, m: Module, facts) -> list[str]:
    out = []
    for x in sorted(facts, key=lambda f: f.line):
        text = ("changes " + x.text) if x.kind == CHANGES else x.text
        code = f" — `{x.code}`" if x.code and x.code not in text else ""
        out.append(f"{m.path}:{x.line} `{fn.qualname}`: {text}{code}")
    return out


def check_rule(rule: str, modules: list[Module]) -> Result:
    norm = normalize(rule)
    for pat, kind in PATTERNS:
        m = re.match(pat, norm, flags=re.I)
        if not m:
            continue
        sel = m.group("fn")
        arg = m.groupdict().get("arg")
        targets = select(modules, sel)
        if not targets:
            return Result(rule, "BROKEN", [f"no function matches `{sel}`"])
        if kind == "exists":
            return Result(rule, "KEPT", [f"found {f.qualname} in {mod.path}" for mod, f in targets])
        bad: list[str] = []
        for mod, fn in targets:
            if kind == "realtime":
                bad += _where(fn, mod, [x for x in fn.facts if x.kind in (ALLOCATES, LOCKS, IO, PANICS, THROWS)])
            elif kind == "no_alloc":
                bad += _where(fn, mod, fn.of(ALLOCATES))
            elif kind == "no_lock":
                bad += _where(fn, mod, fn.of(LOCKS))
            elif kind == "no_io":
                bad += _where(fn, mod, fn.of(IO))
            elif kind == "no_crash":
                bad += _where(fn, mod, fn.of(PANICS) + fn.of(THROWS))
            elif kind == "no_fail":
                bad += _where(fn, mod, fn.of(PANICS) + fn.of(THROWS) + fn.of(ERRORS))
            elif kind == "no_unsafe":
                bad += _where(fn, mod, fn.of(UNSAFE))
            elif kind == "pure":
                bad += _where(fn, mod, fn.of(CHANGES))
            elif kind == "no_change":
                names = _split_list(arg)
                bad += _where(fn, mod, [c for c in fn.of(CHANGES) if any(_touches(c.key, n) for n in names)])
            elif kind == "only_changes":
                names = _split_list(arg)
                if [n.lower() for n in names] == ["nothing"]:
                    names = []
                bad += _where(fn, mod, [c for c in fn.of(CHANGES) if not any(_touches(c.key, n) for n in names)])
            elif kind == "no_call":
                names = _split_list(arg)
                hits = []
                for c in fn.of(CALLS):
                    last = c.text.replace("::", ".").replace("->", ".").split(".")[-1]
                    if any(fnmatch.fnmatch(c.text.lower(), n.lower()) or fnmatch.fnmatch(last.lower(), n.lower())
                           for n in names):
                        hits.append(c)
                bad += [f"{mod.path}:{c.line} `{fn.qualname}`: calls `{c.text}`" for c in hits]
            elif kind == "max_lines":
                n = fn.end_line - fn.start_line + 1
                if n >= int(arg):
                    bad.append(f"{mod.path}:{fn.start_line} `{fn.qualname}`: is {n} lines long")
        checked = ", ".join(sorted({f.qualname for _, f in targets}))
        if bad:
            return Result(rule, "BROKEN", bad)
        return Result(rule, "KEPT", [f"checked: {checked}"])
    return Result(rule, "UNCLEAR", ["OpenPlain does not understand this rule yet (run `openplain rules` for the list)"])


def load_rules(path: str) -> list[str]:
    rules = []
    with open(path, encoding="utf8") as fh:
        for raw in fh:
            line = raw.split("#", 1)[0].strip()
            if line.startswith("- "):
                line = line[2:]
            if line:
                rules.append(line)
    return rules


def check(rules: list[str], modules: list[Module]) -> tuple[str, bool]:
    results = [check_rule(r, modules) for r in rules]
    icon = {"KEPT": "✔ KEPT   ", "BROKEN": "✘ BROKEN ", "UNCLEAR": "? UNCLEAR"}
    lines = ["# Rule check", ""]
    for r in results:
        lines.append(f"{icon[r.status]}  {r.rule}")
        for d in r.details:
            lines.append(f"             {d}")
    kept = sum(r.status == "KEPT" for r in results)
    lines.append("")
    lines.append(f"{kept} of {len(results)} rules kept.")
    ok = all(r.status == "KEPT" for r in results)
    return "\n".join(lines) + "\n", ok
