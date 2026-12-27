"""Everything OpenPlain knows about classes and functions, across your code
and any SDKs you point it at (JUCE, nih-plug, …).

The index answers three questions while reading your code:
  - what type is this field?          (so `m_buffer.setSize()` is AudioBuffer::setSize)
  - what does this method give back?  (so `getPlayHead()->getPosition()` can be followed)
  - which function does this call reach, including methods inherited from base classes?

SDKs are read once and cached in ~/.cache/openplain, so later runs are fast.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys

from .model import Module, Function, CHANGES, ALLOCATES, LOCKS, IO, PANICS, THROWS, UNSAFE, FREES

CACHE_VERSION = "4"
KEEP_KINDS = {CHANGES, ALLOCATES, LOCKS, IO, PANICS, THROWS, UNSAFE, FREES}

_WRAPPERS = {"unique_ptr", "shared_ptr", "weak_ptr", "ScopedPointer", "OptionalScopedPointer",
             "ReferenceCountedObjectPtr", "Box", "Rc", "Arc", "Option", "optional", "RefCell",
             "Cell", "Pin", "NonNull", "atomic", "Atomic", "SafePointer", "WeakReference"}
_PRIMITIVE = {"int", "float", "double", "bool", "char", "void", "auto", "var", "long", "short",
              "unsigned", "signed", "size_t", "f32", "f64", "i32", "i64", "u8", "u16", "u32", "u64",
              "usize", "isize", "str", "String", "string", "Self", "self", "uint8_t", "int32_t",
              "uint32_t", "int64_t", "uint64_t", "object", "dynamic", "None"}


def class_of(raw: str) -> str:
    """`const juce::AudioBuffer<float>&` -> `AudioBuffer`; `std::unique_ptr<Client>` -> `Client`."""
    t = " ".join((raw or "").split())
    if not t:
        return ""
    for _ in range(6):
        t = re.sub(r"^(const|volatile|mutable|static|struct|class|typename|mut|ref|out|in|dyn|impl|"
                   r"&mut|&|\*mut|\*const)\s+", "", t)
        t = t.lstrip("&*").strip()
        t = re.sub(r"\s*(const|&|\*|\?|&&)\s*$", "", t).strip()
        m = re.match(r"^([\w:.]+)\s*<(.*)>$", t)
        if m:
            outer = re.split(r"::|\.", m.group(1))[-1]
            if outer in _WRAPPERS:
                inner = m.group(2)
                depth, cut = 0, len(inner)
                for i, ch in enumerate(inner):
                    depth += ch == "<"
                    depth -= ch == ">"
                    if ch == "," and depth == 0:
                        cut = i
                        break
                t = inner[:cut].strip()
                continue
        break
    t = re.sub(r"<.*>", "", t).strip()
    t = re.split(r"::|\.", t)[-1].strip()
    if not re.match(r"^[A-Za-z_]\w*$", t) or t in _PRIMITIVE:
        return ""
    return t


class Index:
    def __init__(self):
        self.methods: dict[tuple[str, str], list[Function]] = {}
        self.free: dict[str, list[Function]] = {}
        self.bases: dict[str, list[str]] = {}
        self.field_types: dict[str, dict[str, str]] = {}
        self.returns: dict[tuple[str, str], str] = {}
        self.classes: set[str] = set()
        self.origin: dict[int, str] = {}       # id(function) -> SDK name ("" for your code)

    # ----- building -----
    def add_type(self, name: str, fields: dict[str, str], bases: list[str]):
        self.classes.add(name)
        self.field_types.setdefault(name, {}).update({k: v for k, v in fields.items() if v})
        if bases:
            cur = self.bases.setdefault(name, [])
            cur.extend(b for b in bases if b and b not in cur and b != name)

    def add_return(self, owner: str, name: str, ret: str):
        if ret:
            self.returns.setdefault((owner, name), ret)

    def add_modules(self, modules: list[Module], origin: str = ""):
        for m in modules:
            for t in m.types:
                self.add_type(t.name, {f.name: f.type for f in t.fields}, t.bases)
            for f in m.functions:
                self.origin[id(f)] = origin
                if f.owner:
                    self.methods.setdefault((f.owner, f.name), []).append(f)
                    self.add_return(f.owner, f.name, f.returns)
                else:
                    self.free.setdefault(f.name, []).append(f)
                    self.add_return("", f.name, f.returns)

    # ----- questions -----
    def lineage(self, cls: str) -> list[str]:
        out, todo = [], [cls]
        while todo and len(out) < 30:
            c = todo.pop(0)
            if c in out or not c:
                continue
            out.append(c)
            todo.extend(self.bases.get(c, []))
        return out

    def field_type(self, cls: str, name: str) -> str:
        for c in self.lineage(cls):
            t = self.field_types.get(c, {}).get(name)
            if t:
                return t
        return ""

    def return_type(self, cls: str, name: str) -> str:
        for c in self.lineage(cls) if cls else [""]:
            r = self.returns.get((c, name))
            if r:
                return c if r.strip() in ("Self", "&Self", "&mut Self") else r
        return ""

    def lookup(self, cls: str, name: str, argc: int | None = None) -> list[Function]:
        for c in self.lineage(cls):
            fns = self.methods.get((c, name))
            if fns:
                return _by_argc(fns, argc)
        return []

    def lookup_free(self, name: str, argc: int | None = None) -> list[Function]:
        return _by_argc(self.free.get(name, []), argc)

    def label(self, fn: Function) -> str:
        return self.origin.get(id(fn), "")


def _by_argc(fns: list[Function], argc: int | None) -> list[Function]:
    if argc is None or len(fns) == 1:
        return fns
    exact = [f for f in fns if len(f.params) == argc]
    if exact:
        return exact
    more = [f for f in fns if len(f.params) >= argc]
    return more or fns


# ---------- SDKs ----------

def parse_sdk_arg(arg: str, base: str | None = None) -> tuple[str, str]:
    """'JUCE=../JUCE/modules' or '../JUCE/modules' -> (name, absolute path)."""
    name, _, path = arg.partition("=") if "=" in arg and not os.path.exists(arg) else ("", "", arg)
    if base and not os.path.isabs(path):
        path = os.path.join(base, path)
    path = os.path.abspath(path)
    if not name:
        parts = [p for p in path.split(os.sep) if p]
        name = parts[-2] if parts and parts[-1] in ("modules", "src", "source", "Source", "include") and len(parts) > 1 else (parts[-1] if parts else "SDK")
    return name, path


def _fingerprint(path: str, files: list[str]) -> str:
    h = hashlib.sha1(CACHE_VERSION.encode())
    h.update(path.encode())
    for f in files:
        st = os.stat(f)
        h.update(f"{f}|{st.st_size}|{int(st.st_mtime)}".encode())
    from . import patterns as P
    h.update(json.dumps(P.fingerprint_data(), sort_keys=True).encode())
    return h.hexdigest()[:20]


def _cache_dir() -> str:
    d = os.environ.get("OPENPLAIN_CACHE") or os.path.join(
        os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache"), "openplain")
    os.makedirs(d, exist_ok=True)
    return d


def _prune(m: Module) -> dict:
    d = {"path": m.path, "language": m.language, "constants": {}, "globals": [],
         "types": [{"name": t.name, "kind": t.kind, "line": 0, "bases": t.bases,
                    "fields": [{"name": f.name, "type": f.type} for f in t.fields if f.type]} for t in m.types],
         "functions": []}
    for f in m.functions:
        d["functions"].append({
            "name": f.name, "qualname": f.qualname, "owner": f.owner, "kind": f.kind,
            "params": [{"name": p.name, "type": p.type} for p in f.params],
            "returns": f.returns, "self_mode": f.self_mode, "start_line": f.start_line,
            "end_line": f.end_line,
            "facts": [{"kind": x.kind, "key": x.key, "text": x.text, "line": x.line}
                      for x in f.facts if x.kind in KEEP_KINDS],
        })
    return d


_LOADED: dict[str, list[Module]] = {}   # already read by this process (the language server reads often)


def load_sdk(name: str, path: str, quiet: bool = False) -> list[Module]:
    """Read an SDK's source (or its cached summary) and return its modules."""
    from .extract import iter_source_files, analyze_paths
    if not os.path.isdir(path):
        raise SystemExit(f"openplain: SDK folder not found: {path}")
    files = sorted(iter_source_files([path]))
    cache = os.path.join(_cache_dir(), f"sdk-{name}-{_fingerprint(path, files)}.json")
    if cache in _LOADED:
        return _LOADED[cache]
    if os.path.exists(cache):
        with open(cache, encoding="utf8") as fh:
            _LOADED[cache] = [Module.from_dict(x) for x in json.load(fh)]
        return _LOADED[cache]
    if not quiet:
        print(f"openplain: reading {name} ({len(files)} files) once; later runs use the cache…", file=sys.stderr)
    mods = analyze_paths([path], base=path, sdk_mode=True)
    data = [_prune(m) for m in mods]
    tmp = cache + ".tmp"
    with open(tmp, "w", encoding="utf8") as fh:
        json.dump(data, fh)
    os.replace(tmp, cache)
    _LOADED[cache] = [Module.from_dict(x) for x in data]
    return _LOADED[cache]
