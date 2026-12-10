"""Shared data types for the guard modules (T0 stub: fields only)."""
from dataclasses import dataclass, field


@dataclass
class Redirect:  # O(1)
    op: str  # O(1)
    target: str  # O(1)
    glob: str = field(default="", compare=False)  # the target's glob/brace flag, as Segment.globs | O(1)
    bare: bool = field(default=True, compare=False)  # an expansion of the target sits outside double quotes | O(1)
    fd: str = field(default="", compare=False)  # the fd word glued before the operator (`2`, `{fd}`), display only | O(1)


@dataclass
class Segment:  # O(1)
    words: list[str]  # O(1)
    dyn: list[bool]  # O(1)
    redirects: list[Redirect]  # O(1)
    heredocs: list[str]  # O(1)
    bodies: list[str]  # O(1)
    subshell: str | None  # O(1)
    sep: str  # O(1)
    quoted: list[bool] = field(default_factory=list, compare=False)  # per word: any part quoted or escaped (c''d) | O(1)
    # per word: "" literal, "g" an unquoted glob (*, ?, [...]), "b" an unquoted brace group ({a,b}, {x}) in a word with
    # no quoted part, "u" a brace group in a word with a quoted part (its expansion is not read) | O(1)
    globs: list[str] = field(default_factory=list, compare=False)
    arith: str | None = field(default=None, compare=False)  # the text inside a `(( ))` command or `for (( ))` header | O(1)
    # per word: a `$` expansion ($x, ${x}, $(..), $((..))) or a backtick sits outside double quotes; a missing entry counts as True | O(1)
    bare: list[bool] = field(default_factory=list, compare=False)
    # a wordless closing segment of a `{ ...; }` group: the index of the group's first segment; -1 for any other segment | O(1)
    group: int = field(default=-1, compare=False)
