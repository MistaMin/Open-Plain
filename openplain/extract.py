"""Read source code and build the shared model.

Everything here is deterministic: it comes from the syntax tree, not from
an AI. If a sentence in the report is wrong, it is a bug in this file, and
it will be wrong the same way every time.
"""
from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import dataclass, field

from tree_sitter import Parser
from tree_sitter_language_pack import get_language

from . import patterns as P
from .model import (Module, Function, Param, Fact, TypeDef, Field,
                    CHANGES, READS, STOPS, THROWS, PANICS, ERRORS, LOOPS, ALLOCATES,
                    FREES, LOCKS, IO, UNSAFE, CALLS, NUMBERS, RETURNS, DEBUG, DEFERS)
from .types_en import type_en as _type_en
from .index import Index, class_of
from .preprocess import clean as _clean_c

EXTENSIONS = {
    ".c": "c", ".h": "c?", ".cpp": "cpp", ".cc": "cpp", ".cxx": "cpp", ".hpp": "cpp",
    ".hh": "cpp", ".hxx": "cpp", ".rs": "rust", ".cs": "csharp", ".py": "python",
}
LANG_NAMES = {"c": "C", "cpp": "C++", "rust": "Rust", "csharp": "C#", "python": "Python"}
SKIP_DIRS = {".git", "target", "build", "Builds", "node_modules", "bin", "obj", "__pycache__",
             ".venv", "venv", ".openplain", "JuceLibraryCode", "cmake-build-debug",
             "cmake-build-release", "out", "dist"}

FUNC_TYPES = {
    "c": {"function_definition"},
    "cpp": {"function_definition"},
    "rust": {"function_item"},
    "csharp": {"method_declaration", "constructor_declaration", "destructor_declaration",
               "operator_declaration", "local_function_statement"},
    "python": {"function_definition"},
}
CLASS_TYPES = {
    "c": set(),
    "cpp": {"class_specifier", "struct_specifier"},
    "rust": {"impl_item", "trait_item"},
    "csharp": {"class_declaration", "struct_declaration", "record_declaration",
               "interface_declaration", "record_struct_declaration"},
    "python": {"class_definition"},
}
LAMBDAS = {"lambda_expression", "closure_expression", "lambda", "anonymous_method_expression"}
CALL_TYPES = {"call_expression", "invocation_expression", "call"}
RETURN_TYPES = {"return_statement", "return_expression"}
THROW_TYPES = {"throw_statement", "throw_expression", "raise_statement"}
IF_TYPES = {"if_statement", "if_expression", "elif_clause"}
LOOP_TYPES = {"for_statement", "for_range_loop", "while_statement", "do_statement",
              "for_expression", "while_expression", "loop_expression", "foreach_statement"}
NUMBER_TYPES = {"number_literal", "integer_literal", "float_literal", "integer", "float",
                "real_literal"}
COMMENT_TYPES = {"comment", "line_comment", "block_comment"}

OP_EN = {">": "is more than", ">=": "is at least", "<": "is less than", "<=": "is at most",
         "==": "equals", "!=": "is not", "is": "is", "is not": "is not", "in": "is in",
         "not in": "is not in"}
OP_INV = {">": "<=", ">=": "<", "<": ">=", "<=": ">", "==": "!=", "!=": "==",
          "is": "is not", "is not": "is", "in": "not in", "not in": "in"}
NULLS = {"NULL", "nullptr", "null", "None"}
VALUE_TYPES_CS = {"int", "float", "double", "bool", "char", "byte", "long", "short", "uint",
                  "ulong", "ushort", "sbyte", "decimal", "string"}
IMMUTABLE_PY = {"int", "float", "str", "bool", "bytes", "tuple", "complex", "frozenset"}


def detect_language(path: str, src: bytes) -> str | None:
    ext = os.path.splitext(path)[1].lower()
    lang = EXTENSIONS.get(ext)
    if lang == "c?":
        s = src.decode("utf8", "replace")
        return "cpp" if re.search(r"\b(class|namespace|template|public:|private:)\b|::", s) else "c"
    return lang


def short(s: str, n: int = 70) -> str:
    s = " ".join(s.split())
    return s if len(s) <= n else s[: n - 1] + "…"


def norm_number(s: str) -> str:
    s = s.replace("_", "").replace("'", "")
    s = re.sub(r"(?i)(f32|f64|u8|u16|u32|u64|usize|i8|i16|i32|i64|isize)$", "", s)
    if not s.lower().startswith("0x"):
        s = re.sub(r"(?i)(?<=[0-9.])(f|d|m|ul|lu|ll|l|u)$", "", s)
    return s


@dataclass
class Ctx:
    fn: Function
    body: object
    params: dict[str, Param]
    owner: str
    fields: set[str]
    locals: set[str] = field(default_factory=set)
    aliases: dict[str, str] = field(default_factory=dict)
    py_globals: set[str] = field(default_factory=set)
    types: dict[str, str] = field(default_factory=dict)   # variable -> declared type (raw)


_CURRENT_LANG = {"v": ""}


def type_en(raw: str, owner: str = "") -> str:
    en = _type_en(raw, owner)
    if _CURRENT_LANG["v"] == "python":
        en = en.replace("32-bit decimal number", "decimal number")
    return en


class Extractor:
    def __init__(self, path: str, src: bytes, lang: str, shared_fields: dict | None = None,
                 index: Index | None = None):
        if lang in ("c", "cpp"):
            src = _clean_c(src)
        self.path, self.src, self.lang = path, src, lang
        self.index = index if index is not None else Index()
        self.tree = Parser(get_language(lang)).parse(src)
        self.module = Module(path=path, language=lang)
        self.constants: dict[str, str] = self.module.constants
        self.globals: set[str] = set()
        # type name -> field names; shared across files so a .cpp sees its .h
        self.fields: dict[str, set[str]] = shared_fields if shared_fields is not None else {}

    # ---------- small helpers ----------
    def t(self, n) -> str:
        return self.src[n.start_byte:n.end_byte].decode("utf8", "replace") if n is not None else ""

    @staticmethod
    def line(n) -> int:
        return n.start_point[0] + 1

    @staticmethod
    def inside(outer, inner) -> bool:
        return outer is not None and inner is not None and \
            outer.start_byte <= inner.start_byte and inner.end_byte <= outer.end_byte

    def walk(self, n):
        stack = [n]
        while stack:
            x = stack.pop()
            yield x
            stack.extend(reversed(x.children))

    def fields_of(self, n, name):
        return [c for i, c in enumerate(n.children) if n.field_name_for_child(i) == name]

    # ---------- pass 1: types, constants, globals ----------
    def collect_top(self):
        _CURRENT_LANG["v"] = self.lang
        root = self.tree.root_node
        for n in self.walk(root):
            ty = n.type
            if self.lang in ("c", "cpp") and ty in ("struct_specifier", "class_specifier", "union_specifier"):
                body = n.child_by_field_name("body")
                if body is None:
                    continue
                name = self.t(n.child_by_field_name("name"))
                if not name and n.parent is not None and n.parent.type == "type_definition":
                    name = self.t(n.parent.child_by_field_name("declarator"))
                if not name:
                    continue
                td = TypeDef(name=name, kind="class" if ty == "class_specifier" else "struct", line=self.line(n))
                for bc in n.named_children:
                    if bc.type == "base_class_clause":
                        td.bases = [class_of(self.t(x)) for x in bc.named_children
                                    if x.type in ("type_identifier", "qualified_identifier", "template_type")]
                for fd in body.named_children:
                    if fd.type != "field_declaration":
                        continue
                    for d in self.fields_of(fd, "declarator"):
                        if self._has_func_declarator(d):
                            continue
                        fname = self.c_decl_name(d)
                        if fname:
                            raw = self.c_full_type(fd, d, fname)
                            td.fields.append(Field(fname, raw, type_en(raw, name)))
                            if "static" in self.t(fd).split() and ("constexpr" in self.t(fd) or "const" in self.t(fd).split()):
                                v = fd.child_by_field_name("default_value")
                                if v is not None:
                                    self.constants[fname] = self.t(v)
                self._add_type(td)
            elif self.lang == "rust" and ty in ("struct_item", "enum_item"):
                name = self.t(n.child_by_field_name("name"))
                td = TypeDef(name=name, kind="struct" if ty == "struct_item" else "enum", line=self.line(n))
                body = n.child_by_field_name("body")
                if body is not None:
                    for fd in body.named_children:
                        if fd.type == "field_declaration":
                            raw = self.t(fd.child_by_field_name("type"))
                            td.fields.append(Field(self.t(fd.child_by_field_name("name")), raw, type_en(raw, name)))
                        elif fd.type == "enum_variant":
                            td.fields.append(Field(self.t(fd.child_by_field_name("name")), "", "a possible value"))
                self._add_type(td)
            elif self.lang == "csharp" and ty in CLASS_TYPES["csharp"]:
                name = self.t(n.child_by_field_name("name"))
                td = TypeDef(name=name, kind=ty.split("_")[0], line=self.line(n))
                bl = next((c for c in n.named_children if c.type == "base_list"), None)
                if bl is not None:
                    td.bases = [class_of(self.t(x)) for x in bl.named_children]
                body = n.child_by_field_name("body")
                for fd in (body.named_children if body is not None else []):
                    if fd.type == "field_declaration":
                        vd = next((c for c in fd.named_children if c.type == "variable_declaration"), None)
                        if vd is None:
                            continue
                        raw = self.t(vd.child_by_field_name("type"))
                        is_const = any(self.t(c) == "const" for c in fd.named_children if c.type == "modifier")
                        for d in vd.named_children:
                            if d.type == "variable_declarator":
                                fname = self.t(d.child_by_field_name("name")) or self.t(d.named_children[0])
                                td.fields.append(Field(fname, raw, type_en(raw, name)))
                                if is_const:
                                    val = [c for c in d.named_children if c.type != "identifier"]
                                    if val:
                                        self.constants[fname] = self.t(val[-1])
                    elif fd.type == "property_declaration":
                        raw = self.t(fd.child_by_field_name("type"))
                        td.fields.append(Field(self.t(fd.child_by_field_name("name")), raw, type_en(raw, name)))
                self._add_type(td)
            elif self.lang == "python" and ty == "class_definition":
                name = self.t(n.child_by_field_name("name"))
                td = TypeDef(name=name, kind="class", line=self.line(n))
                sup = n.child_by_field_name("superclasses")
                if sup is not None:
                    td.bases = [class_of(self.t(x)) for x in sup.named_children if x.type in ("identifier", "attribute")]
                seen = set()
                for x in self.walk(n.child_by_field_name("body")):
                    if x.type in ("assignment",):
                        left = x.child_by_field_name("left")
                        if left is not None and left.type == "attribute" and \
                                self.t(left.child_by_field_name("object")) == "self":
                            fname = self.t(left.child_by_field_name("attribute"))
                            if fname not in seen:
                                seen.add(fname)
                                raw = self.t(x.child_by_field_name("type"))
                                right = x.child_by_field_name("right")
                                if not raw and right is not None and right.type == "call":
                                    callee = self.t(right.child_by_field_name("function"))
                                    if re.match(r"^[A-Z]\w*$", callee.split(".")[-1]):
                                        raw = callee.split(".")[-1]
                                td.fields.append(Field(fname, raw, type_en(raw, name) if raw else ""))
                        elif left is not None and left.type == "identifier" and x.parent is not None \
                                and (x.parent == n.child_by_field_name("body") or x.parent.parent == n.child_by_field_name("body")):
                            fname = self.t(left)
                            if fname not in seen:
                                seen.add(fname)
                                td.fields.append(Field(fname, "", ""))
                self._add_type(td)

        # top-level constants and globals
        for n in self._top_level_nodes(root):
            ty = n.type
            if ty == "preproc_def":
                v = n.child_by_field_name("value")
                if v is not None:
                    self.constants[self.t(n.child_by_field_name("name"))] = self.t(v).strip()
            elif ty == "declaration" and self.lang in ("c", "cpp"):
                txt = self.t(n)
                for d in self.fields_of(n, "declarator"):
                    if self._has_func_declarator(d):
                        continue
                    name = self.c_decl_name(d)
                    if not name:
                        continue
                    words = txt.split()
                    if "const" in words or "constexpr" in words:
                        v = d.child_by_field_name("value")
                        self.constants[name] = self.t(v) if v is not None else "?"
                    else:
                        self.globals.add(name)
            elif ty == "const_item":
                self.constants[self.t(n.child_by_field_name("name"))] = self.t(n.child_by_field_name("value"))
            elif ty == "static_item":
                name = self.t(n.child_by_field_name("name"))
                if any(c.type == "mutable_specifier" for c in n.children):
                    self.globals.add(name)
                else:
                    self.constants[name] = self.t(n.child_by_field_name("value"))
            elif ty in ("expression_statement", "assignment") and self.lang == "python":
                a = n if ty == "assignment" else (n.named_children[0] if n.named_children else None)
                if a is not None and a.type == "assignment":
                    left = a.child_by_field_name("left")
                    right = a.child_by_field_name("right")
                    if left is not None and left.type == "identifier":
                        name = self.t(left)
                        if name.isupper() and right is not None and right.type in ("integer", "float", "string", "true", "false", "unary_operator"):
                            self.constants[name] = self.t(right)
                        else:
                            self.globals.add(name)
        self.module.globals = sorted(self.globals)

    def _add_type(self, td: TypeDef):
        td.bases = [b for b in td.bases if b]
        self.module.types.append(td)
        self.fields.setdefault(td.name, set()).update(f.name for f in td.fields)
        self.index.add_type(td.name, {f.name: f.type for f in td.fields}, td.bases)

    def collect_signatures(self):
        """Record what every method gives back, before any body is read, so calls
        on the results of other calls can be followed."""
        _CURRENT_LANG["v"] = self.lang

        def visit(n, owner):
            for c in n.children:
                if c.type in CLASS_TYPES[self.lang]:
                    visit(c, self._class_name(c) or owner)
                elif c.type in FUNC_TYPES[self.lang]:
                    try:
                        sig = self.signature(c, owner)
                    except Exception:
                        sig = None
                    if sig:
                        name, _q, own, _k, _p, ret, _s, _pub = sig
                        self.index.add_return(own, name, ret)
                else:
                    visit(c, owner)
        visit(self.tree.root_node, "")

    def _top_level_nodes(self, root):
        out = []
        stack = list(root.named_children)
        while stack:
            n = stack.pop(0)
            if n.type in ("namespace_definition", "declaration_list", "linkage_specification",
                          "mod_item", "namespace_declaration", "file_scoped_namespace_declaration",
                          "preproc_ifdef", "preproc_if", "preproc_else"):
                body = n.child_by_field_name("body")
                stack.extend(body.named_children if body is not None else n.named_children)
                continue
            out.append(n)
        return out

    def _has_func_declarator(self, d) -> bool:
        while d is not None:
            if d.type == "function_declarator":
                return True
            d = d.child_by_field_name("declarator")
        return False

    def c_decl_name(self, d) -> str:
        while d is not None:
            if d.type in ("identifier", "field_identifier", "type_identifier"):
                return self.t(d)
            if d.type in ("qualified_identifier", "destructor_name", "operator_name"):
                return self.t(d)
            nxt = d.child_by_field_name("declarator")
            if nxt is None:
                nxt = next((c for c in d.named_children if c.type in ("identifier", "field_identifier")
                            or c.type.endswith("declarator")), None)
            d = nxt
        return ""

    def c_full_type(self, decl_node, declarator, name: str) -> str:
        quals = " ".join(self.t(c) for c in decl_node.children if c.type == "type_qualifier")
        base = self.t(decl_node.child_by_field_name("type"))
        suffix = ""
        if declarator is not None:
            dt = self.t(declarator)
            if "=" in dt and declarator.type == "init_declarator":
                dt = self.t(declarator.child_by_field_name("declarator"))
            suffix = dt.replace(name, "", 1).replace(" ", "") if name else dt.replace(" ", "")
        return " ".join(x for x in (quals, base) if x) + suffix

    # ---------- pass 2: functions ----------
    def collect_functions(self):
        _CURRENT_LANG["v"] = self.lang
        self._visit(self.tree.root_node, owner="", outer_fn="")
        # make overloaded names unique
        counts: dict[str, int] = {}
        for f in self.module.functions:
            counts[f.qualname] = counts.get(f.qualname, 0) + 1
        for f in self.module.functions:
            if counts[f.qualname] > 1:
                f.qualname += "(" + ", ".join(p.type or "?" for p in f.params) + ")"
        return self.module

    def _visit(self, n, owner: str, outer_fn: str):
        for c in n.children:
            if c.type in CLASS_TYPES[self.lang]:
                name = self._class_name(c)
                self._visit(c, owner=name or owner, outer_fn="")
            elif c.type in FUNC_TYPES[self.lang]:
                fn = self.analyze(c, owner if not outer_fn else outer_fn)
                if fn is not None:
                    self.module.functions.append(fn)
                    self._visit(c, owner=owner, outer_fn=fn.qualname)
            else:
                self._visit(c, owner, outer_fn)

    def _class_name(self, c) -> str:
        if self.lang == "rust":
            node = c.child_by_field_name("type") or c.child_by_field_name("name")
            return re.sub(r"<.*>", "", self.t(node))
        return self.t(c.child_by_field_name("name"))

    def signature(self, n, owner):
        lang = self.lang
        params: list[Param] = []
        ret, name, self_mode, public, kind = "", "", "", None, "function"
        if lang in ("c", "cpp"):
            decl = n.child_by_field_name("declarator")
            ptr = ""
            while decl is not None and decl.type != "function_declarator":
                if decl.type == "pointer_declarator":
                    ptr += "*"
                elif decl.type == "reference_declarator":
                    ptr += "&"
                decl = decl.child_by_field_name("declarator") or \
                    next((c for c in decl.named_children if c.type.endswith("declarator")), None)
            if decl is None:
                return None
            name_node = decl.child_by_field_name("declarator")
            name = self.t(name_node)
            if "::" in name:
                parts = [re.sub(r"<.*?>", "", p) for p in name.split("::")]
                owner, name = parts[-2], parts[-1]
            rt = n.child_by_field_name("type")
            quals = " ".join(self.t(c) for c in n.children if c.type == "type_qualifier")
            ret = (" ".join(x for x in (quals, self.t(rt)) if x) + ptr) if rt is not None else ""
            if any(c.type == "type_qualifier" and self.t(c) == "const" for c in decl.children):
                self_mode = "read-only"
            elif owner:
                self_mode = "can change itself"
            for p in (decl.child_by_field_name("parameters").named_children
                      if decl.child_by_field_name("parameters") is not None else []):
                if p.type not in ("parameter_declaration", "optional_parameter_declaration"):
                    continue
                d = p.child_by_field_name("declarator")
                pname = self.c_decl_name(d) if d is not None else ""
                raw = self.c_full_type(p, d, pname)
                const = raw.startswith("const ")
                suffix = raw[len(raw.rstrip("*&[]0123456789")):] if raw else ""
                can = (("*" in suffix or "[" in raw or "&" in suffix) and not const)
                by_ref = raw.endswith("&") and not raw.endswith("&&") and not const
                params.append(Param(pname or "(unnamed)", raw, type_en(raw, owner), can, by_ref))
            if lang == "c" or not owner:
                public = "static" not in [self.t(c) for c in n.children if c.type == "storage_class_specifier"]
            else:
                public = self._cpp_access(n)
            if owner and name == owner:
                kind = "constructor"
            elif name.startswith("~"):
                kind = "destructor"
            elif owner:
                kind = "method"
        elif lang == "rust":
            name = self.t(n.child_by_field_name("name"))
            ret = self.t(n.child_by_field_name("return_type"))
            public = any(c.type == "visibility_modifier" for c in n.children)
            ps = n.child_by_field_name("parameters")
            for p in (ps.named_children if ps is not None else []):
                if p.type == "self_parameter":
                    st = self.t(p)
                    self_mode = "can change itself" if "mut" in st and "&" in st else \
                        "read-only" if "&" in st else "takes itself over"
                elif p.type == "parameter":
                    pat = p.child_by_field_name("pattern")
                    pname = next((self.t(x) for x in self.walk(pat) if x.type == "identifier"), self.t(pat))
                    raw = self.t(p.child_by_field_name("type"))
                    can = raw.startswith("&mut") or raw.startswith("*mut")
                    params.append(Param(pname, raw, type_en(raw, owner), can, False))
            if owner:
                kind = "method" if self_mode else ("constructor" if name in ("new", "default") or ret == "Self" else "function")
        elif lang == "csharp":
            name = self.t(n.child_by_field_name("name"))
            rt = n.child_by_field_name("returns") or n.child_by_field_name("type")
            ret = self.t(rt) if rt is not None else ""
            mods = [self.t(c) for c in n.children if c.type == "modifier"]
            public = "public" in mods or "internal" in mods
            if n.type == "constructor_declaration":
                kind = "constructor"
            elif n.type == "destructor_declaration":
                kind = "destructor"
            elif owner:
                kind = "method"
            if owner and "static" not in mods:
                self_mode = "can change itself"
            ps = n.child_by_field_name("parameters")
            for p in (ps.named_children if ps is not None else []):
                if p.type != "parameter":
                    continue
                pname = self.t(p.child_by_field_name("name"))
                raw = self.t(p.child_by_field_name("type"))
                ptxt = self.t(p)
                by_ref = ptxt.startswith("ref ") or ptxt.startswith("out ")
                can = by_ref or raw.endswith("[]") or (raw not in VALUE_TYPES_CS and not ptxt.startswith("in "))
                params.append(Param(pname, ("ref " if ptxt.startswith("ref ") else "out " if ptxt.startswith("out ") else "") + raw,
                                    type_en(raw, owner), can, by_ref))
        elif lang == "python":
            name = self.t(n.child_by_field_name("name"))
            ret = self.t(n.child_by_field_name("return_type"))
            public = not (name.startswith("_") and not name.endswith("__"))
            ps = n.child_by_field_name("parameters")
            first = True
            for p in (ps.named_children if ps is not None else []):
                if p.type == "identifier":
                    pname, raw = self.t(p), ""
                elif p.type in ("typed_parameter", "typed_default_parameter", "default_parameter"):
                    nm = p.child_by_field_name("name") or next((c for c in p.named_children if c.type == "identifier"), None)
                    pname, raw = self.t(nm), self.t(p.child_by_field_name("type"))
                elif p.type in ("list_splat_pattern", "dictionary_splat_pattern"):
                    pname, raw = self.t(p), ""
                else:
                    continue
                if first and owner and pname in ("self", "cls"):
                    self_mode = "can change itself" if pname == "self" else ""
                    first = False
                    continue
                first = False
                can = raw.split("[")[0] not in IMMUTABLE_PY
                params.append(Param(pname, raw, type_en(raw, owner) if raw else "", can, False))
            if owner:
                kind = "constructor" if name == "__init__" else "destructor" if name == "__del__" else "method"
        qual = f"{owner}.{name}" if owner else name
        return name, qual, owner, kind, params, ret, self_mode, public

    def _cpp_access(self, n):
        parent = n.parent
        if parent is None or parent.type != "field_declaration_list":
            return None
        access = "private" if parent.parent is not None and parent.parent.type == "class_specifier" else "public"
        for c in parent.children:
            if c == n or c.start_byte >= n.start_byte:
                break
            if c.type == "access_specifier":
                access = self.t(c).strip(":").strip()
        return access == "public"

    def analyze(self, n, owner: str) -> Function | None:
        body = n.child_by_field_name("body")
        if body is None:
            return None
        sig = self.signature(n, owner)
        if sig is None:
            return None
        name, qual, owner, kind, params, ret, self_mode, public = sig
        fn = Function(name=name, qualname=qual, owner=owner, kind=kind, params=params,
                      returns=ret, returns_en=type_en(ret, owner) if ret else "",
                      self_mode=self_mode, public=public,
                      start_line=self.line(n), end_line=n.end_point[0] + 1)
        fields = set(self.fields.get(owner, set()))
        for anc in self.index.lineage(owner)[1:]:
            fields |= set(self.fields.get(anc, set())) | set(self.index.field_types.get(anc, {}))
        ctx = Ctx(fn=fn, body=body, params={p.name: p for p in params}, owner=owner, fields=fields)
        ctx.types = {p.name: p.type for p in params if p.type}
        self.collect_locals(body, ctx)
        self.collect_local_types(body, ctx)
        self.find_aliases(body, ctx)
        if self.lang == "cpp" and kind == "constructor":
            for fi in self.walk(n):
                if fi.type == "field_initializer" and fi.named_children:
                    fname = self.t(fi.named_children[0])
                    fn.add(Fact(CHANGES, f"own:{fname}", f"its own `{fname}`", self.line(fi), short(self.t(fi))))
        if self.lang == "csharp" and any(self.t(c) == "unsafe" for c in n.children if c.type == "modifier"):
            fn.add(Fact(UNSAFE, "unsafe:method", "the whole function is marked `unsafe` (memory safety is not checked)", fn.start_line))
        self.scan(body, ctx, in_lambda=False)
        if self.lang == "rust":
            self.rust_tail(body, ctx)
        return fn

    # ---------- what type things are ----------
    def collect_local_types(self, body, ctx: Ctx):
        """Remember the declared (or obvious) type of each local variable, in source order."""
        for n in self.walk(body):
            ty = n.type
            if self.lang in ("c", "cpp") and ty in ("declaration", "for_range_loop", "condition_declaration"):
                base = self.t(n.child_by_field_name("type"))
                for d in self.fields_of(n, "declarator"):
                    nm = self.c_decl_name(d)
                    if not nm:
                        continue
                    if base in ("auto", "const auto", "decltype(auto)") or base.endswith(" auto"):
                        val = d.child_by_field_name("value") if d.type == "init_declarator" else None
                        if ty == "for_range_loop":
                            continue
                        cls = self.type_of(val, ctx) if val is not None else ""
                        if cls:
                            ctx.types[nm] = cls
                    else:
                        ctx.types[nm] = base
            elif self.lang == "rust" and ty == "let_declaration":
                pat = n.child_by_field_name("pattern")
                ids = [self.t(x) for x in self.walk(pat) if x.type == "identifier"] if pat is not None else []
                if len(ids) != 1:
                    continue
                tnode = n.child_by_field_name("type")
                if tnode is not None:
                    ctx.types[ids[0]] = self.t(tnode)
                else:
                    cls = self.type_of(n.child_by_field_name("value"), ctx)
                    if cls:
                        ctx.types[ids[0]] = cls
            elif self.lang == "csharp" and ty == "variable_declaration":
                base = self.t(n.child_by_field_name("type"))
                for d in n.named_children:
                    if d.type != "variable_declarator":
                        continue
                    nm = self.t(d.child_by_field_name("name") or d.named_children[0])
                    if base == "var":
                        vals = [c for c in d.named_children if c.type != "identifier"]
                        cls = self.type_of(vals[-1], ctx) if vals else ""
                        if cls:
                            ctx.types[nm] = cls
                    else:
                        ctx.types[nm] = base
            elif self.lang == "python" and ty == "assignment":
                left = n.child_by_field_name("left")
                if left is None or left.type != "identifier":
                    continue
                tnode = n.child_by_field_name("type")
                if tnode is not None:
                    ctx.types[self.t(left)] = self.t(tnode)
                else:
                    cls = self.type_of(n.child_by_field_name("right"), ctx)
                    if cls:
                        ctx.types[self.t(left)] = cls

    def type_of(self, n, ctx: Ctx) -> str:
        """The class name of an expression, when it can be known for certain. '' otherwise."""
        if n is None:
            return ""
        ty = n.type
        if ty in ("parenthesized_expression",) and n.named_children:
            return self.type_of(n.named_children[-1], ctx)
        if ty in ("this", "self", "this_expression") or self.t(n) in ("self", "this"):
            return ctx.owner
        if ty == "identifier":
            name = self.t(n)
            if name in ctx.types:
                return class_of(ctx.types[name])
            if name in ctx.fields and name not in ctx.locals and self.lang in ("cpp", "csharp"):
                return class_of(self.index.field_type(ctx.owner, name))
            if self.lang == "python" and name in self.index.classes:
                return ""
            return ""
        if ty in ("field_expression", "member_access_expression", "attribute"):
            base = n.child_by_field_name("argument") or n.child_by_field_name("value") or \
                n.child_by_field_name("expression") or n.child_by_field_name("object") or n.children[0]
            fld = n.child_by_field_name("field") or n.child_by_field_name("name") or n.child_by_field_name("attribute")
            bt = self.type_of(base, ctx)
            return class_of(self.index.field_type(bt, self.t(fld))) if bt else ""
        if ty == "pointer_expression":
            return self.type_of(n.child_by_field_name("argument"), ctx)
        if ty == "unary_expression" and self.lang == "rust" and n.named_children:
            return self.type_of(n.named_children[-1], ctx)
        if ty == "reference_expression" and n.named_children:
            return self.type_of(n.named_children[-1], ctx)
        if ty == "new_expression":
            return class_of(self.t(n.child_by_field_name("type")))
        if ty in ("object_creation_expression", "implicit_object_creation_expression"):
            return class_of(self.t(n.child_by_field_name("type")))
        if ty == "struct_expression":
            return class_of(self.t(n.child_by_field_name("name")))
        if ty in CALL_TYPES:
            f = n.child_by_field_name("function")
            if f is None:
                return ""
            if f.type in ("field_expression", "member_access_expression", "attribute"):
                base = f.child_by_field_name("argument") or f.child_by_field_name("value") or \
                    f.child_by_field_name("expression") or f.child_by_field_name("object") or f.children[0]
                fld = f.child_by_field_name("field") or f.child_by_field_name("name") or f.child_by_field_name("attribute")
                bt = self.type_of(base, ctx)
                return class_of(self.index.return_type(bt, self.t(fld))) if bt else ""
            name = re.sub(r"<.*>", "", self.t(f))
            m = re.match(r"^(?:std::)?make_(?:unique|shared)<(.+)>$", self.t(f))
            if m:
                return class_of(m.group(1))
            parts = re.split(r"::|\.", name)
            if len(parts) >= 2:
                cls = "" if parts[-2] == "Self" else parts[-2]
                cls = cls or ctx.owner
                if cls in self.index.classes:
                    rt = self.index.return_type(cls, parts[-1])
                    return class_of(rt) if rt else ""
                return ""
            if name in self.index.classes:          # Foo(...) builds a Foo
                return name
            if ctx.owner:
                rt = self.index.return_type(ctx.owner, name)
                if rt:
                    return class_of(rt)
            return class_of(self.index.return_type("", name))
        return ""

    # ---------- locals and aliases ----------
    def collect_locals(self, body, ctx: Ctx):
        L = ctx.locals
        for n in self.walk(body):
            ty = n.type
            if self.lang in ("c", "cpp"):
                if ty in ("declaration", "for_range_loop", "condition_declaration") or \
                        (ty == "parameter_declaration" and n.parent is not None and n.parent.parent is not None
                         and n.parent.parent.type in ("abstract_function_declarator", "lambda_declarator", "catch_clause")):
                    for d in self.fields_of(n, "declarator"):
                        nm = self.c_decl_name(d)
                        if nm:
                            L.add(nm)
                if ty == "structured_binding_declarator":
                    L.update(self.t(c) for c in n.named_children if c.type == "identifier")
                if ty == "parameter_declaration" and n.parent is not None and n.parent.type == "parameter_list" \
                        and self.inside(body, n):
                    nm = self.c_decl_name(n.child_by_field_name("declarator"))
                    if nm:
                        L.add(nm)
            elif self.lang == "rust":
                pat = None
                if ty in ("let_declaration", "for_expression", "let_condition"):
                    pat = n.child_by_field_name("pattern")
                elif ty in ("closure_parameters", "match_pattern"):
                    pat = n
                if pat is not None:
                    L.update(self.t(x) for x in self.walk(pat) if x.type == "identifier")
            elif self.lang == "csharp":
                if ty == "variable_declarator":
                    nm = n.child_by_field_name("name") or (n.named_children[0] if n.named_children else None)
                    L.add(self.t(nm))
                elif ty == "foreach_statement":
                    L.add(self.t(n.child_by_field_name("left")))
                elif ty in ("declaration_expression", "catch_declaration"):
                    L.add(self.t(n.child_by_field_name("name")))
                elif ty == "parameter" and self.inside(body, n):
                    L.add(self.t(n.child_by_field_name("name")))
                elif ty == "implicit_parameter":
                    L.add(self.t(n))
            elif self.lang == "python":
                targets = []
                if ty in ("assignment", "augmented_assignment", "for_statement", "for_in_clause"):
                    targets.append(n.child_by_field_name("left"))
                elif ty == "as_pattern_target":
                    targets.append(n)
                elif ty == "named_expression":
                    targets.append(n.child_by_field_name("name"))
                elif ty == "lambda_parameters":
                    targets.append(n)
                elif ty in ("global_statement", "nonlocal_statement"):
                    ctx.py_globals.update(self.t(c) for c in n.named_children)
                for tg in targets:
                    if tg is None:
                        continue
                    if tg.type == "identifier":
                        L.add(self.t(tg))
                    elif tg.type in ("pattern_list", "tuple_pattern", "list_pattern", "tuple",
                                     "expression_list", "lambda_parameters", "as_pattern_target"):
                        L.update(self.t(x) for x in self.walk(tg) if x.type == "identifier"
                                 and x.parent is not None and x.parent.type not in ("attribute", "subscript"))
        L -= ctx.py_globals

    def find_aliases(self, body, ctx: Ctx):
        """Local names that point into something the caller passed in."""
        mutable_params = {p.name for p in ctx.fn.params if p.can_change}
        for n in self.walk(body):
            src_node, targets = None, []
            if self.lang == "rust" and n.type == "for_expression":
                for name, source in self.rust_bind(n.child_by_field_name("pattern"), n.child_by_field_name("value")):
                    self._alias_from(name, source, ctx, mutable_params)
                continue
            elif self.lang == "rust" and n.type == "let_declaration":
                src_node = n.child_by_field_name("value")
                st = self.t(src_node) if src_node is not None else ""
                if st.startswith("&mut") or "_mut(" in st:
                    targets = [self.t(x) for x in self.walk(n.child_by_field_name("pattern")) if x.type == "identifier"]
            elif self.lang == "cpp" and n.type == "for_range_loop":
                d = n.child_by_field_name("declarator")
                if d is not None and d.type == "reference_declarator" and "const" not in self.t(n.child_by_field_name("type")):
                    src_node = n.child_by_field_name("right")
                    targets = [self.c_decl_name(d)]
            elif self.lang in ("c", "cpp") and n.type == "init_declarator":
                d = n.child_by_field_name("declarator")
                if d is not None and d.type in ("pointer_declarator", "reference_declarator"):
                    decl = n.parent
                    if decl is not None and "const" not in [self.t(c) for c in decl.children if c.type == "type_qualifier"]:
                        src_node = n.child_by_field_name("value")
                        targets = [self.c_decl_name(d)]
            if src_node is None or not targets:
                continue
            for tname in targets:
                self._alias_from(tname, src_node, ctx, mutable_params)

    def _alias_from(self, name: str, src_node, ctx: Ctx, mutable_params: set[str]):
        if not name or src_node is None:
            return
        segs = self.chain(src_node)
        root = segs[0].lstrip("&").replace("mut ", "").strip()
        if root in ctx.aliases:
            ctx.aliases[name] = ctx.aliases[root]
        elif root in mutable_params:
            ctx.aliases[name] = root
        elif root in ("self", "this") and len(segs) > 1 and segs[1] not in ("()", "[]", "*"):
            ctx.aliases[name] = f"own:{segs[1]}"
        elif root in ctx.fields and root not in ctx.locals and root not in ctx.params and self.lang in ("cpp", "csharp"):
            ctx.aliases[name] = f"own:{root}"

    _ITER_ADAPTERS = re.compile(r"^(iter|iter_mut|into_iter|chunks|chunks_mut|chunks_exact|chunks_exact_mut|"
                                r"windows|filter|filter_map|map|take|skip|step_by|rev|cloned|copied|"
                                r"iter_samples|iter_blocks|as_slice|as_mut_slice|as_slice_mut|"
                                r"split_at_mut|values_mut|values|keys|drain)$")

    def rust_bind(self, pat, val) -> list[tuple[str, object]]:
        """Pair the names a Rust `for` pattern binds with the expression each one comes from.
        Understands .enumerate() and .zip(); other iterator steps pass the source through."""
        if pat is None or val is None:
            return []
        while val.type in ("parenthesized_expression", "reference_expression") and val.named_children:
            val = val.named_children[-1]
        if pat.type in ("mut_pattern", "ref_pattern", "reference_pattern") and pat.named_children:
            return self.rust_bind(pat.named_children[-1], val)
        if pat.type == "identifier":
            return [(self.t(pat), val)]
        if val.type == "call_expression":
            f = val.child_by_field_name("function")
            if f is not None and f.type == "field_expression":
                method = self.t(f.child_by_field_name("field"))
                recv = f.child_by_field_name("value")
                elems = [c for c in pat.named_children] if pat.type == "tuple_pattern" else []
                if method == "enumerate" and len(elems) == 2:
                    return self.rust_bind(elems[1], recv)
                if method == "zip" and len(elems) == 2:
                    args = val.child_by_field_name("arguments")
                    other = args.named_children[0] if args is not None and args.named_children else None
                    return self.rust_bind(elems[0], recv) + self.rust_bind(elems[1], other)
                if self._ITER_ADAPTERS.match(method):
                    return self.rust_bind(pat, recv)
        # anything else: every name in the pattern comes from this value
        return [(self.t(x), val) for x in self.walk(pat) if x.type == "identifier"]

    # ---------- expression chains ----------
    def chain(self, n) -> list[str]:
        if n is None:
            return [""]
        ty = n.type
        if ty == "field_expression":
            base = n.child_by_field_name("argument") or n.child_by_field_name("value")
            f = n.child_by_field_name("field")
            return self.chain(base) + [self.t(f)] if base is not None and f is not None else [self.t(n)]
        if ty == "member_access_expression":
            base = n.child_by_field_name("expression") or n.children[0]
            return self.chain(base) + [self.t(n.child_by_field_name("name"))]
        if ty == "attribute":
            return self.chain(n.child_by_field_name("object")) + [self.t(n.child_by_field_name("attribute"))]
        if ty in ("subscript_expression", "index_expression", "element_access_expression", "subscript"):
            base = n.child_by_field_name("argument") or n.child_by_field_name("expression") or \
                n.child_by_field_name("value") or n.named_children[0]
            return self.chain(base) + ["[]"]
        if ty == "pointer_expression":
            arg = n.child_by_field_name("argument")
            return self.chain(arg) + (["*"] if self.t(n).lstrip().startswith("*") else [])
        if ty == "unary_expression" and self.lang == "rust" and self.t(n).startswith("*"):
            return self.chain(n.named_children[-1]) + ["*"]
        if ty in ("parenthesized_expression", "reference_expression") and n.named_children:
            return self.chain(n.named_children[-1])
        if ty in ("this", "self", "this_expression", "identifier", "field_identifier",
                  "qualified_identifier", "scoped_identifier"):
            return [self.t(n)]
        if ty in CALL_TYPES:
            return self.chain(n.child_by_field_name("function")) + ["()"]
        return [self.t(n)]

    def classify(self, segs: list[str], ctx: Ctx, contents: bool):
        """Decide what a write to `segs` touches. None means: only a local variable."""
        root, rest = segs[0], segs[1:]
        deep = contents or bool(rest)
        if root in ("self", "this"):
            fld = next((s for s in rest if s not in ("*", "[]", "()")), None)
            if fld is None:
                return ("own:*", "itself") if deep else None
            return f"own:{fld}", f"its own `{fld}`"
        if root in ctx.aliases:
            target = ctx.aliases[root]
            if self.lang == "rust" and not deep:
                return None   # `x = ...` on a Rust binding just points the local name elsewhere
            if target.startswith("own:"):
                return target, f"its own `{target[4:]}`"
            return f"param:{target}", f"the contents of `{target}`"
        if root in ctx.params:
            p = ctx.params[root]
            if not deep:
                return (f"caller:{root}", f"the caller's own `{root}` (it replaces it)") if p.by_ref else None
            if not p.can_change:
                return None
            sub = next((s for s in rest if s not in ("*", "[]", "()")), None)
            if sub and self.lang in ("c", "cpp", "rust", "csharp", "python") and rest and rest[0] not in ("[]", "*"):
                return f"param:{root}.{sub}", f"`{sub}` inside `{root}`"
            return f"param:{root}", f"the contents of `{root}`"
        if root in ctx.locals:
            return None
        if root in ctx.fields and self.lang in ("cpp", "csharp"):
            return f"own:{root}", f"its own `{root}`"
        if root in self.globals or root in ctx.py_globals:
            return f"global:{root}", f"the global `{root}`"
        if self.lang == "python" and not deep:
            return None
        if not root or not re.match(r"^[A-Za-z_][\w:]*$", root):
            return None
        return f"outside:{root}", f"`{root}` (defined outside this function)"

    # ---------- the main scan ----------
    def scan(self, n, ctx: Ctx, in_lambda: bool):
        for c in n.children:
            if c.type in FUNC_TYPES[self.lang] or c.type in CLASS_TYPES[self.lang]:
                continue
            if c.type in LAMBDAS:
                handoff = self._deferred_by(c)
                if handoff:
                    self.on_deferred(c, handoff, ctx)
                    continue
            lam = in_lambda or c.type in LAMBDAS
            self.on_node(c, ctx, lam)
            self.scan(c, ctx, lam)

    def _deferred_by(self, lam) -> str:
        """If this lambda is handed to something that runs it later or on another thread
        (runOnMsgThreadAsync, MessageManager::callAsync, std::thread, tokio::spawn…), return
        that call's name. Lambdas given to anything else are treated as running right away."""
        p = lam.parent
        while p is not None and p.type in ("argument", "arguments", "argument_list", "parenthesized_expression"):
            p = p.parent
        if p is None:
            return ""
        if p.type in CALL_TYPES:
            name = self.callee_name(p.child_by_field_name("function"))
        elif p.type in ("init_declarator", "declaration", "object_creation_expression"):
            name = self.t(p.child_by_field_name("type") or (p.parent.child_by_field_name("type") if p.parent is not None else None))
        else:
            return ""
        last = re.sub(r"<.*>", "", name).replace("::", ".").replace("->", ".").split(".")[-1]
        if P.matches(name, P.DEFERRED) or re.search(r"(?i)async|later|deferred", last) \
                or re.search(r"\b(std::)?j?thread\b", name):
            return name
        return ""

    def on_deferred(self, lam, handoff: str, ctx: Ctx):
        calls = []
        for x in self.walk(lam):
            if x.type in CALL_TYPES:
                nm = re.sub(r"^(self\.|this->|this\.)", "", self.callee_name(x.child_by_field_name("function")))
                if nm not in calls:
                    calls.append(nm)
            elif x.type == "macro_invocation":
                nm = self.t(x.child_by_field_name("macro")) + "!"
                if nm not in calls:
                    calls.append(nm)
        what = ", ".join(f"`{c}()`" for c in calls[:5]) or "some code"
        if len(calls) > 5:
            what += f" and {len(calls) - 5} more"
        ctx.fn.add(Fact(DEFERS, f"defer:{handoff}:{'|'.join(calls)}",
                        f"hands {what} to `{handoff}` to run later or on another thread",
                        self.line(lam), short(self.t(lam).split(chr(10))[0], 60)))

    def on_node(self, n, ctx: Ctx, in_lambda: bool):
        ty, fn = n.type, ctx.fn
        line = self.line(n)

        # writes
        if ty in ("assignment_expression", "compound_assignment_expr", "assignment", "augmented_assignment"):
            self.on_write(n.child_by_field_name("left"), ctx, n)
        elif ty == "update_expression":
            self.on_write(n.child_by_field_name("argument"), ctx, n)
        elif ty in ("postfix_unary_expression", "prefix_unary_expression") and ("++" in self.t(n) or "--" in self.t(n)):
            if n.named_children:
                self.on_write(n.named_children[0], ctx, n)

        # calls
        elif ty in CALL_TYPES or ty == "macro_invocation":
            self.on_call(n, ctx)
        elif ty == "new_expression" and n.child_by_field_name("placement") is None:
            fn.add(Fact(ALLOCATES, f"alloc:new {self.t(n.child_by_field_name('type'))}",
                        f"allocates memory: `{short(self.t(n), 50)}`", line, short(self.t(n))))
        elif ty == "delete_expression":
            target = self.t(n.named_children[-1]) if n.named_children else self.t(n)
            fn.add(Fact(FREES, f"free:{target}", f"frees memory: `{short(self.t(n))}`", line))
        elif ty in ("object_creation_expression", "array_creation_expression", "implicit_object_creation_expression"):
            tname = self.t(n.child_by_field_name("type"))
            if P.matches(tname, P.IO["csharp"]) or tname in P.IO_TYPES:
                fn.add(Fact(IO, f"io:{tname}", f"files/console/network: creates a `{tname}`", line, short(self.t(n))))
            if not any(a.type in THROW_TYPES for a in self._ancestors(n, ctx)):
                fn.add(Fact(ALLOCATES, f"alloc:new {tname}", f"may allocate memory: `{short(self.t(n), 50)}`", line, short(self.t(n))))
        elif ty == "declaration" and self.lang == "cpp":
            tt = self.t(n.child_by_field_name("type"))
            if any(lt in tt for lt in P.LOCK_TYPES):
                fn.add(Fact(LOCKS, f"lock:{tt}", f"takes a lock: `{short(self.t(n), 60)}`", line, short(self.t(n))))
            elif any(tt.startswith(at) for at in P.IO_TYPES):
                fn.add(Fact(IO, f"io:{tt}", f"files/console/network: creates a `{tt}`", line, short(self.t(n))))
            elif any(tt.startswith(at) for at in P.ALLOC_TYPES) and ("(" in self.t(n) or "=" in self.t(n) or "{" in self.t(n)):
                fn.add(Fact(ALLOCATES, f"alloc:local {tt}", f"may allocate memory: makes a local `{short(tt, 40)}`", line, short(self.t(n))))
        elif ty == "qualified_identifier" and self.lang == "cpp" and self.t(n) in P.IO["cpp"]:
            fn.add(Fact(IO, f"io:{self.t(n)}", f"files/console/network: uses `{self.t(n)}`", line, short(self.t(n.parent))))
        elif ty == "lock_statement":
            target = self.t(n.named_children[0]) if n.named_children else "?"
            fn.add(Fact(LOCKS, f"lock:{target}", f"takes a lock on `{target}`", line, short(self.t(n).split("\n")[0])))
        elif ty == "with_statement" and self.lang == "python":
            for item in self.walk(n):
                if item.type == "with_item" and "lock" in self.t(item).lower():
                    fn.add(Fact(LOCKS, f"lock:{self.t(item)}", f"takes a lock: `{self.t(item)}`", line))

        # control flow
        elif ty in RETURN_TYPES and not in_lambda:
            self.on_return(n, ctx)
        elif ty in THROW_TYPES and not in_lambda:
            val = next((c for c in n.named_children if c.type not in COMMENT_TYPES), None)
            what = short(self.t(val), 60) if val is not None else ""
            conds = self.conditions(n, ctx)
            if not what:
                text = "passes the error it is handling on to the caller"
            elif conds:
                text = f"If {self.join(conds)}, it throws `{what}`"
            else:
                text = f"throws `{what}`"
            fn.add(Fact(THROWS, f"throw:{'|'.join(conds)}:{what}", text, line, short(self.t(n))))
        elif ty == "try_expression":
            inner = short(self.t(n.named_children[0]), 50) if n.named_children else "?"
            fn.add(Fact(ERRORS, f"try:{inner}",
                        f"if `{inner}` fails, it stops and hands that error to the caller (the `?`)", line, short(self.t(n))))
        elif ty == "assert_statement":
            cond = n.named_children[0] if n.named_children else None
            fn.add(Fact(PANICS, f"assert:{self.t(cond)}",
                        f"fails (AssertionError) unless {self.expr_en(cond, boolean=True)}", line, short(self.t(n))))
        elif ty in LOOP_TYPES:
            d = self.loop_en(n, ctx)
            fn.add(Fact(LOOPS, f"loop:{d}", d, line, short(self.t(n).split("\n")[0], 60)))
        elif ty in ("unsafe_block", "unsafe_statement", "fixed_statement"):
            fn.add(Fact(UNSAFE, f"unsafe:{line}", "uses an `unsafe` block (memory safety is not checked inside)", line))

        # numbers and constants
        elif ty in NUMBER_TYPES:
            if not self._in_loop_header(n, ctx):
                v = norm_number(self.t(n))
                fn.add(Fact(NUMBERS, f"number:{v}", v, line))
        elif ty == "identifier" and self.t(n) in self.constants and self.t(n) not in ctx.locals \
                and self.t(n) not in ctx.params:
            name = self.t(n)
            fn.add(Fact(NUMBERS, f"const:{name}", f"`{name}` = {short(self.constants[name], 40)}", line))

        # reads of its own state / globals / struct fields it was handed
        self.on_read(n, ctx)

    def _ancestors(self, n, ctx):
        p = n.parent
        while p is not None and p != ctx.body:
            yield p
            p = p.parent

    def _in_loop_header(self, n, ctx) -> bool:
        child = n
        for p in self._ancestors(n, ctx):
            if p.type in ("for_statement",) and self.lang != "python":
                for fname in ("initializer", "update"):
                    for f in self.fields_of(p, fname):
                        if self.inside(f, n):
                            return True
                return False
            if p.type == "range_expression":
                s = self.t(p)
                if s.startswith("0..") and self.t(n) == "0":
                    return True
            child = p
        return False

    # ---------- handlers ----------
    def on_write(self, target, ctx: Ctx, stmt, contents=False):
        if target is None:
            return
        if target.type in ("pattern_list", "tuple_pattern", "list_pattern", "tuple", "expression_list"):
            for c in target.named_children:
                self.on_write(c, ctx, stmt, contents)
            return
        r = self.classify(self.chain(target), ctx, contents)
        if r:
            key, phrase = r
            ctx.fn.add(Fact(CHANGES, key, phrase, self.line(stmt), short(self.t(stmt))))

    def callee_name(self, n) -> str:
        if n is None:
            return "?"
        ty = n.type
        if ty in ("field_expression", "member_access_expression", "attribute"):
            base = n.child_by_field_name("argument") or n.child_by_field_name("value") or \
                n.child_by_field_name("expression") or n.child_by_field_name("object") or n.children[0]
            fld = n.child_by_field_name("field") or n.child_by_field_name("name") or n.child_by_field_name("attribute")
            sep = "->" if self.lang in ("c", "cpp") and "->" in [self.t(c) for c in n.children] else "."
            return self.callee_name(base) + sep + self.t(fld)
        if ty in CALL_TYPES:
            return self.callee_name(n.child_by_field_name("function")) + "()"
        if ty in ("generic_function", "template_function"):
            inner = n.child_by_field_name("function") or n.child_by_field_name("name")
            return self.callee_name(inner)
        if ty in ("string_literal", "string", "raw_string_literal", "interpolated_string_expression"):
            return '"…"'
        if ty == "parenthesized_expression" and n.named_children:
            return "(" + self.callee_name(n.named_children[0]) + ")"
        return short(self.t(n), 60)

    def call_target(self, n, callee, ctx: Ctx) -> tuple[str, str, str]:
        """(target, recv_key, recv_text) for a call. target is 'Class::method#argc' when the
        class is known, '::name#argc' for a plain function, '' when it can't be known."""
        if callee is None:
            return "", "", ""
        args = n.child_by_field_name("arguments")
        argc = len([a for a in args.named_children if a.type not in COMMENT_TYPES]) if args is not None else 0
        if callee.type in ("generic_function", "template_function"):
            callee = callee.child_by_field_name("function") or callee.child_by_field_name("name") or callee
        if callee.type in ("field_expression", "member_access_expression", "attribute"):
            base = callee.child_by_field_name("argument") or callee.child_by_field_name("value") or \
                callee.child_by_field_name("expression") or callee.child_by_field_name("object") or callee.children[0]
            fld = callee.child_by_field_name("field") or callee.child_by_field_name("name") or \
                callee.child_by_field_name("attribute")
            method = re.sub(r"<.*>", "", self.t(fld))
            cls = self.type_of(base, ctx)
            if not cls:
                return "", "", ""
            segs = self.chain(base)
            if segs and segs[0] in ("self", "this") and len(segs) == 1:
                return f"{cls}.{method}#{argc}", "own:*", "itself"
            r = self.classify(segs, ctx, contents=True)
            rk, rt = r if r else ("", "")
            return f"{cls}.{method}#{argc}", rk, rt
        name = re.sub(r"<[^<>]*>", "", re.sub(r"<[^<>]*>", "", self.t(callee)))
        parts = [p for p in re.split(r"::|\.", name) if p]
        if len(parts) >= 2:
            cls = ctx.owner if parts[-2] == "Self" else parts[-2]
            return f"{cls}::{parts[-1]}#{argc}", "", ""
        if len(parts) == 1 and re.match(r"^\w+$", parts[0]):
            if ctx.owner and self.lang in ("cpp", "csharp") and \
                    any(self.index.methods.get((c, parts[0])) or self.index.returns.get((c, parts[0]))
                        for c in self.index.lineage(ctx.owner)):
                return f"{ctx.owner}.{parts[0]}#{argc}", "own:*", "itself"
            return f"::{parts[0]}#{argc}", "", ""
        return "", "", ""

    def on_call(self, n, ctx: Ctx):
        fn, line, lang = ctx.fn, self.line(n), self.lang
        callee = None
        if n.type == "macro_invocation":
            name = self.t(n.child_by_field_name("macro")) + "!"
        else:
            callee = n.child_by_field_name("function")
            name = self.callee_name(callee)
        last = name.replace("::", ".").replace("->", ".").split(".")[-1]
        code = short(self.t(n))
        if last in P.QUIET_CALLS.get(lang, set()) or name in P.QUIET_CALLS.get(lang, set()):
            return
        shown = re.sub(r"^(self\.|this->|this\.)", "", name)
        fn.add(Fact(CALLS, f"call:{name}", shown, line, code, *self.call_target(n, callee, ctx)))

        conds = self.conditions(n, ctx)
        when = f"If {self.join(conds)}, it " if conds else ""
        if (m := P.matches(name, P.ALLOC[lang])):
            fn.add(Fact(ALLOCATES, f"alloc:{shown}", f"may allocate memory: `{short(shown, 50)}(…)`", line, code))
        if P.matches(name, P.FREE[lang]):
            args = n.child_by_field_name("arguments")
            first = args.named_children[0] if args is not None and args.named_children else None
            target = self.t(first) if first is not None else shown
            fn.add(Fact(FREES, f"free:{target}", f"frees memory: `{code}`", line, code))
        if P.matches(name, P.LOCK[lang]):
            fn.add(Fact(LOCKS, f"lock:{shown}", f"takes or waits on a lock: `{short(shown, 50)}()`", line, code))
        if P.matches(name, P.IO[lang]):
            fn.add(Fact(IO, f"io:{shown}", f"files/console/network: `{short(shown, 50)}`", line, code))
        if (m := P.matches(name, P.PANIC[lang])):
            if m in ("unwrap", "expect"):
                base = name.rsplit(".", 1)[0]
                fn.add(Fact(PANICS, f"panic:{m}:{base}",
                            f"crashes (panics) if `{short(base, 50)}` has no value or failed (`.{m}()`)", line, code))
            elif m in P.DEBUG_ONLY or (lang in ("c", "cpp") and m == "assert"):
                args = self.t(n).split("(", 1)[-1].rstrip(")").strip() if "(" in self.t(n) else ""
                what = f"if `{short(args, 50)}` is not true" if args else "when it reaches this line"
                fn.add(Fact(DEBUG, f"debugassert:{short(args)}",
                            f"stops a debug build {what} (`{m}`, switched off in release builds)", line, code))
            elif m.startswith("assert") or m in ("Trace.Assert",):
                args = self.t(n).split("(", 1)[-1].rstrip(")") if "(" in self.t(n) else ""
                fn.add(Fact(PANICS, f"assert:{short(args)}",
                            f"crashes if `{short(args, 50)}` is not true (`{m}`)", line, code))
            else:
                fn.add(Fact(PANICS, f"panic:{shown}:{'|'.join(conds)}",
                            f"{when or ''}{'stops' if when else 'Stops'} the whole program: `{short(code, 50)}`", line, code))
        if callee is not None and callee.type in ("field_expression", "member_access_expression", "attribute") \
                and last in P.MUTATING[lang]:
            base = callee.child_by_field_name("argument") or callee.child_by_field_name("value") or \
                callee.child_by_field_name("expression") or callee.child_by_field_name("object")
            self.on_write(base, ctx, n, contents=True)

    def on_return(self, n, ctx: Ctx):
        fn = ctx.fn
        val = next((c for c in n.named_children if c.type not in COMMENT_TYPES), None)
        vt = short(self.t(val), 60) if val is not None else ""
        conds = self.conditions(n, ctx)
        is_err = self.lang == "rust" and vt.startswith("Err(")
        if conds:
            gives = f"gives back the error `{vt}`" if is_err else (f"gives back `{vt}`" if vt else "gives back nothing")
            kind = ERRORS if is_err else STOPS
            fn.add(Fact(kind, f"{kind}:{'|'.join(conds)}:{vt}",
                        f"If {self.join(conds)}, it stops early and {gives}", self.line(n), short(self.t(n))))
        elif is_err:
            fn.add(Fact(ERRORS, f"err:{vt}", f"gives back the error `{vt}`", self.line(n), short(self.t(n))))
        if vt:
            fn.add(Fact(RETURNS, f"returns:{vt}", f"`{vt}`", self.line(n)))

    def rust_tail(self, body, ctx: Ctx):
        kids = [c for c in body.named_children if c.type not in COMMENT_TYPES]
        if not kids:
            return
        last = kids[-1]
        if last.type.endswith("_statement") or last.type in ("let_declaration", "empty_statement") \
                or last.type.endswith("_item"):
            return
        vt = short(self.t(last), 60)
        if vt.startswith("Err("):
            ctx.fn.add(Fact(ERRORS, f"err:{vt}", f"gives back the error `{vt}`", self.line(last)))
        ctx.fn.add(Fact(RETURNS, f"returns:{vt}", f"`{vt}`", self.line(last)))

    def on_read(self, n, ctx: Ctx):
        ty = n.type
        parent = n.parent
        if parent is None:
            return
        # never count the left side of a plain `=` as a read
        if parent.type in ("assignment_expression", "assignment") and parent.child_by_field_name("left") == n:
            op = parent.child_by_field_name("operator")
            if op is None or self.t(op) == "=":
                return
        # method calls on itself are calls, not reads
        if parent.type in CALL_TYPES and parent.child_by_field_name("function") == n:
            return
        key = phrase = None
        if ty in ("field_expression", "member_access_expression", "attribute"):
            segs = self.chain(n)
            if len(segs) == 2 and segs[0] in ("self", "this"):
                # skip `self.history` in `self.history.append(...)`: that is a change, not a read
                if parent.type in ("field_expression", "member_access_expression", "attribute") and \
                        parent.parent is not None and parent.parent.type in CALL_TYPES:
                    last = self.t(parent.child_by_field_name("field") or parent.child_by_field_name("name")
                                  or parent.child_by_field_name("attribute"))
                    if last in P.MUTATING[self.lang]:
                        return
                key, phrase = f"own:{segs[1]}", f"its own `{segs[1]}`"
            elif len(segs) == 2 and self.lang in ("c", "cpp") and segs[0] in ctx.params and "->" in self.t(n):
                key, phrase = f"param:{segs[0]}.{segs[1]}", f"`{segs[1]}` inside `{segs[0]}`"
        elif ty == "identifier":
            name = self.t(n)
            if name in ctx.locals or name in ctx.params or name in ctx.aliases:
                return
            # skip names that are really the field part of a.b
            if parent.type in ("member_access_expression",) and parent.child_by_field_name("name") == n:
                return
            if parent.type in ("field_expression", "attribute", "qualified_identifier", "scoped_identifier",
                               "invocation_expression", "object_creation_expression", "generic_name"):
                if parent.type != "field_expression" or parent.child_by_field_name("argument") != n:
                    return
            if name in ctx.fields and self.lang in ("cpp", "csharp"):
                if parent.type in ("field_expression", "member_access_expression") and parent.parent is not None \
                        and parent.parent.type in CALL_TYPES:
                    last = self.t(parent.child_by_field_name("field") or parent.child_by_field_name("name"))
                    if last in P.MUTATING[self.lang]:
                        return
                key, phrase = f"own:{name}", f"its own `{name}`"
            elif name in self.globals:
                key, phrase = f"global:{name}", f"the global `{name}`"
        if key:
            ctx.fn.add(Fact(READS, key, phrase, self.line(n)))

    # ---------- conditions in plain English ----------
    def conditions(self, n, ctx: Ctx) -> list[str]:
        clauses = []
        child = n
        for p in self._ancestors(n, ctx):
            if p.type in IF_TYPES:
                cond = p.child_by_field_name("condition")
                if cond is not None and not self.inside(cond, n):
                    cons = p.child_by_field_name("consequence")
                    alts = self.fields_of(p, "alternative")
                    if self.inside(cons, n):
                        clauses.append(self.cond_en(cond, True))
                    elif any(self.inside(a, n) for a in alts):
                        clauses.append(self.cond_en(cond, False))
            elif p.type == "match_arm":
                pat = p.child_by_field_name("pattern")
                m = p.parent.parent if p.parent is not None else None
                scrut = self.t(m.child_by_field_name("value")) if m is not None and m.type == "match_expression" else "the value"
                clauses.append(f"`{short(scrut, 40)}` matches `{short(self.t(pat), 40)}`")
            elif p.type in ("case_statement", "switch_section", "case_clause"):
                head = self.t(p).split(":")[0].split("\n")[0]
                clauses.append(f"it is in the `{short(head, 40)}` case")
            elif p.type in ("catch_clause", "except_clause"):
                clauses.append("it is handling an error")
            child = p
        clauses.reverse()
        return clauses

    @staticmethod
    def join(clauses: list[str]) -> str:
        return " and ".join(clauses)

    def _unwrap(self, n):
        while n is not None and n.type in ("parenthesized_expression", "condition_clause") and n.named_children:
            n = n.child_by_field_name("value") or n.named_children[0]
        return n

    def cond_en(self, cond, positive: bool) -> str:
        return self.expr_en(cond, boolean=True) if positive else self.negate_en(cond)

    def _logic(self, n) -> str:
        b = self._binary(self._unwrap(n)) if n is not None else None
        if b and b[1] in ("&&", "and"):
            return "and"
        if b and b[1] in ("||", "or"):
            return "or"
        return ""

    def _part(self, n, parent_op: str, negate: bool = False) -> str:
        """Render one side of an and/or, adding brackets when the logic mixes."""
        s = self.negate_en(n) if negate else self.expr_en(n, boolean=True)
        inner = self._logic(n)
        if negate and inner:
            inner = "or" if inner == "and" else "and"
        if inner and inner != parent_op:
            return f"({s})"
        return s

    def _binary(self, n):
        """(left, op, right) for a comparison or logic expression, or None."""
        if n.type in ("binary_expression", "boolean_operator"):
            left, right = n.child_by_field_name("left"), n.child_by_field_name("right")
            op = n.child_by_field_name("operator")
            ops = self.t(op) if op is not None else next((self.t(c) for c in n.children if not c.is_named), "")
            if left is not None and right is not None:
                return left, ops, right
        if n.type == "comparison_operator" and len(n.named_children) == 2:
            l, r = n.named_children
            ops = " ".join(self.t(c) for c in n.children if not c.is_named)
            return l, ops, r
        return None

    def expr_en(self, n, boolean: bool = False) -> str:
        n = self._unwrap(n)
        if n is None:
            return "?"
        b = self._binary(n)
        if b:
            l, op, r = b
            if op in ("&&", "and"):
                return f"{self._part(l, 'and')} and {self._part(r, 'and')}"
            if op in ("||", "or"):
                return f"{self._part(l, 'or')} or {self._part(r, 'or')}"
            if op in OP_EN:
                if self.t(r) in NULLS and op in ("==", "is"):
                    return f"{self.expr_en(l)} is missing (null)"
                if self.t(r) in NULLS and op in ("!=", "is not"):
                    return f"{self.expr_en(l)} exists (not null)"
                return f"{self.expr_en(l)} {OP_EN[op]} {self.expr_en(r)}"
        txt = self.t(n)
        if n.type in ("unary_expression", "not_operator", "prefix_unary_expression") and \
                (txt.startswith("!") or txt.startswith("not ")) and n.named_children:
            return self.negate_en(n.named_children[-1])
        ln = self._length_of(n)
        if ln:
            return f"the length of `{ln}`"
        emp = self._is_empty(n)
        if emp:
            return f"`{emp}` is empty"
        if n.type == "identifier" and txt in self.constants:
            return f"`{txt}` ({short(self.constants[txt], 30)})"
        if n.type in NUMBER_TYPES:
            return norm_number(txt)
        if txt in ("true", "false", "True", "False"):
            return txt
        if boolean and n.type in ("identifier", "field_expression", "member_access_expression", "attribute",
                                  "call_expression", "invocation_expression", "call", "qualified_identifier",
                                  "scoped_identifier", "field_identifier"):
            return f"`{short(txt, 50)}` is true"
        return f"`{short(txt, 50)}`"

    def negate_en(self, n) -> str:
        n = self._unwrap(n)
        if n is None:
            return "?"
        b = self._binary(n)
        if b:
            l, op, r = b
            if op in ("&&", "and"):
                return f"{self._part(l, 'or', True)} or {self._part(r, 'or', True)}"
            if op in ("||", "or"):
                return f"{self._part(l, 'and', True)} and {self._part(r, 'and', True)}"
            if op in OP_INV:
                inv = OP_INV[op]
                if self.t(r) in NULLS and inv in ("==", "is"):
                    return f"{self.expr_en(l)} is missing (null)"
                if self.t(r) in NULLS and inv in ("!=", "is not"):
                    return f"{self.expr_en(l)} exists (not null)"
                return f"{self.expr_en(l)} {OP_EN[inv]} {self.expr_en(r)}"
        txt = self.t(n)
        if n.type in ("unary_expression", "not_operator", "prefix_unary_expression") and \
                (txt.startswith("!") or txt.startswith("not ")) and n.named_children:
            return self.expr_en(n.named_children[-1])
        emp = self._is_empty(n)
        if emp:
            return f"`{emp}` is not empty"
        if n.type in ("identifier", "field_expression", "member_access_expression", "attribute",
                      "call_expression", "invocation_expression", "call", "qualified_identifier",
                      "scoped_identifier", "field_identifier"):
            return f"`{short(txt, 50)}` is false"
        return f"not ({self.expr_en(n)})"

    def _length_of(self, n) -> str:
        txt = self.t(n)
        m = re.match(r"^(?:len|strlen|std::size|size)\((.+)\)$", txt)
        if m:
            return m.group(1)
        m = re.match(r"^(.+?)(?:\.|->)(?:len|size|length|count)\(\)$", txt)
        if m:
            return m.group(1)
        m = re.match(r"^(.+?)\.(?:Length|Count)$", txt)
        if m:
            return m.group(1)
        return ""

    def _is_empty(self, n) -> str:
        m = re.match(r"^(.+?)(?:\.|->)(?:is_empty|empty|isEmpty)\(\)$", self.t(n))
        return m.group(1) if m else ""

    # ---------- loops ----------
    def loop_en(self, n, ctx: Ctx) -> str:
        ty = n.type
        if ty == "for_statement" and self.lang in ("c", "cpp", "csharp"):
            init = n.child_by_field_name("initializer")
            cond = self._unwrap(n.child_by_field_name("condition"))
            var = start = None
            if init is not None:
                for x in self.walk(init):
                    if x.type == "init_declarator":
                        var = self.c_decl_name(x.child_by_field_name("declarator"))
                        start = self.t(x.child_by_field_name("value"))
                        break
                    if x.type == "variable_declarator":
                        var = self.t(x.child_by_field_name("name") or x.named_children[0])
                        vals = [c for c in x.named_children if c.type != "identifier"]
                        start = self.t(vals[-1]) if vals else None
                        break
                    if x.type == "assignment_expression":
                        var, start = self.t(x.child_by_field_name("left")), self.t(x.child_by_field_name("right"))
                        break
            b = self._binary(cond) if cond is not None else None
            if var and start is not None and b and self.t(b[0]) == var and b[1] in ("<", "<=", ">", ">="):
                end = self.expr_en(b[2])
                if b[1] in ("<", "<="):
                    incl = " (not including it)" if b[1] == "<" else " (including it)"
                    return f"repeats with `{var}` counting from {start} up to {end}{incl}"
                incl = " (not including it)" if b[1] == ">" else " (including it)"
                return f"repeats with `{var}` counting down from {start} to {end}{incl}"
            header = self.t(n).split(")")[0] + ")"
            return f"repeats: `{short(header, 60)}`"
        if ty == "for_statement" and self.lang == "python":
            left, right = n.child_by_field_name("left"), n.child_by_field_name("right")
            rt = self.t(right)
            m = re.match(r"^range\((.+)\)$", rt)
            if m:
                args = [a.strip() for a in m.group(1).split(",")]
                a, b_ = ("0", args[0]) if len(args) == 1 else (args[0], args[1])
                return f"repeats with `{self.t(left)}` counting from {a} up to `{b_}` (not including it)"
            m = re.match(r"^enumerate\((.+)\)$", rt)
            if m:
                return f"repeats once for each item in `{m.group(1)}`"
            return f"repeats once for each item in `{short(rt, 50)}`"
        if ty == "for_expression":
            val = n.child_by_field_name("value")
            vt = self.t(val)
            m = re.match(r"^\(?(.+?)\.\.(=?)(.+?)\)?(\.rev\(\))?$", vt)
            if val is not None and val.type in ("range_expression", "parenthesized_expression", "call_expression") and m and ".." in vt:
                pat = self.t(n.child_by_field_name("pattern"))
                incl = " (including it)" if m.group(2) == "=" else " (not including it)"
                if m.group(4):
                    return f"repeats with `{pat}` counting down from `{m.group(3)}` to {m.group(1)}"
                return f"repeats with `{pat}` counting from {m.group(1)} up to `{m.group(3)}`{incl}"
            changing = "iter_mut" in vt or vt.startswith("&mut")
            src = re.sub(r"\.(iter_mut|iter|into_iter|enumerate)\(\)", "", vt).lstrip("&").replace("mut ", "")
            return f"repeats once for each item in `{short(src, 50)}`" + (", and may change each one" if changing else "")
        if ty == "for_range_loop":
            right = self.t(n.child_by_field_name("right"))
            d = n.child_by_field_name("declarator")
            changing = d is not None and d.type == "reference_declarator" and "const" not in self.t(n.child_by_field_name("type"))
            return f"repeats once for each item in `{short(right, 50)}`" + (", and may change each one" if changing else "")
        if ty == "foreach_statement":
            right = n.child_by_field_name("right")
            return f"repeats once for each item in `{short(self.t(right), 50)}`"
        if ty in ("while_statement", "while_expression"):
            return f"repeats as long as {self.cond_en(n.child_by_field_name('condition'), True)}"
        if ty == "do_statement":
            return f"repeats at least once, then again as long as {self.cond_en(n.child_by_field_name('condition'), True)}"
        if ty == "loop_expression":
            return "repeats until something inside breaks out (no end condition in the loop itself)"
        return f"repeats: `{short(self.t(n).split(chr(10))[0], 60)}`"

    def run_all(self) -> Module:
        self.collect_functions()
        return self.module


def iter_source_files(paths: list[str]):
    for p in paths:
        if os.path.isdir(p):
            for root, dirs, files in os.walk(p):
                dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith("."))
                for f in sorted(files):
                    if os.path.splitext(f)[1].lower() in EXTENSIONS:
                        yield os.path.join(root, f)
        elif os.path.isfile(p):
            yield p


def load_config(base: str | None) -> dict:
    """Project settings from .openplain/config.json (and the older patterns.json)."""
    cfg: dict = {}
    if not base:
        return cfg
    for name in ("patterns.json", "config.json"):
        path = os.path.join(base, ".openplain", name)
        if os.path.exists(path):
            with open(path, encoding="utf8") as fh:
                cfg.update(json.load(fh))
    return cfg


def analyze_paths(paths: list[str], base: str | None = None, patterns_file: str | None = None,
                  sdks: list[str] | None = None, sdk_mode: bool = False,
                  index: Index | None = None, overlay: dict[str, bytes] | None = None) -> list[Module]:
    """Parse every supported file under `paths` and return one Module per file.

    sdks: folders of SDK source (JUCE modules, a Rust crate…). Calls from your code
    into them are followed. Each SDK is read once and cached.
    overlay: absolute path -> text to use instead of the file on disk (unsaved editor changes)."""
    cfg = load_config(base)
    if patterns_file and os.path.exists(patterns_file):
        with open(patterns_file, encoding="utf8") as fh:
            cfg.update(json.load(fh))
    P.apply_config(cfg)
    index = index if index is not None else Index()

    if not sdk_mode:
        from .index import load_sdk, parse_sdk_arg
        sdk_args = list(sdks or []) + [s for s in cfg.get("sdk", []) if isinstance(s, str)]
        for arg in sdk_args:
            name, path = parse_sdk_arg(arg, base if arg in cfg.get("sdk", []) else None)
            index.add_modules(load_sdk(name, path), origin=name)

    shared_fields: dict[str, set[str]] = {}
    extractors = []
    for path in iter_source_files(paths):
        src = (overlay or {}).get(os.path.abspath(path))
        if src is None:
            try:
                with open(path, "rb") as fh:
                    src = fh.read()
            except OSError as e:
                print(f"openplain: skipped {path} ({e.strerror})", file=sys.stderr)
                continue
        lang = detect_language(path, src)
        if not lang:
            continue
        rel = os.path.relpath(path, base) if base else path
        try:
            ex = Extractor(rel, src, lang, shared_fields, index)
            ex.collect_top()
        except RecursionError:
            print(f"openplain: skipped {rel} (too deeply nested to read)", file=sys.stderr)
            continue
        extractors.append(ex)
    for ex in extractors:
        ex.collect_signatures()
    modules = []
    for ex in extractors:
        try:
            modules.append(ex.run_all())
        except RecursionError:
            print(f"openplain: skipped {ex.path} (too deeply nested to read)", file=sys.stderr)
    index.add_modules(modules, origin="")
    from .propagate import propagate
    propagate(modules, index)
    return modules
