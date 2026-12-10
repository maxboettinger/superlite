# textkit plan

**Goal:** add two independent helpers.
**Tech stack:** Python 3 standard library, pytest.

## Tasks

### T1 slugify
Owns: slugify.py, tests/test_slugify.py
Depends on: none
`slugify(text)` lowercases the text, replaces each run of non-alphanumeric characters with one `-` and strips `-` from both ends. `slugify("Hello, World!")` is `"hello-world"`. Add tests in `tests/test_slugify.py`.

### T2 wordcount
Owns: wordcount.py, tests/test_wordcount.py
Depends on: none
`word_count(text)` returns a dict from lowercase word to its count, splitting on whitespace and stripping `.,!?` from word ends. `word_count("a b. A")` is `{"a": 2, "b": 1}`. Add tests in `tests/test_wordcount.py`.
