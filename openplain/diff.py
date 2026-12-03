"""Compare two versions of the code and say what changed, in plain English.

This compares *behaviour facts*, not text. Moving code around, renaming a
local variable or reformatting does not show up. A new lock, a new way to
fail, or a changed limit does.
"""
from __future__ import annotations

from .model import (Module, Function, CHANGES, READS, STOPS, THROWS, PANICS, ERRORS, LOOPS,
                    ALLOCATES, FREES, LOCKS, IO, UNSAFE, CALLS, NUMBERS, RETURNS, DEBUG, DEFERS)

WARN = {ALLOCATES, LOCKS, IO, PANICS, THROWS, UNSAFE}

ADDED = {
    CHANGES: "now changes {t}",
    READS: "now looks at {t}",
    STOPS: "new early stop: {t}",
    THROWS: "new way to fail: {t}",
    PANICS: "new way to crash: {t}",
    ERRORS: "new error path: {t}",
    LOOPS: "new loop: {t}",
    ALLOCATES: "now {t}",
    FREES: "now {t}",
    LOCKS: "now {t}",
    IO: "now touches {t}",
    UNSAFE: "now {t}",
    CALLS: "now uses `{t}`",
    RETURNS: "can now give back {t}",
    DEBUG: "new debug-only check: {t}",
    DEFERS: "now {t}",
}
REMOVED = {
    CHANGES: "no longer changes {t}",
    READS: "no longer looks at {t}",
    STOPS: "no longer stops early when: {t}",
    THROWS: "no longer fails this way: {t}",
    PANICS: "no longer crashes this way: {t}",
    ERRORS: "error path removed: {t}",
    LOOPS: "loop removed: {t}",
    ALLOCATES: "no longer {t}",
    FREES: "no longer {t}",
    LOCKS: "no longer {t}",
    IO: "no longer touches {t}",
    UNSAFE: "no longer {t}",
    CALLS: "no longer uses `{t}`",
    RETURNS: "no longer gives back {t}",
    DEBUG: "debug-only check removed: {t}",
    DEFERS: "no longer {t}",
}
ORDER = [LOCKS, ALLOCATES, IO, PANICS, THROWS, ERRORS, UNSAFE, STOPS, CHANGES, LOOPS, RETURNS,
         NUMBERS, FREES, DEFERS, DEBUG, READS, CALLS]


def _index(modules: list[Module], by_path: bool) -> dict[str, tuple[Module, Function]]:
    out = {}
    for m in modules:
        for f in m.functions:
            out[f"{m.path}::{f.qualname}" if by_path else f.qualname] = (m, f)
    return out


def _sig(f: Function) -> list[str]:
    return [f"{p.name}:{p.type}" for p in f.params]


def diff_function(old: Function, new: Function) -> list[str]:
    out: list[str] = []
    # signature
    op = {p.name: p for p in old.params}
    np_ = {p.name: p for p in new.params}
    for n in np_:
        if n not in op:
            out.append(f"takes a new input `{n}` ({np_[n].type_en or np_[n].type or 'no type'})")
        elif op[n].type != np_[n].type:
            out.append(f"input `{n}` changed type: `{op[n].type}` → `{np_[n].type}`")
        elif op[n].can_change != np_[n].can_change:
            out.append(f"input `{n}` is {'now' if np_[n].can_change else 'no longer'} allowed to be changed")
    for n in op:
        if n not in np_:
            out.append(f"no longer takes `{n}`")
    if old.returns != new.returns:
        out.append(f"gives back a different type: `{old.returns or 'nothing'}` → `{new.returns or 'nothing'}`")
    if old.self_mode != new.self_mode and old.self_mode and new.self_mode:
        out.append(f"access to itself changed: {old.self_mode} → {new.self_mode}")
    if old.public != new.public and old.public is not None and new.public is not None:
        out.append("is now public" if new.public else "is no longer public")

    for kind in ORDER:
        ok = {f.key: f for f in old.of(kind)}
        nk = {f.key: f for f in new.of(kind)}
        added = [nk[k] for k in nk if k not in ok]
        removed = [ok[k] for k in ok if k not in nk]
        if kind == NUMBERS:
            if len(added) == 1 and len(removed) == 1:
                out.append(f"a fixed number changed: {removed[0].text} → {added[0].text} (line {added[0].line})")
            else:
                for f in added:
                    out.append(f"new fixed number: {f.text} (line {f.line})")
                for f in removed:
                    out.append(f"fixed number removed: {f.text}")
            continue
        if kind == CALLS:
            if added:
                out.append("now also uses " + ", ".join(f"`{f.text}`" for f in sorted(added, key=lambda f: f.line)))
            if removed:
                out.append("no longer uses " + ", ".join(f"`{f.text}`" for f in sorted(removed, key=lambda f: f.line)))
            continue
        for f in added:
            mark = "⚠ " if kind in WARN else ""
            out.append(f"{mark}{ADDED[kind].format(t=f.text)} (line {f.line})")
        for f in removed:
            out.append(REMOVED[kind].format(t=f.text))
    return out


def diff(old: list[Module], new: list[Module], by_path: bool = True) -> tuple[str, bool]:
    """Return (markdown, changed)."""
    lines = ["# What changed, in plain English", ""]
    changed = False

    # module level: constants and types
    om = {m.path: m for m in old} if by_path else {"": _merge(old)}
    nm = {m.path: m for m in new} if by_path else {"": _merge(new)}
    for path in sorted(set(om) | set(nm)):
        a, b = om.get(path), nm.get(path)
        sec = []
        if a is None:
            sec.append(f"- new file ({len(b.functions)} function(s))")
        elif b is None:
            sec.append("- file removed")
        else:
            for k in sorted(set(a.constants) | set(b.constants)):
                if k not in a.constants:
                    sec.append(f"- new fixed value `{k}` = {b.constants[k]}")
                elif k not in b.constants:
                    sec.append(f"- fixed value `{k}` removed (was {a.constants[k]})")
                elif a.constants[k] != b.constants[k]:
                    sec.append(f"- ⚠ fixed value `{k}` changed: {a.constants[k]} → {b.constants[k]}")
            at = {t.name: t for t in a.types}
            bt = {t.name: t for t in b.types}
            for tn in sorted(set(at) | set(bt)):
                if tn not in at:
                    sec.append(f"- new type `{tn}` holding " + ", ".join(f"`{f.name}`" for f in bt[tn].fields))
                elif tn not in bt:
                    sec.append(f"- type `{tn}` removed")
                else:
                    af = {f.name: f for f in at[tn].fields}
                    bf = {f.name: f for f in bt[tn].fields}
                    for fname in bf:
                        if fname not in af:
                            sec.append(f"- `{tn}` now also holds `{fname}` ({bf[fname].type_en or bf[fname].type})")
                        elif af[fname].type != bf[fname].type:
                            sec.append(f"- `{tn}.{fname}` changed type: `{af[fname].type}` → `{bf[fname].type}`")
                    for fname in af:
                        if fname not in bf:
                            sec.append(f"- `{tn}` no longer holds `{fname}`")
            for g in sorted(set(b.globals) - set(a.globals)):
                sec.append(f"- ⚠ new shared global variable `{g}`")
        if sec:
            changed = True
            lines.append(f"## {path or 'Data'}")
            lines.extend(sec)
            lines.append("")

    oi, ni = _index(old, by_path), _index(new, by_path)
    for key in sorted(set(oi) | set(ni), key=lambda k: (k not in ni, k)):
        if key not in oi:
            m, f = ni[key]
            changed = True
            lines.append(f"## {f.qualname} (new)")
            lines.append(f"New {f.kind} in {m.path}, line {f.start_line}.")
            warn = [x for x in f.facts if x.kind in WARN]
            for x in warn:
                lines.append(f"- ⚠ {x.text} (line {x.line})")
            lines.append("")
        elif key not in ni:
            changed = True
            lines.append(f"## {oi[key][1].qualname} (removed)")
            lines.append("")
        else:
            d = diff_function(oi[key][1], ni[key][1])
            if d:
                changed = True
                lines.append(f"## {ni[key][1].qualname}")
                lines.extend(f"- {x}" for x in d)
                lines.append("")
    if not changed:
        lines.append("Nothing changed in behaviour. (Formatting, comments, local names and line positions are ignored.)")
    return "\n".join(lines).rstrip() + "\n", changed


def _merge(mods: list[Module]) -> Module:
    m = Module(path="", language="")
    for x in mods:
        m.constants.update(x.constants)
        m.types.extend(x.types)
        m.globals.extend(x.globals)
        m.functions.extend(x.functions)
    return m
