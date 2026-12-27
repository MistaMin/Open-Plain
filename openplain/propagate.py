"""Follow calls into other functions: your own helpers and SDK code (JUCE, nih-plug…).

If `process()` calls `m_buffer.setSize()` and JUCE's AudioBuffer::setSize
allocates, then `process()` allocates too. This pass copies the important
facts (memory, locks, I/O, crashes, and what gets changed) up to every
caller, until nothing new turns up.

A call is followed only when OpenPlain knows for certain which function it
reaches:
  - calls on itself: self.x(), this->x(), Self::x(), or a bare method name
    inside a C++/C# class (including methods inherited from a base class)
  - calls on an object whose type is written down: a parameter, a local
    variable, a field, or the result of another call it already knows
  - static calls like AudioBuffer::foo() and calls to free functions
Calls through virtual methods are resolved to the version in the class
named in the code; overrides elsewhere are not considered.
"""
from __future__ import annotations

import re

from .model import Module, Function, Fact, CALLS, CHANGES, ALLOCATES, LOCKS, IO, PANICS, THROWS, UNSAFE, FREES
from .index import Index
from . import patterns as P

CARRY = (ALLOCATES, LOCKS, IO, PANICS, THROWS, UNSAFE, FREES)


def _old_style(fn: Function, lang: str, call_key: str, index: Index) -> list[Function]:
    """Resolve from the call's text alone (used when no target was recorded)."""
    name = call_key[len("call:"):]
    m = re.match(r"^(?:self\.|this->|this\.|Self::)(\w+)$", name)
    if m and fn.owner:
        return index.lookup(fn.owner, m.group(1))
    m = re.match(r"^(\w+)::(\w+)$", name)
    if m:
        return index.lookup(m.group(1), m.group(2))
    if re.match(r"^\w+$", name):
        if fn.owner and lang in ("cpp", "csharp"):
            hit = index.lookup(fn.owner, name)
            if hit:
                return hit
        return index.lookup_free(name)
    return []


def resolve(fn: Function, lang: str, c: Fact, index: Index) -> list[Function]:
    if not c.target:
        return _old_style(fn, lang, c.key, index)
    head, _, argc_s = c.target.partition("#")
    argc = int(argc_s) if argc_s.isdigit() else None
    if "::" not in head and "." in head:
        # a method called on an object of a known class
        cls, _, name = head.rpartition(".")
        return index.lookup(cls, name, argc)
    cls, _, name = head.rpartition("::")
    if cls:
        hit = index.lookup(cls, name, argc)
        if hit:
            return hit
        # `juce::jmax()`, `ns::helper()`: a function in a namespace. Follow it only when the
        # namespace isn't a standard library one and exactly one function has that name.
        if cls not in index.classes and cls not in P.STD_NAMESPACES:
            cands = index.lookup_free(name, argc)
            return cands if len(index.free.get(name, [])) == 1 else []
        return []
    return index.lookup_free(name, argc)


def _via(t: Function, index: Index, caller_owner: str = "") -> tuple[str, str]:
    """(short label for keys, readable label for sentences)."""
    label = index.label(t)
    name = f"{t.owner}::{t.name}" if t.owner else t.name
    if label:
        return name, f"{label}'s `{name}()`"
    if t.owner and t.owner != caller_owner:
        return name, f"`{name}()`"
    return name, f"`{t.name}()`"


def _related(a: str, b: str, index: Index) -> bool:
    return bool(a) and bool(b) and (a == b or b in index.lineage(a) or a in index.lineage(b))


def propagate(modules: list[Module], index: Index) -> None:
    for _ in range(25):  # enough for any realistic call depth; stops as soon as nothing new turns up
        grew = False
        for m in modules:
            for f in m.functions:
                existing = {(y.kind, y.key.split("@")[0]) for y in f.facts}
                for c in list(f.of(CALLS)):
                    for t in resolve(f, m.language, c, index):
                        if t is f:
                            continue
                        vkey, vtext = _via(t, index, f.owner)
                        on_self = c.recv_key == "own:*" or (not c.recv_key and _related(f.owner, t.owner, index)
                                                            and not c.target.startswith("::"))
                        t_changes_itself = t.self_mode != "read-only" and any(
                            x.kind == CHANGES and x.key.startswith("own:") for x in t.facts)
                        for x in list(t.facts):
                            base = x.key.split("@")[0]
                            new_key, new_text = None, None
                            if x.kind in CARRY:
                                new_key = base
                                new_text = x.text.split(" (inside ")[0]
                            elif x.kind == CHANGES and base.startswith("global:"):
                                new_key, new_text = base, x.text.split(" (inside ")[0]
                            elif x.kind == CHANGES and base.startswith("own:") and on_self and f.owner:
                                new_key, new_text = base, x.text.split(" (inside ")[0]
                            if new_key is None or (x.kind, new_key) in existing:
                                continue
                            f.facts.append(Fact(x.kind, f"{new_key}@{vkey}",
                                                f"{new_text} (inside {vtext}, which it calls)", c.line, c.code,
                                                also=[[a[0], f"{new_text} (inside {vtext}, which it calls)"]
                                                      for a in c.also]))
                            existing.add((x.kind, new_key))
                            grew = True
                        # calling a changing method on something it was handed changes that thing
                        if c.recv_key and c.recv_key != "own:*" and t_changes_itself \
                                and (CHANGES, c.recv_key) not in existing:
                            f.facts.append(Fact(CHANGES, f"{c.recv_key}@{vkey}",
                                                f"{c.recv_text} (through {vtext})", c.line, c.code,
                                                also=[[a[0], f"{c.recv_text} (through {vtext})"] for a in c.also]))
                            existing.add((CHANGES, c.recv_key))
                            grew = True
        if not grew:
            break
