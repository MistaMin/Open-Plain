# OpenPlain

**Code explained in plain English, by OpenGrid.** OpenPlain reads C, C++,
Rust, C# and Python and tells you what each function takes in, gives back,
changes, repeats, how it can fail, and whether it allocates memory, takes
locks or does I/O. Then it checks rules you write in plain English
("`process` must be real-time safe") every time the code changes, whoever
or whatever changed it. The current pre-release is **0.1.0-alpha**.

The explanations come from a parser, not from an AI. The same code always
gives the same sentences, and every sentence points at a line number, so
you can check it.

```
### Limiter.process
*method, lines 14–30, public*

**Takes in**
- itself. It changes its own `envelope`.
- `buffer`: list of 32-bit decimal numbers (`&mut [f32]`). It changes what is in it.

**How it can fail**
- If the length of `buffer` is more than `MAX_BLOCK` (512), it stops early and
  gives back the error `Err("block too large".to_string())` (line 16)

**Memory, locks and I/O**
- May allocate memory: `"…".to_string(…)` (line 16)
```

## Version 0.1.0-alpha

**Alpha software.** Tested on real code (AudioGridder with JUCE, and
nih-plug), but the wording of the reports, the rule language and the saved
`approved.json` format may still change between alphas. See the
[release notes](RELEASE_NOTES.md) and [changelog](CHANGELOG.md).

## Install

Needs Python 3.9 or newer, on macOS, Windows or Linux.

```
pip install git+https://github.com/MistaMin/Open-Plain
```

or, from a copy of this repo, `pip install .`

That installs the `openplain` command and the parsers for all five languages.

## The four things it does

### 1. Explain

```
openplain explain Source/
openplain explain Source/ --only '*process*'      # just the functions you care about
openplain explain Source/ -o report.md
```

You get a watch list first (functions that allocate, lock, do I/O or can
crash, with anything that looks like audio-thread code on top), then every
type and function in plain English. See `examples/report.md`.

### 2. Diff: what changed, in words

```
openplain diff old/ new/
openplain diff limiter.rs limiter_v2.rs
```

This compares behaviour, not text. Reformatting, comments, renamed local
variables and moved lines don't show up. A new lock, a removed safety check
or a changed limit does:

```
## Data
- ⚠ fixed value `MAX_BLOCK` changed: 512 → 1024

## Limiter.process
- ⚠ now takes or waits on a lock: `history.lock()` (line 30)
- ⚠ new way to crash: crashes (panics) if `self.history.lock()` has no value or failed (`.unwrap()`) (line 30)
- error path removed: If the length of `buffer` is more than `MAX_BLOCK` (512), it stops early …
```

See `examples/diff.md`.

### 3. Approve and review: sign off on behaviour

```
openplain approve Source/          # saves Source/.openplain/approved.json
# ...an AI agent changes the code...
openplain review Source/           # what changed since you approved, exit code 1 if anything did
```

Commit `approved.json` with the code. It is the description you signed off
on. When `review` shows changes you are happy with, run `approve` again.

### 4. Rules in plain English

Write a text file, one rule per line:

```
# RULES.plain
*process* must be real-time safe.
Limiter.process only changes buffer and envelope.
Limiter.set_threshold_db must not change buffer.
load_preset must not crash.
```

```
openplain check Source/ --rules RULES.plain
```

```
✘ BROKEN   *process* must be real-time safe.
             limiter.cpp:15 `Limiter.process`: takes a lock: `std::lock_guard<std::mutex> lock(mutex_);`
             limiter.cpp:22 `Limiter.process`: may allocate memory: `history_.push_back(…)`
✔ KEPT     Limiter.set_threshold_db must not change buffer.
? UNCLEAR  Limiter.process should sound warm.
```

A rule it doesn't understand is reported as UNCLEAR, and a rule that
matches no function is BROKEN. Neither ever passes silently. The exit code
is 1 when anything isn't KEPT, so it works in CI.

`openplain rules` lists every rule form. "never", "should not" and "must
never" all mean "must not". Function names can be patterns
(`*process*`, `*.process`) or `every function`, and can be pinned to a file
(`limiter.cpp:Limiter.process`).

## Follow calls into JUCE and other SDKs

Most of what happens in a plugin happens inside the framework. When your
`processBlock` calls `buffer.setSize()` or `getActiveEditor()`, OpenPlain can
read JUCE's own source to find out what those calls really do:

```
openplain explain Source --sdk JUCE=../JUCE/modules
openplain check   Source --sdk JUCE=../JUCE/modules --rules RULES.plain
```

```
**Memory, locks and I/O**
- Takes a lock: `const ScopedLock sl (activeEditorLock);` (inside JUCE's `AudioProcessor::getActiveEditor()`, which it calls) (line 711)
- Takes a lock: `std::lock_guard<std::mutex> lock(m_audioMtx);` (inside `Client::getStreamer()`, which it calls) (line 753)

**Work it hands off** (runs later or on another thread, so it isn't counted above)
- Hands `updateLatency()` to `runOnMsgThreadAsync` to run later or on another thread (line 783)
```

The SDK is read once (JUCE's 2,000 files take under a minute) and the summary
is cached in `~/.cache/openplain`, so later runs take a few seconds. Change
the SDK and it is read again automatically. Any source tree works as an SDK:
JUCE modules, the nih-plug crate, your own shared library.

To follow a call, OpenPlain needs to know which class the object belongs
to. It works that out from what is written down: parameter types, local
variable types, field types, `auto x = std::make_unique<T>()`, what a method
it already knows gives back, and base classes (so `getActiveEditor()` inside
your `AudioProcessor` subclass reaches JUCE's version).

Two things keep the results honest:

- **Handed-off work isn't counted.** A lambda given to something that runs
  it later or on another thread (`runOnMsgThreadAsync`,
  `MessageManager::callAsync`, `std::thread`, `tokio::spawn`, anything with
  "async" in its name) is listed under "Work it hands off" and doesn't count
  against your real-time rules. Lambdas given to anything else are treated
  as running right away.
- **Debug-only checks are separate.** `jassert`, `debug_assert!` and C
  `assert` are switched off in release builds, so they're listed as
  "Debug-only checks" and not as crashes, and they aren't carried up to
  callers.

## Project settings

Put a `.openplain/config.json` at the top of the project:

```json
{
  "sdk":   ["JUCE=../JUCE/modules"],
  "io":    ["logln", "traceln"],
  "alloc": ["runOnMsgThreadAsync"],
  "lock":  ["LockByID"],
  "deferred": ["runOnAudioWorker"],
  "ignore_macros": ["MY_PLUGIN_EXPORT"]
}
```

- `sdk`: SDK source folders to follow calls into (relative to the project).
- `alloc`, `free`, `lock`, `io`, `panic`, `mutating`: your codebase's own
  names. Memory, lock and I/O detection starts from lists of known names
  (`malloc`, `push_back`, `lock_guard`, `println!`, `Console.WriteLine`…) and
  these add to them.
- `deferred`: your own helpers that run a lambda later or on another thread.
- `ignore_macros`: decoration macros the C++ reader should skip over.

## Use it in Zed

### On the code: hover and end-of-line notes

`openplain lsp` is a language server, and [`editors/zed`](editors/zed) is a
small Zed extension that starts it. Hover over a line to read what it does,
or over a function's first line for a summary. A short note also sits at the
end of the lines that matter:

```
self.envelope = level;                       Changes its own envelope
history_.push_back(envelope_);               ⚠ May allocate memory: history_.push_back(…)
```

1. Install OpenPlain as above, so that `openplain` runs in a terminal.
2. In Zed, run `zed: install dev extension` from the command palette and
   choose the `editors/zed` folder. Zed builds it, which needs Rust from
   [rustup](https://rustup.rs).
3. Zed hides end-of-line notes by default. Turn them on in `settings.json`:

```json
{
  "inlay_hints": { "enabled": true }
}
```

That setting also shows notes from other language servers, such as
rust-analyzer's types. To keep only the hover from OpenPlain, or to use an
`openplain` that is not on your `PATH`:

```json
{
  "lsp": {
    "openplain": {
      "binary": { "path": "/full/path/to/openplain" },
      "initialization_options": { "hints": false }
    }
  }
}
```

If you set `language_servers` for a language, keep `"..."` in the list or add
`"openplain"`. C# needs Zed's C# extension. The project's
`.openplain/config.json` applies here too. While you type, a changed line has
no note until OpenPlain has read it again.

### As tasks

Zed can also run the command-line tool. Copy
[`examples/zed/tasks.json`](examples/zed/tasks.json) to `.zed/tasks.json`
in a project (or to `~/.config/zed/tasks.json` for every project), then run
`task: spawn` from the command palette:

| Task | What it does |
|---|---|
| OpenPlain: explain this function | the function under the cursor, in plain English |
| OpenPlain: explain this file | every function in the open file |
| OpenPlain: check rules | your `RULES.plain` against the whole project |
| OpenPlain: what changed since I approved | `openplain review` in words |
| OpenPlain: approve how the code behaves now | `openplain approve` |

The explain tasks read the whole project, so types from headers and the
SDKs in `.openplain/config.json` still count, and report only the open file.
They open the report in Zed; run `markdown: open preview` on it to read it
formatted. Opening it needs Zed's `zed` command, which `cli: install`
sets up on macOS.

To run them from the keyboard, add the bindings in
[`examples/zed/keymap.json`](examples/zed/keymap.json) to your
`keymap.json` (`zed: open keymap`).

When an agent writes the code in Zed's agent panel, a line in the
project's `CLAUDE.md` or `AGENTS.md` such as "Before you finish, run
`openplain check . --rules RULES.plain` and fix anything BROKEN" makes it
check its own work.

## How it works

OpenPlain is written in Python. The reading is done by tree-sitter, a fast
parser written in C that many code editors use.

1. **Parse.** tree-sitter turns each file into a syntax tree. Same idea as a
   compiler's first step, for every language. For C and C++, framework
   macros that would confuse a parser (`JUCE_API`, `JUCE_LEAK_DETECTOR (X)`)
   are blanked out first without moving any line.
2. **One shared model.** Every language becomes the same small set of facts:
   inputs, outputs, what it changes, what it reads, early stops, failures,
   loops, allocations, locks, I/O, calls and fixed numbers
   (`openplain/model.py`). `openplain explain --json` prints the model.
3. **Follow the data and the calls.** If a loop variable comes from the
   buffer, writing to it counts as changing the buffer. If `process()`
   calls `self.update_filters()` or JUCE's `AudioBuffer::setSize()` and that
   allocates, `process()` allocates too (`index.py`, `propagate.py`).
4. **Render.** The model is written out as English (`render.py`), compared
   (`diff.py`) or checked against rules (`rules.py`).

## Honest limits

- "None found" means none of the *known* names. Add yours to `config.json`.
- Calls are followed only when the object's class is written down
  somewhere it can see. A call on an object whose type it can't work out is
  listed under "Other code it uses" but not followed.
- Virtual calls are followed to the version in the class named in the
  code, not to every override.
- Standard libraries (C++ std, Rust std, .NET) have no source to read, so
  they are covered by the known-name lists instead.
- C/C++ macros are not expanded, and for `#if … #else … #endif` only the
  first branch is read, so code that only exists on another platform can
  be missed.
- Python's dynamic behaviour can hide things.
- Conditions are translated mechanically. Anything it can't phrase stays as
  code in backticks rather than being guessed at.

## What's next

- An optional AI layer that adds the *why* ("this smooths the release so it
  doesn't click"), always marked as AI commentary and never mixed with the
  facts above.
- Edit the English, have an agent change the code to match, and let
  `check` + `review` prove it did.
- An HTML viewer, Objective-C and Swift.
- Following `std::function` and callback members to whatever was stored in them.

## Tests

    pip install pytest
    pytest tests

| Folder | What |
|---|---|
| `openplain/` | the reader (`extract.py`), the shared model, the English report, diff, rules, SDK index and call following |
| `tests/` | the test suite |
| `examples/` | the same limiter in all five languages, an edited Rust version for the diff, a rules file, the reports they produce, and a GitHub Actions example (`examples/ci/`) |

## License

The source code is licensed under either of the MIT licence (`LICENSE-MIT`)
or the Apache License 2.0 (`LICENSE-APACHE`), at your option, copyright
Marcos Quirino Deida. Unless you say otherwise, a contribution you submit
for inclusion is dual licensed the same way, without any additional terms.

OpenPlain uses tree-sitter (MIT) and tree-sitter-language-pack (MIT, plus
the licences of the grammars it bundles). They are installed as
dependencies and are not part of this repository.
