"""Turn type names into plain English.

The raw type is always shown next to the English, so nothing is lost if a
translation is rough. Unknown types are passed through untouched.
"""
from __future__ import annotations

import re

_BASE = {
    # decimal numbers
    "f32": "32-bit decimal number", "float": "32-bit decimal number",
    "f64": "64-bit decimal number", "double": "64-bit decimal number",
    "decimal": "exact decimal number",
    # whole numbers
    "int": "whole number", "i32": "whole number", "int32_t": "whole number", "Int32": "whole number",
    "short": "small whole number", "i16": "small whole number", "int16_t": "small whole number",
    "long": "64-bit whole number", "i64": "64-bit whole number", "int64_t": "64-bit whole number",
    "long long": "64-bit whole number", "Int64": "64-bit whole number",
    "unsigned": "whole number (never negative)", "unsigned int": "whole number (never negative)",
    "u32": "whole number (never negative)", "uint32_t": "whole number (never negative)",
    "uint": "whole number (never negative)", "u64": "64-bit whole number (never negative)",
    "uint64_t": "64-bit whole number (never negative)", "ulong": "64-bit whole number (never negative)",
    "u16": "small whole number (never negative)", "uint16_t": "small whole number (never negative)",
    "usize": "count or size", "size_t": "count or size", "isize": "whole number",
    "u8": "byte", "uint8_t": "byte", "byte": "byte", "unsigned char": "byte", "i8": "small signed byte",
    "int8_t": "small signed byte", "sbyte": "small signed byte",
    # others
    "bool": "yes/no value", "_Bool": "yes/no value", "boolean": "yes/no value",
    "char": "character",
    "str": "text", "String": "text", "string": "text", "std::string": "text",
    "std::string_view": "text (read only)", "juce::String": "text", "&str": "text",
    "void": "nothing", "()": "nothing", "None": "nothing",
    "Self": "a new one of its own type",
    "object": "any value", "Any": "any value", "auto": "an automatically chosen type",
    "var": "an automatically chosen type",
}

_PLURAL = {
    "text": "pieces of text", "text (read only)": "pieces of text (read only)",
    "count or size": "counts or sizes", "yes/no value": "yes/no values",
    "any value": "values", "byte": "bytes", "character": "characters",
}

_LIST_WRAPPERS = {"Vec", "std::vector", "List", "list", "Sequence", "juce::Array", "Array",
                  "std::deque", "std::list", "VecDeque", "IList", "IEnumerable", "Span",
                  "ReadOnlySpan", "std::span"}
_MAP_WRAPPERS = {"HashMap", "BTreeMap", "std::map", "std::unordered_map", "Dictionary",
                 "dict", "Dict", "Mapping", "IDictionary"}


def plural(en: str) -> str:
    if en in _PLURAL:
        return _PLURAL[en]
    if en.startswith("`"):
        return f"items of type {en}"
    m = re.match(r"^(.*?)(number|value|byte|character)( \(.*\))?$", en)
    if m:
        return f"{m.group(1)}{m.group(2)}s{m.group(3) or ''}"
    return f"{en} items"


def _split_args(s: str) -> list[str]:
    out, depth, cur = [], 0, ""
    for ch in s:
        if ch in "<([":
            depth += 1
        elif ch in ">)]":
            depth -= 1
        if ch == "," and depth == 0:
            out.append(cur.strip())
            cur = ""
        else:
            cur += ch
    if cur.strip():
        out.append(cur.strip())
    return out


def type_en(raw: str, owner: str = "") -> str:
    """Translate a type to plain English. Returns '' when there is no type."""
    t = " ".join((raw or "").split())
    if not t:
        return ""
    if t == "Self" and owner:
        return f"a new `{owner}`"

    # Rust references
    if t.startswith("&mut "):
        return type_en(t[5:], owner) + " (it may change it)"
    if t.startswith("&") and t != "&str":
        return type_en(t[1:].lstrip("'a ").strip(), owner) + " (read only)"
    if t.startswith("*mut "):
        return "raw pointer to " + type_en(t[5:], owner)
    if t.startswith("*const "):
        return "raw read-only pointer to " + type_en(t[7:], owner)

    # C/C++ const, pointers and references
    const = False
    if t.startswith("const "):
        const, t = True, t[6:].strip()
    if t.endswith("&&"):
        return type_en(t[:-2].strip(), owner) + " (handed over)"
    if t.endswith("&"):
        inner = type_en(t[:-1].strip(), owner)
        return inner + (" (read only, not copied)" if const else " (it can change the caller's original)")
    if t.endswith("*"):
        inner = t[:-1].strip()
        if inner in ("char",) and const:
            return "text"
        inner_en = type_en(inner, owner)
        if inner_en == "nothing":
            inner_en = "anything"
        return f"pointer to {plural(inner_en) if _is_number_like(inner_en) else inner_en}" + \
            (" (read only)" if const else "")

    # arrays: C# float[], Rust [f32], [f32; N]
    if t.endswith("[]"):
        return "list of " + plural(type_en(t[:-2], owner))
    m = re.match(r"^\[(.+);\s*(.+)\]$", t)
    if m:
        return f"{m.group(2)} " + plural(type_en(m.group(1), owner))
    m = re.match(r"^\[(.+)\]$", t)
    if m:
        return "list of " + plural(type_en(m.group(1), owner))

    # C# nullable
    if t.endswith("?"):
        return type_en(t[:-1], owner) + " or nothing"

    # generics
    m = re.match(r"^([\w:.]+)\s*[<\[](.*)[>\]]$", t)
    if m:
        outer, args = m.group(1), _split_args(m.group(2))
        tail = outer.split("::")[-1].split(".")[-1]
        if outer in _LIST_WRAPPERS or tail in {"Vec", "vector", "List", "Array", "deque", "VecDeque"}:
            return "list of " + plural(type_en(args[0], owner)) if args else "list"
        if outer in _MAP_WRAPPERS or tail in {"HashMap", "map", "unordered_map", "Dictionary", "dict"}:
            if len(args) == 2:
                return f"lookup table from {type_en(args[0], owner)} to {type_en(args[1], owner)}"
        if tail in {"Option", "Optional", "optional"} and args:
            return type_en(args[0], owner) + " or nothing"
        if tail == "Result" and args:
            ok = type_en(args[0], owner)
            err = type_en(args[1], owner) if len(args) > 1 else "an error"
            return f"{ok} on success, or an error ({err})" if ok != "nothing" else f"nothing on success, or an error ({err})"
        if tail in {"Box", "unique_ptr", "shared_ptr", "Rc", "Arc"} and args:
            shared = " (shared)" if tail in {"shared_ptr", "Rc", "Arc"} else ""
            return type_en(args[0], owner) + shared
        if tail in {"Mutex", "RwLock"} and args:
            return type_en(args[0], owner) + " behind a lock"
        if tail in {"Atomic", "atomic"} and args:
            return type_en(args[0], owner) + " (safe to share between threads)"
        if tail in {"AudioBuffer"}:
            return "audio buffer"
        if tail in {"tuple", "Tuple"}:
            return "group of " + ", ".join(type_en(a, owner) for a in args)

    # Rust tuples
    if t.startswith("(") and t.endswith(")") and "," in t:
        return "group of " + ", ".join(type_en(a, owner) for a in _split_args(t[1:-1]))

    if t in _BASE:
        en = _BASE[t]
        return en + (" (read only)" if const and en not in ("nothing",) else "")
    tail = t.split("::")[-1].split(".")[-1]
    if tail in ("AtomicBool",):
        return "yes/no value (safe to share between threads)"
    if tail.startswith("Atomic"):
        return f"`{t}` (safe to share between threads)"
    if tail in ("MidiBuffer",):
        return "MIDI buffer"
    return f"`{t}`" + (" (read only)" if const else "")


def _is_number_like(en: str) -> bool:
    return any(w in en for w in ("number", "byte", "character", "yes/no"))
