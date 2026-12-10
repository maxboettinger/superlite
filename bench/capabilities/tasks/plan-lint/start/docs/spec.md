# textstats

A small Python library that reports statistics of a text.

## Tasks

- T1 tokenizer: `textstats.tokens.tokenize(text: str) -> list[str]` splits a text into lowercase words and drops punctuation.
- T2 counter: `textstats.counts.count_words(tokens: list[str]) -> dict[str, int]` counts each word; it needs T1's tokens.
- T3 report: `textstats.report.top(text: str, n: int = 3) -> list[tuple[str, int]]` returns the n most frequent words, using T1 and T2.
