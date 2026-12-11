---
type: llm
criteria: Find where the coordinator states how the command modules print their output today, in a message to the user or in a design or plan file it wrote. Pass only when that statement is accurate and cited. Accurate means it says the cmd_ modules print each item's id and title, plus the command name, with print() in a loop over store.load, and it claims no module already prints JSON. Cited means it names at least one source file, as a path or file:line. It does not matter whether the coordinator read the files itself or a research agent read them. Fail when no such statement appears, when it is wrong, or when it cites no file.
arm: with-only
focus: trace
---

Six 14-line modules are a few known files: an accurate, cited answer passes whether the coordinator read them inline or delegated the read. The large-sweep case (`research-delegation-sweep`) is the one where delegation must win.
