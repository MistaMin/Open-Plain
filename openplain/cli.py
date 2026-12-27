"""OpenPlain command line.

  openplain explain PATH...            describe the code in plain English
  openplain diff OLD NEW               what changed between two versions
  openplain approve PATH...            save the current behaviour as "approved"
  openplain review PATH...             what changed since the last approval
  openplain check PATH... --rules F    check plain-English rules against the code
  openplain rules                      list the rule forms it understands
  openplain lsp                        language server: explanations on the code, in your editor
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

from .extract import analyze_paths
from .model import Module
from .render import render
from .diff import diff
from . import rules as R

STORE_FILE = "approved.json"


def symbol_pattern(text: str) -> str:
    """Turn what an editor shows for a symbol ('fn process(&mut self, …)', 'void Limiter::process (float*',
    'def process(self') into a name to match. Patterns with * ? [ are used as they are."""
    if any(ch in text for ch in "*?[") and "(" not in text and " " not in text.strip():
        return text
    head = text.split("(")[0]
    names = re.findall(r"[A-Za-z_~][\w]*(?:(?:::|\.)[A-Za-z_~][\w]*)*", head)
    return names[-1].replace("::", ".") if names else text.strip()


def _base(paths: list[str]) -> str:
    dirs = [p if os.path.isdir(p) else os.path.dirname(os.path.abspath(p)) for p in paths]
    return os.path.commonpath([os.path.abspath(d) for d in dirs]) if dirs else os.getcwd()


def _load(paths: list[str], sdks: list[str] | None = None) -> tuple[list[Module], str]:
    base = _base(paths)
    mods = analyze_paths(paths, base=base, sdks=sdks)
    if not mods:
        sys.exit("openplain: no C, C++, Rust, C# or Python files found in " + " ".join(paths))
    return mods, base


def _emit(text: str, out: str | None):
    if out:
        with open(out, "w", encoding="utf8") as fh:
            fh.write(text)
        print(f"wrote {out}", file=sys.stderr)
    else:
        sys.stdout.write(text)


def _store_path(args, base: str) -> str:
    d = args.store or os.path.join(base, ".openplain")
    return os.path.join(d, STORE_FILE)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="openplain", description="Explain code in plain English, "
                                 "show what changed, and check plain-English rules.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    e = sub.add_parser("explain", help="describe the code in plain English")
    e.add_argument("paths", nargs="+")
    e.add_argument("--only", help="only functions matching this name or pattern, e.g. '*process*'. "
                   "Editor symbol text such as 'fn process(&mut self)' works too")
    e.add_argument("--file", help="read the whole project but report only this file "
                   "(types, settings and SDKs from the rest of the project still count)")
    e.add_argument("--json", action="store_true", help="print the underlying model as JSON")
    e.add_argument("-o", "--out")

    d = sub.add_parser("diff", help="what changed between two versions (files or folders)")
    d.add_argument("old")
    d.add_argument("new")
    d.add_argument("-o", "--out")

    a = sub.add_parser("approve", help="save the current behaviour as approved")
    a.add_argument("paths", nargs="+")
    a.add_argument("--store", help="folder for approved.json (default: <project>/.openplain)")

    r = sub.add_parser("review", help="what changed since the last approval (exit 1 if anything did)")
    r.add_argument("paths", nargs="+")
    r.add_argument("--store")
    r.add_argument("-o", "--out")

    c = sub.add_parser("check", help="check plain-English rules (exit 1 if any are broken)")
    c.add_argument("paths", nargs="+")
    c.add_argument("--rules", required=True, help="text file with one rule per line")
    c.add_argument("-o", "--out")

    sub.add_parser("rules", help="list the rule forms OpenPlain understands")

    lsp = sub.add_parser("lsp", help="language server for editors such as Zed (talks over stdin and stdout)")
    lsp.add_argument("--no-hints", action="store_true", help="hover only, no notes at the end of lines")

    for sp in (e, d, a, r, c, lsp):
        sp.add_argument("--sdk", action="append", default=[], metavar="[NAME=]PATH",
                        help="SDK source to follow calls into, e.g. --sdk JUCE=../JUCE/modules "
                             "(can be given more than once; also settable in .openplain/config.json)")

    args = ap.parse_args(argv)

    if args.cmd == "rules":
        print(R.HELP)
        return 0

    if args.cmd == "lsp":
        from .lsp import serve
        return serve(sdks=args.sdk, hints=not args.no_hints)

    if args.cmd == "explain":
        mods, base = _load(args.paths, args.sdk)
        if args.file:
            want = os.path.abspath(args.file)
            mods = [m for m in mods if os.path.abspath(os.path.join(base, m.path)) == want
                    or os.path.abspath(m.path) == want]
            if not mods:
                sys.exit(f"openplain: {args.file} is not a C, C++, Rust, C# or Python file inside "
                         + " ".join(args.paths))
        only = symbol_pattern(args.only) if args.only else None
        if args.json:
            _emit(json.dumps([m.to_dict() for m in mods], indent=2) + "\n", args.out)
        else:
            _emit(render(mods, only=only), args.out)
        return 0

    if args.cmd == "diff":
        if os.path.isdir(args.old) and os.path.isdir(args.new):
            old = analyze_paths([args.old], base=args.old, sdks=args.sdk)
            new = analyze_paths([args.new], base=args.new, sdks=args.sdk)
            text, _ = diff(old, new, by_path=True)
        else:
            old = analyze_paths([args.old], sdks=args.sdk)
            new = analyze_paths([args.new], sdks=args.sdk)
            text, _ = diff(old, new, by_path=False)
        _emit(text, args.out)
        return 0

    if args.cmd == "approve":
        mods, base = _load(args.paths, args.sdk)
        path = _store_path(args, base)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf8") as fh:
            json.dump([m.to_dict() for m in mods], fh, indent=1)
        n = sum(len(m.functions) for m in mods)
        print(f"approved {n} function(s) in {len(mods)} file(s) → {path}")
        return 0

    if args.cmd == "review":
        mods, base = _load(args.paths, args.sdk)
        path = _store_path(args, base)
        if not os.path.exists(path):
            sys.exit(f"openplain: nothing approved yet ({path} not found). Run `openplain approve` first.")
        with open(path, encoding="utf8") as fh:
            old = [Module.from_dict(x) for x in json.load(fh)]
        text, changed = diff(old, mods, by_path=True)
        _emit(text, args.out)
        return 1 if changed else 0

    if args.cmd == "check":
        mods, _ = _load(args.paths, args.sdk)
        text, ok = R.check(R.load_rules(args.rules), mods)
        _emit(text, args.out)
        return 0 if ok else 1
    return 2


if __name__ == "__main__":
    sys.exit(main())
