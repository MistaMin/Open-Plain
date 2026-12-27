"""Write the shared model out as plain English (Markdown)."""
from __future__ import annotations

import re

from .model import (Module, Function, CHANGES, READS, STOPS, THROWS, PANICS, ERRORS, LOOPS,
                    ALLOCATES, FREES, LOCKS, IO, UNSAFE, CALLS, NUMBERS, RETURNS, DEBUG, DEFERS)
from .extract import LANG_NAMES

RISKY = (ALLOCATES, LOCKS, IO)
FAILS = (ERRORS, THROWS, PANICS)


def _lines(facts) -> str:
    ls = sorted({n for f in facts for n in [f.line] + [a[0] for a in f.also if a[1] == f.text] if n})
    if not ls:
        return ""
    return f"(line {ls[0]})" if len(ls) == 1 else "(lines " + ", ".join(map(str, ls)) + ")"


def _cap(s: str) -> str:
    return s[:1].upper() + s[1:] if s else s


def _join(items: list[str]) -> str:
    items = [i for i in items if i]
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def _changed_inside(fn: Function, pname: str) -> list[str]:
    out = []
    for f in fn.of(CHANGES):
        if f.key == f"param:{pname}":
            out.append("")
        elif f.key.startswith(f"param:{pname}."):
            out.append(f.key.split(".", 1)[1])
    return out


def param_line(fn: Function, p) -> str:
    raw = f" (`{p.type}`)" if p.type else ""
    what = p.type_en or "no type written"
    for tail in (" (it may change it)", " (it can change the caller's original)"):
        if what.endswith(tail):
            what = what[: -len(tail)]
    if what.startswith("`") and what.strip("`") == p.type:
        raw = ""
    s = f"- `{p.name}`: {what}{raw}."
    inside = _changed_inside(fn, p.name)
    if any(f.key == f"free:{p.name}" for f in fn.of(FREES)):
        s += " It frees it, so the caller must not use it afterwards."
    elif any(f.key == f"caller:{p.name}" for f in fn.of(CHANGES)):
        s += " It replaces the caller's original with a new value."
    elif inside:
        named = [x for x in inside if x]
        if named:
            s += " It changes " + _join([f"`{x}`" for x in sorted(set(named))]) + " inside it."
        else:
            s += " It changes what is in it."
    elif p.can_change or p.by_ref:
        s += " It is allowed to change it, but no change to it was found."
    return s


def self_line(fn: Function) -> str:
    own = sorted({f.key[4:].split("@")[0] for f in fn.of(CHANGES) if f.key.startswith("own:") and f.key != "own:*"})
    if fn.self_mode == "read-only":
        return "- itself, read only (it promised not to change its own fields)."
    if fn.self_mode == "takes itself over":
        return "- itself, taken over (the caller can't use it afterwards)."
    if fn.self_mode == "can change itself":
        if fn.kind == "constructor":
            return ""
        if own:
            return "- itself. It changes its own " + _join([f"`{x}`" for x in own]) + "."
        return "- itself. It is allowed to change its own fields, but no change was found."
    return ""


def render_function(fn: Function, lang: str) -> list[str]:
    out = []
    kind = {"method": "method", "constructor": "sets up a new " + (f"`{fn.owner}`" if fn.owner else "value"),
            "destructor": "cleans up", "function": "function"}.get(fn.kind, fn.kind)
    vis = "" if fn.public is None else (", public" if fn.public else ", internal")
    span = f"line {fn.start_line}" if fn.start_line == fn.end_line else f"lines {fn.start_line}–{fn.end_line}"
    out.append(f"### {fn.qualname}")
    out.append(f"*{kind}, {span}{vis}*")
    out.append("")

    takes = [param_line(fn, p) for p in fn.params]
    sl = self_line(fn)
    if sl:
        takes.insert(0, sl)
    out.append("**Takes in**" + (": nothing" if not takes else ""))
    out.extend(takes)
    out.append("")

    rets = fn.of(RETURNS)
    if fn.kind != "constructor" or fn.returns:
        en = fn.returns_en or ("nothing" if not rets else "a value (no type written)")
        raw = f" (`{fn.returns}`)" if fn.returns and not fn.returns_en.startswith("`") else ""
        out.append(f"**Gives back**: {en}{raw}")
        if len(rets) > 1 or (rets and en not in ("nothing",)):
            for r in sorted(rets, key=lambda f: f.line)[:6]:
                out.append(f"- {r.text} {_lines([r])}")
            if len(rets) > 6:
                out.append(f"- …and {len(rets) - 6} more")
        out.append("")

    stops = fn.of(STOPS)
    if stops:
        out.append("**When it stops early**")
        out.extend(f"- {_cap(f.text)} {_lines([f])}" for f in sorted(stops, key=lambda f: f.line))
        out.append("")

    changes = [f for f in fn.of(CHANGES)]
    title = "**What it sets up**" if fn.kind == "constructor" else "**What it changes**"
    if changes:
        out.append(title)
        for f in sorted(changes, key=lambda f: f.line):
            out.append(f"- {f.text} {_lines([f])}: `{f.code}`")
        out.append("")
    elif fn.kind != "constructor":
        out.append(f"{title}: nothing outside itself.")
        out.append("")

    reads = fn.of(READS)
    changed_keys = {f.key for f in changes}
    reads = [r for r in reads if r.key not in changed_keys or True]
    if reads:
        at: dict[str, list] = {}
        for r in reads:
            at.setdefault(r.key, []).append(r)

        def where(key):
            return f" {_lines(at[key])}".rstrip()
        own = sorted({r.key[4:] for r in reads if r.key.startswith("own:")})
        glob = sorted({r.key[7:] for r in reads if r.key.startswith("global:")})
        inside: dict[str, list[str]] = {}
        for r in reads:
            if r.key.startswith("param:") and "." in r.key:
                p, fld = r.key[6:].split(".", 1)
                inside.setdefault(p, []).append(fld)
        parts = []
        if own:
            parts.append("its own " + _join([f"`{x}`{where('own:' + x)}" for x in own]))
        for p, flds in inside.items():
            parts.append(_join([f"`{x}`{where(f'param:{p}.{x}')}" for x in sorted(set(flds))]) + f" inside `{p}`")
        if glob:
            parts.append("the global " + _join([f"`{x}`{where('global:' + x)}" for x in glob]))
        out.append("**What it looks at**: " + "; ".join(parts))
        out.append("")

    loops = fn.of(LOOPS)
    if loops:
        out.append("**What it repeats**")
        out.extend(f"- {_cap(f.text)} {_lines([f])}" for f in sorted(loops, key=lambda f: f.line))
        out.append("")

    fails = [f for f in fn.facts if f.kind in FAILS]
    if fails:
        out.append("**How it can fail**")
        shown = []
        for f in sorted(fails, key=lambda f: f.line):
            row = f"- {_cap(f.text)} {_lines([f])}"
            if row not in shown:
                shown.append(row)
                out.append(row)
        out.append("")

    later = fn.of(DEFERS)
    if later:
        out.append("**Work it hands off** (runs later or on another thread, so it isn't counted above)")
        for f in sorted(later, key=lambda f: f.line):
            out.append(f"- {_cap(f.text)} {_lines([f])}")
        out.append("")

    dbg = fn.of(DEBUG)
    if dbg:
        out.append("**Debug-only checks** (switched off in release builds)")
        for f in sorted(dbg, key=lambda f: f.line)[:8]:
            out.append(f"- {_cap(f.text)} {_lines([f])}")
        if len(dbg) > 8:
            out.append(f"- …and {len(dbg) - 8} more")
        out.append("")

    risky = [f for f in fn.facts if f.kind in RISKY + (FREES, UNSAFE)]
    out.append("**Memory, locks and I/O**" + (": none found." if not risky else ""))
    seen_lines = set()
    for f in sorted(risky, key=lambda f: f.line):
        row = f"- {_cap(f.text)} {_lines([f])}"
        if row not in seen_lines:
            seen_lines.add(row)
            out.append(row)
    out.append("")

    calls = fn.of(CALLS)
    if calls:
        names: dict[str, list] = {}
        for c in sorted(calls, key=lambda f: f.line):
            names.setdefault(c.text, []).append(c)
        out.append("**Other code it uses**: " + ", ".join(f"`{n}` {_lines(cs)}".rstrip() for n, cs in names.items()))
        out.append("")

    nums = fn.of(NUMBERS)
    if nums:
        consts = [f"{n.text} {_lines([n])}".rstrip() for n in nums if n.key.startswith("const:")]
        lits = [f"{n.text} {_lines([n])}".rstrip() for n in nums if n.key.startswith("number:")]
        out.append("**Fixed numbers**: " + ", ".join(consts + lits))
        out.append("")
    return out


AUDIO_PREFIXES = ("process", "render", "getnextaudioblock", "audiodeviceiocallback")


def watch_list(modules: list[Module], limit: int = 40) -> list[str]:
    audio, other = [], []
    for m in modules:
        for fn in m.functions:
            flags = []
            if fn.of(ALLOCATES):
                flags.append("allocates memory")
            if fn.of(LOCKS):
                flags.append("takes locks")
            if fn.of(IO):
                flags.append("does file/console/network I/O")
            if fn.of(PANICS):
                flags.append("can crash")
            if fn.of(THROWS):
                flags.append("can throw")
            if fn.of(UNSAFE):
                flags.append("uses unsafe code")
            if flags:
                row = f"- `{fn.qualname}` ({m.path}, line {fn.start_line}): {_join(flags)}"
                is_audio = fn.kind not in ("constructor", "destructor") and \
                    re.match(r"^(process(?!or)|render|getnextaudioblock|audiodeviceiocallback)", fn.name.lower())
                (audio if is_audio else other).append(row)
    out = []
    if audio:
        out += ["**Looks like audio-thread code** (name starts with process, render or an audio callback name):", ""] + audio + [""]
    if other:
        out += ["**Everything else:**", ""] + other[:limit]
        if len(other) > limit:
            out.append(f"- …and {len(other) - limit} more (use `--only` to look at specific functions)")
    return out


def render(modules: list[Module], only: str | None = None) -> str:
    import fnmatch
    out = ["# What this code does, in plain English", "",
           "Everything below is read straight from the code by a parser, not written by an AI. "
           "Line numbers point at the exact code each sentence comes from. "
           "\"Memory, locks and I/O\" comes from a list of known names (see `patterns.py`), "
           "so treat \"none found\" as \"none of the known ones\".", ""]
    total = sum(len(m.functions) for m in modules)
    out.append(f"{len(modules)} file(s), {total} function(s).")
    out.append("")
    wl = watch_list(modules)
    if wl and not only:
        out.append("## Watch list")
        out.append("Functions that allocate memory, take locks, do I/O or can crash. "
                   "In an audio callback (process block) all of these are risky.")
        out.append("")
        out.extend(wl)
        out.append("")
    for m in modules:
        fns = m.functions
        if only:
            o = only.lower()
            fns = [f for f in fns if fnmatch.fnmatch(f.qualname.lower(), o)
                   or fnmatch.fnmatch(f.name.lower(), o)
                   or f.qualname.lower().endswith("." + o)]
            if not fns:
                continue
        out.append(f"## {m.path} ({LANG_NAMES.get(m.language, m.language)})")
        out.append("")
        if not only:
            for t in m.types:
                if not t.fields:
                    continue
                out.append(f"**{t.name}** ({t.kind}, line {t.line}) holds:")
                for f in t.fields:
                    raw = f" (`{f.type}`)" if f.type and not f.type_en.startswith("`") else ""
                    out.append(f"- `{f.name}`" + (f": {f.type_en}{raw}" if f.type_en else ""))
                out.append("")
            if m.constants:
                out.append("**Fixed values**: " + ", ".join(f"`{k}` = {v}" for k, v in m.constants.items()))
                out.append("")
            if m.globals:
                out.append("**Shared global variables**: " + ", ".join(f"`{g}`" for g in m.globals))
                out.append("")
        for fn in fns:
            out.extend(render_function(fn, m.language))
    return "\n".join(out).rstrip() + "\n"
