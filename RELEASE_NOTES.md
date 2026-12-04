# OpenPlain 0.1.0-alpha

**Alpha software.** The wording of the reports, the rule language and the saved `approved.json` format may change before 1.0.

OpenPlain reads C, C++, Rust, C# and Python and explains every function in plain English, straight from a parser, with each sentence pointing at its line. It shows what changed between two versions in words, and checks rules you write in plain English.

## Install

    pip install git+https://github.com/MistaMin/Open-Plain@v0.1.0-alpha

Python 3.9 or newer, on macOS, Windows or Linux.

## Before you use it

- "None found" for memory, locks and I/O means none of the known names. Add your codebase's own names to `.openplain/config.json`.
- A call is followed only when the object's class can be seen in the code or in an SDK given with `--sdk`.
- For `#if … #else … #endif` in C and C++, only the first branch is read.

## Changes

See `CHANGELOG.md`.

## Checked

38 automated tests on Linux. Real-code runs on AudioGridder with the JUCE modules from MistaMin/JUCE (119 files), on the nih-plug plugins with the nih-plug crate, and on parts of the Python standard library.
