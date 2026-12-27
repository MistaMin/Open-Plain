"""Checks that every sentence openplain writes about the examples is true."""
import os
import json
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
EX = os.path.join(ROOT, "examples")
sys.path.insert(0, ROOT)

from openplain.extract import analyze_paths, Extractor  # noqa: E402
from openplain.diff import diff  # noqa: E402
from openplain.rules import check_rule  # noqa: E402
from openplain.model import Module  # noqa: E402


def fn(path, qualname):
    mods = analyze_paths([os.path.join(EX, path)], base=EX)
    for f in mods[0].functions:
        if f.qualname == qualname:
            return f
    raise AssertionError(f"{qualname} not found in {[f.qualname for f in mods[0].functions]}")


def keys(f, kind):
    return {x.key for x in f.of(kind)}


def code(src, lang, name):
    ex = Extractor("t", src.encode(), lang)
    ex.collect_top()
    m = ex.run_all()
    return next(f for f in m.functions if f.name == name)


# ---------- the same limiter, five languages ----------

@pytest.mark.parametrize("path,q,buf,env", [
    ("limiter.c", "limiter_process", "param:buffer", "param:l.envelope"),
    ("limiter.cpp", "Limiter.process", "param:buffer", "own:envelope_"),
    ("limiter.rs", "Limiter.process", "param:buffer", "own:envelope"),
    ("Limiter.cs", "Limiter.Process", "param:buffer", "own:envelope"),
    ("limiter.py", "Limiter.process", "param:buffer", "own:envelope"),
])
def test_process_changes_buffer_and_envelope(path, q, buf, env):
    f = fn(path, q)
    ch = keys(f, "changes")
    assert buf in ch
    assert env in ch


def test_cpp_process_lock_and_allocation():
    f = fn("limiter.cpp", "Limiter.process")
    assert any("lock_guard" in k for k in keys(f, "locks"))
    assert any("push_back" in k for k in keys(f, "allocates"))
    assert "own:history_" in keys(f, "changes")


def test_cpp_const_method_is_read_only():
    f = fn("limiter.cpp", "Limiter.getGainReduction")
    assert f.self_mode == "read-only"
    assert not f.of("changes")


def test_cpp_throw_has_condition_in_english():
    f = fn("limiter.cpp", "Limiter.setThreshold")
    t = f.of("throws")[0].text
    assert t.startswith("If `t` is at most 0.0")
    assert "invalid_argument" in t


def test_c_early_stop_resolves_constant():
    f = fn("limiter.c", "limiter_process")
    s = f.of("stops_early")[0].text
    assert "`num_samples` is more than `MAX_BLOCK` (512)" in s
    assert "`-1`" in s


def test_c_global_and_free():
    f = fn("limiter.c", "limiter_destroy")
    assert "global:g_instances" in keys(f, "changes")
    assert "free:l" in keys(f, "frees")


def test_c_local_struct_is_not_an_outside_change():
    # limiter_create fills in a struct it just made itself: not a change to anything outside
    f = fn("limiter.c", "limiter_create")
    assert keys(f, "changes") == {"global:g_instances"}
    assert {"alloc:malloc", "alloc:calloc"} <= keys(f, "allocates")


def test_rust_error_path_and_panics():
    f = fn("limiter.rs", "Limiter.process")
    assert f.of("returns_error")
    assert "the length of `buffer` is more than `MAX_BLOCK` (512)" in f.of("returns_error")[0].text
    p = fn("limiter.rs", "Limiter.load_preset")
    kinds = {x.key.split(":")[1] for x in p.of("panics")}
    assert kinds == {"unwrap", "expect"}
    assert p.of("io")


def test_rust_loop_alias_counts_as_buffer_change():
    f = fn("limiter.rs", "Limiter.process")
    assert any("may change each one" in x.text for x in f.of("loops"))


def test_csharp_lock_statement_and_throw():
    f = fn("Limiter.cs", "Limiter.Process")
    assert keys(f, "locks") == {"lock:history"}
    assert "more than the length of `buffer`" in f.of("throws")[0].text


def test_python_raise_and_types():
    f = fn("limiter.py", "Limiter.process")
    assert "ValueError" in f.of("throws")[0].text
    assert f.params[0].type_en == "list of decimal numbers"


def test_python_bare_assignment_is_local():
    f = code("def g(x):\n    y = x\n    y += 1\n    return y\n", "python", "g")
    assert not f.of("changes")


def test_by_reference_replacement_vs_contents():
    f = code("void f(Buf& a, Buf& b) { a = Buf(); b.clear(); }", "cpp", "f")
    assert "caller:a" in keys(f, "changes")
    assert "param:b" in keys(f, "changes")


def test_mixed_and_or_gets_brackets():
    f = code("int f(int a, int b, int c) { if ((a && b) || !c) return 1; return 0; }", "cpp", "f")
    assert "(`a` is true and `b` is true) or `c` is false" in f.of("stops_early")[0].text


def test_template_call_still_matches_allocation():
    f = code("void f() { auto p = std::make_unique<Foo<int>>(3); }", "cpp", "f")
    assert f.of("allocates")


# ---------- diff ----------

def test_diff_catches_ai_edit():
    old = analyze_paths([os.path.join(EX, "limiter.rs")])
    new = analyze_paths([os.path.join(EX, "limiter_v2.rs")])
    text, changed = diff(old, new, by_path=False)
    assert changed
    assert "`MAX_BLOCK` changed: 512 → 1024" in text
    assert "now takes or waits on a lock" in text
    assert "error path removed" in text
    assert "a fixed number changed: 1.0 → 2.0" in text


def test_diff_ignores_formatting(tmp_path):
    a = tmp_path / "a.py"
    b = tmp_path / "b.py"
    a.write_text("def f(x):\n    return x * 2\n")
    b.write_text("# comment\n\n\ndef f(x):\n\n    return x * 2   # same\n")
    _, changed = diff(analyze_paths([str(a)]), analyze_paths([str(b)]), by_path=False)
    assert not changed


def test_approved_store_round_trips():
    mods = analyze_paths([EX], base=EX)
    again = [Module.from_dict(json.loads(json.dumps(m.to_dict()))) for m in mods]
    _, changed = diff(again, mods)
    assert not changed


# ---------- rules ----------

def mods_all():
    return analyze_paths([EX], base=EX)


def test_rule_realtime_broken_for_cpp():
    r = check_rule("limiter.cpp:Limiter.process must be real-time safe", mods_all())
    assert r.status == "BROKEN"
    assert any("lock" in d for d in r.details)


def test_rule_never_is_must_not():
    r = check_rule("Limiter.set_threshold_db never allocates memory.", mods_all())
    assert r.status == "KEPT"


def test_rule_only_changes():
    m = analyze_paths([os.path.join(EX, "limiter.rs")])
    assert check_rule("Limiter.process only changes buffer and envelope", m).status == "KEPT"
    assert check_rule("Limiter.process only changes buffer", m).status == "BROKEN"


def test_rule_unknown_function_is_broken_not_silent():
    r = check_rule("Nope.process must not lock", mods_all())
    assert r.status == "BROKEN"


def test_rule_not_understood_is_unclear():
    assert check_rule("Limiter.process should sound warm", mods_all()).status == "UNCLEAR"


def test_project_patterns_file(tmp_path):
    (tmp_path / ".openplain").mkdir()
    (tmp_path / ".openplain" / "patterns.json").write_text('{"io": ["logln"]}')
    (tmp_path / "a.cpp").write_text('void process() { logln("hi"); }')
    m = analyze_paths([str(tmp_path)], base=str(tmp_path))
    assert m[0].functions[0].of("io")


# ---------- command line ----------

def test_cli_check_exit_code():
    r = subprocess.run([sys.executable, "-m", "openplain", "check", os.path.join(EX, "limiter.rs"),
                        "--rules", os.path.join(EX, "rules.txt")], cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 1
    assert "UNCLEAR" in r.stdout


def test_cli_explain_runs_on_everything():
    r = subprocess.run([sys.executable, "-m", "openplain", "explain", EX], cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 0
    assert "## Watch list" in r.stdout


# ---------- following data and calls ----------

def test_rust_zip_enumerate_alias_reaches_buffer():
    src = """
impl P {
    fn process(&mut self, buffer: &mut Buffer) {
        let mut out = [0.0; 4];
        for (_, mut block) in buffer.iter_blocks(64) {
            for (samples, o) in block.iter_samples().zip(&mut out) {
                for (i, (sample, x)) in samples.into_iter().zip(o).enumerate() {
                    *x = 1.0;
                    *sample = 0.5;
                }
            }
        }
    }
}"""
    f = code(src, "rust", "process")
    ch = keys(f, "changes")
    assert "param:buffer" in ch
    # writing to `x` (which comes from the local `out`) must not count as changing the buffer
    lines = {x.line for x in f.of("changes")}
    assert lines == {9}


def test_helper_allocation_is_carried_to_caller(tmp_path):
    (tmp_path / "p.cpp").write_text("""
class P {
    std::vector<float> h;
    void log(float v) { h.push_back(v); }
public:
    void process(float* buf, int n) { for (int i = 0; i < n; ++i) log(buf[i]); }
};""")
    m = analyze_paths([str(tmp_path)], base=str(tmp_path))
    f = next(x for x in m[0].functions if x.name == "process")
    assert any("inside `log()`" in a.text for a in f.of("allocates"))
    assert any(c.key.startswith("own:h") for c in f.of("changes"))
    assert check_rule("P.process must not allocate memory", m).status == "BROKEN"


# ---------- following calls into an SDK ----------

def _fake_sdk(tmp_path):
    sdk = tmp_path / "sdk" / "modules"
    sdk.mkdir(parents=True)
    (sdk / "buffer.h").write_text("""
namespace juce {
template <typename T>
class JUCE_API AudioBuffer
{
public:
    int getNumSamples() const noexcept { return size; }
    void setSize (int ch, int n)
    {
        jassert (n >= 0);
        data.malloc (ch * n);
        size = n;
    }
    void clear() noexcept
    {
        JUCE_BEGIN_IGNORE_WARNINGS_MSVC (4661)
        for (int i = 0; i < size; ++i) data[i] = 0;
        JUCE_END_IGNORE_WARNINGS_MSVC
    }
private:
    HeapBlock<T> data;
    int size = 0;
    JUCE_LEAK_DETECTOR (AudioBuffer)
};

class AudioProcessor
{
public:
    void* getActiveEditor() const noexcept
    {
        const ScopedLock sl (editorLock);
        return editor;
    }
private:
    CriticalSection editorLock;
    void* editor = nullptr;
};
}
""")
    return str(sdk)


def _project(tmp_path, body):
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "plugin.cpp").write_text(body)
    return str(proj)


def test_calls_into_sdk_are_followed(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENPLAIN_CACHE", str(tmp_path / "cache"))
    sdk = _fake_sdk(tmp_path)
    proj = _project(tmp_path, """
class Plugin : public juce::AudioProcessor {
    juce::AudioBuffer<float> scratch;
public:
    void processBlock (juce::AudioBuffer<float>& buffer, juce::MidiBuffer&)
    {
        auto n = buffer.getNumSamples();
        scratch.setSize (2, n);
        buffer.clear();
        if (getActiveEditor() != nullptr) {}
        runOnMsgThreadAsync ([this] { scratch.setSize (2, 1024); });
    }
};
""")
    mods = analyze_paths([proj], base=proj, sdks=[f"JUCE={sdk}"])
    f = next(x for x in mods[0].functions if x.name == "processBlock")
    allocs = [a.text for a in f.of("allocates")]
    assert any("JUCE's `AudioBuffer::setSize()`" in a for a in allocs)
    locks = [a.text for a in f.of("locks")]
    assert any("AudioProcessor::getActiveEditor()" in a for a in locks)       # inherited method
    ch = {c.key.split("@")[0] for c in f.of("changes")}
    assert "param:buffer" in ch                                                  # clear() changes it
    assert "own:scratch" in ch                                                   # setSize() changes it
    assert not any(c.key.startswith("param:buffer") and "getNumSamples" in c.key for c in f.of("changes"))
    assert f.of("defers")                                                        # the lambda is handed off
    assert not f.of("debug_checks")                                              # jassert not carried up
    # second run comes from the cache and gives the same answer
    again = analyze_paths([proj], base=proj, sdks=[f"JUCE={sdk}"])
    g = next(x for x in again[0].functions if x.name == "processBlock")
    assert {(x.kind, x.key) for x in g.facts} == {(x.kind, x.key) for x in f.facts}
    assert len(os.listdir(tmp_path / "cache")) == 1


def test_realtime_rule_sees_into_sdk(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENPLAIN_CACHE", str(tmp_path / "cache"))
    sdk = _fake_sdk(tmp_path)
    proj = _project(tmp_path, """
class Plugin : public juce::AudioProcessor {
public:
    void processBlock (juce::AudioBuffer<float>& buffer) { buffer.clear(); }
    void prepareToPlay (juce::AudioBuffer<float>& buffer) { buffer.setSize (2, 512); }
};
""")
    mods = analyze_paths([proj], base=proj, sdks=[f"JUCE={sdk}"])
    assert check_rule("processBlock must be real-time safe", mods).status == "KEPT"
    assert check_rule("prepareToPlay must not allocate memory", mods).status == "BROKEN"


def test_macro_lines_do_not_merge_functions(tmp_path):
    sdk = _fake_sdk(tmp_path)
    m = analyze_paths([sdk], base=sdk)
    names = {f.name: (f.start_line, f.end_line) for f in m[0].functions}
    start, end = names["clear"]
    assert end - start < 8


def test_placement_new_is_not_allocation():
    f = code("void f(void* p) { new (p) Foo(); }", "cpp", "f")
    assert not f.of("allocates")


# ---------- editor use ----------

def test_symbol_text_from_an_editor():
    from openplain.cli import symbol_pattern as sp
    assert sp("fn process(&mut self, buffer: &mut [f32])") == "process"
    assert sp("void Limiter::process (float* buffer") == "Limiter.process"
    assert sp("public void Process(float[] buffer, int n)") == "Process"
    assert sp("*process*") == "*process*"


def test_explain_one_file_of_a_project():
    r = subprocess.run([sys.executable, "-m", "openplain", "explain", EX, "--file", os.path.join(EX, "limiter.cpp"),
                        "--only", "void Limiter::process (float* buffer"], cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 0
    heads = [l for l in r.stdout.splitlines() if l.startswith("### ")]
    assert heads == ["### Limiter.process"]
    assert "limiter.rs" not in r.stdout


# ---------- on the code: language server ----------

class Editor:
    """Just enough of an editor to talk to `openplain lsp`."""

    def __init__(self, root, **options):
        self.p = subprocess.Popen([sys.executable, "-m", "openplain", "lsp"], cwd=ROOT,
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.n = 0
        self.caps = self.ask("initialize", {"workspaceFolders": [{"uri": root.as_uri(), "name": "p"}],
                                            "initializationOptions": options,
                                            "capabilities": {"workspace": {"inlayHint": {"refreshSupport": True}}}})
        self.tell("initialized", {})

    def _send(self, msg):
        data = json.dumps({"jsonrpc": "2.0", **msg}).encode()
        self.p.stdin.write(b"Content-Length: %d\r\n\r\n" % len(data) + data)
        self.p.stdin.flush()

    def _read(self):
        size = int(self.p.stdout.readline().split(b":")[1])
        self.p.stdout.readline()
        return json.loads(self.p.stdout.read(size))

    def tell(self, method, params):
        self._send({"method": method, "params": params})

    def ask(self, method, params):
        self.n += 1
        self._send({"id": self.n, "method": method, "params": params})
        while True:
            m = self._read()
            if m.get("id") == self.n:
                return m["result"]

    def wait_until_read(self):
        while "read " not in self._read().get("params", {}).get("message", ""):
            pass

    def hover(self, uri, line):
        r = self.ask("textDocument/hover", {"textDocument": {"uri": uri}, "position": {"line": line - 1, "character": 2}})
        return r and r["contents"]["value"]

    def hints(self, uri):
        r = self.ask("textDocument/inlayHint", {"textDocument": {"uri": uri}, "range": {
            "start": {"line": 0, "character": 0}, "end": {"line": 999, "character": 0}}})
        return {h["position"]["line"] + 1: (h["label"], h["position"]["character"]) for h in r}

    def close(self):
        self.ask("shutdown", None)
        self.tell("exit", None)
        out = self.p.communicate(timeout=10)
        assert self.p.returncode == 0, out


def test_language_server_notes_follow_the_code(tmp_path):
    f = tmp_path / "my limiter.rs"
    src = open(os.path.join(EX, "limiter.rs"), encoding="utf8").read()
    f.write_text(src, encoding="utf8")
    uri = f.as_uri()
    ed = Editor(tmp_path)
    ed.tell("textDocument/didOpen", {"textDocument": {"uri": uri, "languageId": "rust", "version": 1, "text": src}})
    ed.wait_until_read()
    assert "Changes its own `envelope`" in ed.hover(uri, 21)
    assert "Changes its own `envelope`" in ed.hover(uri, 23)      # the second place it happens
    assert "**Limiter.process** (lines 14–30)" in ed.hover(uri, 14)
    assert ed.hover(uri, 6) is None
    assert ed.hints(uri)[21][0] == "Changes its own envelope"

    # an unsaved edit: untouched lines keep their notes straight away, the rest follow once read
    new = src.replace("        if buffer.len()", "        // 🎚 two new lines\n        self.release = 0.5; // 🎚\n        if buffer.len()")
    ed.tell("textDocument/didChange", {"textDocument": {"uri": uri, "version": 2}, "contentChanges": [{"text": new}]})
    now = ed.hints(uri)
    assert now[23][0] == "Changes its own envelope" and 16 not in now
    ed.wait_until_read()
    assert ed.hints(uri)[16] == ("Changes its own release", len("        self.release = 0.5; // ") + 2)
    ed.close()


def test_language_server_hints_can_be_switched_off(tmp_path):
    ed = Editor(tmp_path, hints=False)
    assert "inlayHintProvider" not in ed.caps["capabilities"]
    ed.close()


def test_report_gives_every_line():
    from openplain.render import render
    out = render(analyze_paths([os.path.join(EX, "limiter.rs")]), only="Limiter.process")
    assert "its own `envelope` (lines 21, 23)" in out
    assert "`sample.abs` (line 19)" in out
