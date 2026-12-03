"""Blank out C/C++ macro noise before parsing, without moving anything.

SDKs like JUCE are full of macros that are not real C++ until the
preprocessor runs: `JUCE_LEAK_DETECTOR (AudioBuffer)` on a line of its own,
`class JUCE_API AudioProcessor`, `forcedinline`. A parser that doesn't run
the preprocessor gets confused by them and can merge several functions into
one. This replaces those spots with spaces of the same length, so every
byte and line number stays where it was.
"""
from __future__ import annotations

import re

# words that only decorate a declaration
DECORATIONS = {"JUCE_API", "JUCE_CALLTYPE", "JUCE_NODISCARD", "JUCE_PUBLIC_IN_DLL_BUILD",
               "JUCE_EXPORT", "JUCE_CONSTEXPR", "JUCE_COMRESULT", "JUCE_DEPRECATED_ATTRIBUTE",
               "JUCE_NO_ASSOCIATIVE_MATH_OPTIMISATIONS", "JUCE_ALWAYS_INLINE", "JUCE_RESTRICT",
               "VST_CALLBACK", "VSTCALLBACK", "PLUGIN_API", "SMTG_OVERRIDE", "CLAP_ABI",
               "CLAP_EXPORT", "WINAPI", "CALLBACK", "__stdcall", "__cdecl", "__declspec",
               "__forceinline", "__attribute__", "Q_OBJECT", "Q_INVOKABLE"}
REPLACE = {"forcedinline": "inline"}

_EXTRA: set[str] = set()

# a line that is nothing but an ALL_CAPS macro call, with no semicolon: JUCE_LEAK_DETECTOR (X)
_MACRO_LINE = re.compile(r"(?m)^[ \t]*[A-Z][A-Z0-9_]{2,}[ \t]*(\([^;{}\n]*\))?[ \t]*\r?$")
# `class SOME_MACRO Name` -> drop the macro
_CLASS_MACRO = re.compile(r"\b(class|struct)\s+([A-Z][A-Z0-9_]{2,})(\s*\([^)]*\))?\s+(?=[A-Za-z_])")
# directives that don't open or close a conditional are left alone; these are handled below
_COND = re.compile(r"^[ \t]*#[ \t]*(if|ifdef|ifndef|elif|elifdef|elifndef|else|endif)\b")


def add_ignored(names) -> None:
    _EXTRA.update(names)


def _blank(m: re.Match) -> str:
    return re.sub(r"[^\r\n]", " ", m.group(0))


def _blank_lines(lines: list[str], i: int) -> None:
    lines[i] = re.sub(r"[^\r\n]", " ", lines[i])


def _strip_alternate_branches(text: str) -> str:
    """Keep the first branch of every #if, blank out #elif/#else branches and the
    directive lines themselves. Include guards and plain #if blocks are unaffected
    in practice; platform-specific alternatives are what get dropped."""
    lines = text.splitlines(keepends=True)
    stack: list[bool] = []          # for each open #if: are we inside a dropped branch?
    for i, line in enumerate(lines):
        m = _COND.match(line)
        dropping = any(stack)
        if m:
            kind = m.group(1)
            # a directive line can continue with backslashes
            j = i
            while lines[j].rstrip("\r\n").endswith("\\") and j + 1 < len(lines):
                _blank_lines(lines, j)
                j += 1
            _blank_lines(lines, j)
            _blank_lines(lines, i)
            if kind in ("if", "ifdef", "ifndef"):
                stack.append(False)
            elif kind in ("elif", "elifdef", "elifndef", "else"):
                if stack:
                    stack[-1] = True
            elif kind == "endif":
                if stack:
                    stack.pop()
            continue
        if dropping:
            _blank_lines(lines, i)
    return "".join(lines)


def clean(src: bytes) -> bytes:
    text = src.decode("latin-1")   # 1 byte = 1 character, so lengths are preserved exactly
    text = _strip_alternate_branches(text)
    text = _MACRO_LINE.sub(lambda m: _blank(m) if not m.group(0).strip().startswith(("TRUE", "FALSE", "NULL")) else m.group(0), text)
    text = _CLASS_MACRO.sub(lambda m: m.group(1) + " " * (len(m.group(0)) - len(m.group(1))), text)
    words = DECORATIONS | _EXTRA
    if words:
        pat = re.compile(r"\b(" + "|".join(re.escape(w) for w in sorted(words, key=len, reverse=True)) + r")\b(\s*\(\([^)]*\)\))?(\s*\([^()]*\))?")
        def deco(m):
            w = m.group(1)
            if w in ("__declspec", "__attribute__", "JUCE_PUBLIC_IN_DLL_BUILD", "JUCE_DEPRECATED_ATTRIBUTE") or not (m.group(2) or m.group(3)):
                return " " * len(m.group(0))
            return " " * len(w) + m.group(0)[len(w):]
        text = pat.sub(deco, text)
    for k, v in REPLACE.items():
        text = re.sub(r"\b" + re.escape(k) + r"\b", v + " " * (len(k) - len(v)), text)
    out = text.encode("latin-1")
    assert len(out) == len(src)
    return out
