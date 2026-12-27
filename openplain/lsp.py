"""Language server: shows the plain English on the code itself.

Speaks the Language Server Protocol over stdin and stdout, with no extra
dependencies. It offers two things: a hover with everything known about a
line, and a short note at the end of the line (an inlay hint).

The project is read in a background thread, so the editor never waits. While
you type, notes stay on the lines you haven't touched and disappear from the
ones you have, until the new text has been read.
"""
from __future__ import annotations

import difflib
import json
import os
import re
import sys
import threading
import time
import traceback
from urllib.parse import unquote, urlparse
from urllib.request import url2pathname

from .extract import analyze_paths
from .notes import hovers, hints as line_hints

DEBOUNCE = 0.4   # seconds of quiet before reading again; longer when the project is slow to read


def to_path(uri: str) -> str:
    u = urlparse(uri)
    path = url2pathname(u.path) if os.name == "nt" else unquote(u.path)
    return os.path.abspath(path)


def _key(path: str) -> str:
    return os.path.normcase(os.path.realpath(path))


def _split(text: str) -> list[str]:
    return re.split(r"\r\n|\r|\n", text)


def _width(line: str) -> int:
    """Length the way the protocol counts it (UTF-16)."""
    return len(line.encode("utf-16-le", "surrogatepass")) // 2


class Server:
    def __init__(self, inp, out, sdks: list[str] | None = None, hints: bool = True):
        self.inp, self.out = inp, out
        self.sdks, self.show_hints = sdks or [], hints
        self.root: str | None = None
        self.docs: dict[str, tuple[str, str]] = {}        # key -> (path, text in the editor)
        self.known: dict[str, tuple[list[str], dict[int, str], dict[int, str]]] = {}
        self.can_refresh = False
        self.shutdown = False
        self.stopping = False
        self.dirty = False
        self.pause = DEBOUNCE
        self.lock = threading.Condition()
        self.write_lock = threading.Lock()
        self.next_id = 0

    # ---------- messages ----------
    def read(self) -> dict | None:
        length = None
        while True:
            row = self.inp.readline()
            if not row:
                return None
            row = row.strip()
            if not row:
                if length is None:
                    continue
                break
            name, _, value = row.partition(b":")
            if name.lower() == b"content-length":
                length = int(value)
        body = self.inp.read(length)
        return json.loads(body) if len(body) == length else None

    def send(self, msg: dict) -> None:
        data = json.dumps({"jsonrpc": "2.0", **msg}).encode("utf8")
        with self.write_lock:
            try:
                self.out.write(b"Content-Length: %d\r\n\r\n" % len(data) + data)
                self.out.flush()
            except (OSError, ValueError):  # the editor has gone
                pass

    def log(self, text: str) -> None:
        self.send({"method": "window/logMessage", "params": {"type": 3, "message": f"OpenPlain: {text}"}})

    def run(self) -> int:
        threading.Thread(target=self.worker, daemon=True).start()
        while True:
            msg = self.read()
            if msg is None or msg.get("method") == "exit":
                break
            if "method" not in msg:
                continue  # an answer to one of our requests
            handler = getattr(self, "on_" + re.sub(r"\W", "_", msg["method"]), None)
            if "id" not in msg:
                if handler:
                    try:
                        handler(msg.get("params") or {})
                    except Exception:
                        traceback.print_exc(file=sys.stderr)
                continue
            if handler is None:
                self.send({"id": msg["id"], "error": {"code": -32601, "message": "not supported"}})
                continue
            try:
                self.send({"id": msg["id"], "result": handler(msg.get("params") or {})})
            except Exception as e:
                traceback.print_exc(file=sys.stderr)
                self.send({"id": msg["id"], "error": {"code": -32603, "message": str(e)}})
        with self.lock:
            self.stopping = True
            self.lock.notify()
        return 0 if self.shutdown else 1

    # ---------- the editor's side ----------
    def on_initialize(self, p: dict) -> dict:
        folders = p.get("workspaceFolders") or []
        uri = folders[0]["uri"] if folders else p.get("rootUri")
        self.root = to_path(uri) if uri else None
        options = p.get("initializationOptions") or {}
        if isinstance(options, dict) and "hints" in options:
            self.show_hints = bool(options["hints"])
        ws = (p.get("capabilities") or {}).get("workspace") or {}
        self.can_refresh = bool((ws.get("inlayHint") or {}).get("refreshSupport"))
        caps = {"textDocumentSync": {"openClose": True, "change": 1, "save": True}, "hoverProvider": True}
        if self.show_hints:
            caps["inlayHintProvider"] = True
        return {"capabilities": caps, "serverInfo": {"name": "openplain"}}

    def on_shutdown(self, p: dict) -> None:
        self.shutdown = True

    def _changed(self) -> None:
        self.dirty = True
        self.lock.notify()

    def on_textDocument_didOpen(self, p: dict) -> None:
        path = to_path(p["textDocument"]["uri"])
        with self.lock:
            self.docs[_key(path)] = (path, p["textDocument"]["text"])
            self._changed()

    def on_textDocument_didChange(self, p: dict) -> None:
        path = to_path(p["textDocument"]["uri"])
        with self.lock:
            self.docs[_key(path)] = (path, p["contentChanges"][-1]["text"])
            self._changed()

    def on_textDocument_didSave(self, p: dict) -> None:
        with self.lock:
            self._changed()

    def on_textDocument_didClose(self, p: dict) -> None:
        with self.lock:
            self.docs.pop(_key(to_path(p["textDocument"]["uri"])), None)

    def _notes(self, uri: str, which: int) -> tuple[list[str], dict[int, str]]:
        """The document's lines, and line number (from 1) -> note, moved to where each line is now."""
        key = _key(to_path(uri))
        with self.lock:
            doc, known = self.docs.get(key), self.known.get(key)
        if not doc or not known:
            return [], {}
        now, notes = _split(doc[1]), known[which]
        if now == known[0]:
            return now, notes
        moved = {}
        for a, b, n in difflib.SequenceMatcher(None, known[0], now, autojunk=False).get_matching_blocks():
            for i in range(n):
                if a + i + 1 in notes:
                    moved[b + i + 1] = notes[a + i + 1]
        return now, moved

    def on_textDocument_hover(self, p: dict) -> dict | None:
        _, notes = self._notes(p["textDocument"]["uri"], 1)
        text = notes.get(p["position"]["line"] + 1)
        return {"contents": {"kind": "markdown", "value": text}} if text else None

    def on_textDocument_inlayHint(self, p: dict) -> list[dict]:
        if not self.show_hints:
            return []
        lines, notes = self._notes(p["textDocument"]["uri"], 2)
        first, last = p["range"]["start"]["line"] + 1, p["range"]["end"]["line"] + 1
        return [{"position": {"line": n - 1, "character": _width(lines[n - 1])}, "label": text, "paddingLeft": True}
                for n, text in sorted(notes.items()) if first <= n <= last and n <= len(lines)]

    # ---------- reading the project ----------
    def worker(self) -> None:
        while True:
            with self.lock:
                while not self.dirty and not self.stopping:
                    self.lock.wait()
                while self.dirty and not self.stopping:   # wait for a pause in the typing
                    self.dirty = False
                    self.lock.wait(self.pause)
                if self.stopping:
                    return
                docs = dict(self.docs)
            started = time.time()
            try:
                self.analyze(docs)
            except (Exception, SystemExit) as e:
                traceback.print_exc(file=sys.stderr)
                self.log(f"could not read the project: {e}")
            self.pause = min(max(DEBOUNCE, (time.time() - started) / 2), 3)

    def analyze(self, docs: dict[str, tuple[str, str]]) -> None:
        started = time.time()
        root = self.root
        paths = [root] if root else []
        prefix = _key(root).rstrip(os.sep) + os.sep if root else None
        # a file opened from somewhere else is read along with the project
        paths += [path for key, (path, _) in docs.items() if not (prefix and key.startswith(prefix))]
        if not paths:
            return
        # the project may be reached through a symlink, so offer the text under both spellings
        overlay = {}
        for key, (path, text) in docs.items():
            overlay[path] = text.encode("utf8", "surrogatepass")
            if root and prefix and key.startswith(prefix):
                overlay[os.path.join(root, os.path.relpath(key, _key(root)))] = overlay[path]
        base = root or os.path.dirname(paths[0])
        mods = analyze_paths(paths, base=base, sdks=self.sdks, overlay=overlay)
        fresh = {}
        for m in mods:
            key = _key(os.path.join(base, m.path))
            if key in docs:
                fresh[key] = (_split(docs[key][1]), hovers(m), line_hints(m))
        with self.lock:
            self.known = fresh
        self.log(f"read {len(mods)} file(s) in {time.time() - started:.1f}s")
        if self.can_refresh and self.show_hints:
            self.next_id += 1
            self.send({"id": f"openplain-{self.next_id}", "method": "workspace/inlayHint/refresh"})


def serve(sdks: list[str] | None = None, hints: bool = True) -> int:
    inp, out = sys.stdin.buffer, sys.stdout.buffer
    sys.stdout = sys.stderr   # nothing but protocol messages may reach the real stdout
    return Server(inp, out, sdks=sdks, hints=hints).run()
