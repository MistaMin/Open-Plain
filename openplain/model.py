"""The shared, language-neutral description of a codebase.

Every language is parsed into these same few shapes, so the English
renderer, the diff and the rule checker never need to know whether the
code was C, C++, Rust, C# or Python.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict


# Fact kinds. Each one is a single thing the code was seen to do.
CHANGES = "changes"          # writes to something outside its own local variables
READS = "reads"              # looks at its own fields / globals / fields of a struct it was given
STOPS = "stops_early"        # a return inside a condition
THROWS = "throws"            # throw / raise
PANICS = "panics"            # abort, exit, assert, panic!, unwrap, expect
ERRORS = "returns_error"     # Rust Err(...) or the ? operator
LOOPS = "loops"
ALLOCATES = "allocates"      # known memory-allocating calls / constructs
FREES = "frees"
LOCKS = "locks"
IO = "io"                    # files, console, network
UNSAFE = "unsafe"
CALLS = "calls"
NUMBERS = "numbers"          # fixed numbers and named constants it depends on
RETURNS = "returns"          # values it gives back
DEBUG = "debug_checks"       # jassert, debug_assert!, C assert: only active in debug builds
DEFERS = "defers"            # work handed to another thread or to run later (runOnMsgThreadAsync, spawn…)

ALL_KINDS = [CHANGES, READS, STOPS, THROWS, PANICS, ERRORS, LOOPS, ALLOCATES,
             FREES, LOCKS, IO, UNSAFE, CALLS, NUMBERS, RETURNS, DEBUG, DEFERS]


@dataclass
class Fact:
    kind: str
    key: str            # stable identity, used by diff and rules (no line numbers)
    text: str           # plain-English sentence
    line: int = 0
    code: str = ""      # the exact source it came from
    target: str = ""    # calls only: "Class::method#argcount" when the receiver's type is known
    recv_key: str = ""  # calls only: what a changing method would change (same form as CHANGES keys)
    recv_text: str = ""
    also: list = field(default_factory=list)  # [line, text] for every later place it happens


@dataclass
class Param:
    name: str
    type: str = ""            # raw type as written
    type_en: str = ""         # type in plain English
    can_change: bool = False  # the signature allows the function to change what was passed in
    by_ref: bool = False      # the caller's own variable can be replaced (C++ T&, C# ref/out)


@dataclass
class Function:
    name: str
    qualname: str
    owner: str = ""
    kind: str = "function"    # function | method | constructor | destructor
    params: list[Param] = field(default_factory=list)
    returns: str = ""         # raw return type
    returns_en: str = ""
    self_mode: str = ""       # "" | "can change itself" | "read-only"
    public: bool | None = None
    start_line: int = 0
    end_line: int = 0
    facts: list[Fact] = field(default_factory=list)

    def of(self, kind: str) -> list[Fact]:
        return [f for f in self.facts if f.kind == kind]

    def add(self, fact: Fact) -> None:
        # one fact per (kind, key); remember every line it happens on
        for f in self.facts:
            if f.kind == fact.kind and f.key == fact.key:
                if fact.line and fact.line != f.line and all(fact.line != a[0] for a in f.also):
                    f.also.append([fact.line, fact.text])
                return
        self.facts.append(fact)


@dataclass
class Field:
    name: str
    type: str = ""
    type_en: str = ""


@dataclass
class TypeDef:
    name: str
    kind: str                 # struct | class | enum
    fields: list[Field] = field(default_factory=list)
    line: int = 0
    bases: list[str] = field(default_factory=list)


@dataclass
class Module:
    path: str
    language: str
    functions: list[Function] = field(default_factory=list)
    types: list[TypeDef] = field(default_factory=list)
    constants: dict[str, str] = field(default_factory=dict)
    globals: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict) -> "Module":
        m = Module(path=d["path"], language=d["language"],
                   constants=dict(d.get("constants", {})),
                   globals=list(d.get("globals", [])))
        for t in d.get("types", []):
            m.types.append(TypeDef(name=t["name"], kind=t["kind"], line=t.get("line", 0),
                                   fields=[Field(**f) for f in t.get("fields", [])],
                                   bases=list(t.get("bases", []))))
        for fn in d.get("functions", []):
            f = Function(**{k: v for k, v in fn.items() if k not in ("params", "facts")})
            f.params = [Param(**p) for p in fn.get("params", [])]
            f.facts = [Fact(**x) for x in fn.get("facts", [])]
            m.functions.append(f)
        return m
