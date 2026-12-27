# Changelog

## Unreleased

### Added
- `openplain lsp`: a language server that shows the explanations on the code, as a hover and as a short note at the end of the line.
- A Zed extension in `editors/zed` that starts it.
- Line numbers for "What it looks at", "Other code it uses" and "Fixed numbers", and every line a change or call happens on, not just the first.

### Fixed
- OpenPlain did not start with tree-sitter-language-pack 2.0 or newer, which a fresh install gets.

## 0.1.0-alpha

First public pre-release.

### Added
- `openplain explain`: every type and function in C, C++, Rust, C# and Python described in plain English, straight from the syntax tree, with line numbers: what it takes in, gives back, changes and looks at, when it stops early, how it can fail, what it repeats, and the fixed numbers it depends on.
- A watch list of functions that allocate memory, take locks, do file, console or network I/O, or can crash, with audio-thread code first.
- `openplain diff`: what changed in behaviour between two versions. Formatting, comments, local names and moved lines are ignored.
- `openplain approve` and `openplain review`: save the behaviour you signed off on, and list what changed since, with exit code 1 for CI.
- `openplain check`: rules in plain English ("`*process*` must be real-time safe", "only changes buffer and envelope"). A rule it does not understand, or one that matches no function, fails.
- `--sdk`: calls are followed into SDK source such as JUCE or nih-plug. The SDK is read once and cached in `~/.cache/openplain`.
- Calls on objects are followed when their class is written down (parameters, locals, fields, return values, base classes).
- Lambdas handed to async or thread helpers are listed as work handed off and do not count against real-time rules.
- `jassert`, `debug_assert!` and C `assert` are listed as debug-only checks, not as crashes.
- Project settings in `.openplain/config.json`: SDK folders and your own allocation, lock, I/O and hand-off names.
- `explain --file` reads the whole project but reports one file, and `--only` takes an editor's symbol text such as `fn process(&mut self)`.
- Zed tasks and key bindings in `examples/zed/`.
- C and C++ framework macros (`JUCE_API`, `JUCE_LEAK_DETECTOR (X)`) are blanked before parsing, without moving any line.
