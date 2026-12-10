"""Shared data types for the guard modules (T0 stub: fields only)."""
from dataclasses import dataclass, field


@dataclass
class Redirect:
    op: str
    target: str
    glob: str = field(default="", compare=False)  # the target's glob/brace flag, as Segment.globs
    bare: bool = field(default=True, compare=False)  # an expansion of the target sits outside double quotes
    fd: str = field(default="", compare=False)  # the fd word glued before the operator (`2`, `{fd}`), display only


@dataclass
class Segment:
    words: list[str]
    dyn: list[bool]
    redirects: list[Redirect]
    heredocs: list[str]
    bodies: list[str]
    subshell: str | None
    sep: str
    quoted: list[bool] = field(default_factory=list, compare=False)  # per word: any part quoted or escaped (c''d)
    # per word: "" literal, "g" an unquoted glob (*, ?, [...]), "b" an unquoted brace group ({a,b}, {x}) in a word with
    # no quoted part, "u" a brace group in a word with a quoted part (its expansion is not read)
    globs: list[str] = field(default_factory=list, compare=False)
    arith: str | None = field(default=None, compare=False)  # the text inside a `(( ))` command or `for (( ))` header
    # per word: a `$` expansion ($x, ${x}, $(..), $((..))) or a backtick sits outside double quotes; a missing entry counts as True
    bare: list[bool] = field(default_factory=list, compare=False)
    # a wordless closing segment of a `{ ...; }` group: the index of the group's first segment; -1 for any other segment
    group: int = field(default=-1, compare=False)
