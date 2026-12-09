"""#1538: the researcher's Bash judge allows read-only gh, grep, git grep, find and git -C forms."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import fleet_roles as fr  # noqa: E402

GH_VIEW = [
    "gh issue view 1538", "gh issue view 1538 --json title", "gh issue list --state open", "gh pr view 1538",
    "gh pr list", "gh pr diff 1538", "gh pr checks 1538", "gh run view 1538", "gh run list -L 5",
    "gh release view v1.0", "gh release list", "gh repo view", "gh search issues guard --repo o/r",
]


@pytest.mark.parametrize("command", GH_VIEW)
def test_gh_view_forms_pass(command):
    assert fr.research_bash_refusal(command) is None


@pytest.mark.parametrize("command", ["gh pr view 1 --web", "gh issue view 1 -w", "gh repo view --web=true",
                                     "gh issue view 1 -cw", "gh search issues x --web"])
def test_gh_web_refused(command):
    why = fr.research_bash_refusal(command)
    assert why is not None and why.startswith("gh opens a browser: ")


def test_gh_api_get_only():
    assert fr.research_bash_refusal("gh api repos/o/r/issues/1") is None
    assert fr.research_bash_refusal("gh api --method GET x") is None
    assert fr.research_bash_refusal("gh api -X GET x --jq .title") is None
    assert fr.research_bash_refusal("gh api -X POST repos/o/r/issues") == "gh api writes: gh api -X POST repos/o/r/issues"
    for command in ["gh api -XPOST x", "gh api --method=PATCH x", "gh api x -f a=b", "gh api x -Fa=b",
                    "gh api x --raw-field a=b", "gh api x --input f.json", "gh api graphql -f query=q",
                    "gh api x --field a=b", "gh api x -if a=b", "gh api x -X", "gh api x --method", "gh api x -iXPUT"]:
        why = fr.research_bash_refusal(command)
        assert why == "gh api writes: " + command, command


def test_grep_find_pass():
    for command in ["grep -rn foo skills", "git grep -n foo", "find skills -name '*.md'", "grep -rn x skills 2>/dev/null",
                    "find . -type f -print0", "grep -- -Q x"]:
        assert fr.research_bash_refusal(command) is None, command


FIND_ACTIONS = ["-exec", "-execdir", "-ok", "-okdir", "-delete", "-fprint", "-fprint0", "-fprintf", "-fls"]


def test_write_options_refused():
    assert fr.research_bash_refusal("grep --filter=x foo .") == "grep option off the read-only list: grep --filter=x foo ."
    for command in ["grep --save-config", "grep --pager x .", "grep --view x .", "grep -Q x .", "grep -rQ x .",
                    "grep --query x .", "grep --filt=x foo ."]:
        assert fr.research_bash_refusal(command) == "grep option off the read-only list: " + command, command
    assert fr.research_bash_refusal("git grep -O foo") == "git grep option off the read-only list: git grep -O foo"
    for command in ["git grep -nO foo", "git grep --open-files-in-pager foo", "git grep --open foo"]:
        assert fr.research_bash_refusal(command) == "git grep option off the read-only list: " + command, command
    for action in FIND_ACTIONS:
        command = "find . -name x %s" % action
        assert fr.research_bash_refusal(command) == "find action off the read-only list: " + command, command
    assert (fr.research_bash_refusal("find . -name '*.py' -delete")
            == "find action off the read-only list: find . -name *.py -delete")
    assert fr.research_bash_refusal("find *") == "expands a value: find *"
    assert fr.research_bash_refusal("grep foo *") == "expands a value: grep foo *"


def test_git_dash_c():
    assert fr.research_bash_refusal("git -C /repo/x log -1") is None  # #1637 supersedes B492: -C takes one word and passes before a git read
    for command in ["git -C /tmp/x push", "git -C /tmp/x checkout main", "git -C", "git -C x grep foo"]:
        assert fr.research_bash_refusal(command) == "not on the allowlist: " + command, command


def test_unquoted_glob_refused():
    for command in ["find skills -name '*.md'", "grep -rn 'a*b' skills", "gh search issues 'a*'", "gh api 'repos/o/r?x=1'"]:
        assert fr.research_bash_refusal(command) is None, command
    for command in ["find skills -name *.md", "grep -rn foo *", "grep -rn foo -- *", "gh issue view *", "gh api repos/o/r?",
                    "find . -name [ab]"]:
        assert fr.research_bash_refusal(command) == "expands a value: " + command, command


def test_fleet_flags_gain_gh_only():
    tail = fr.research_tail()
    assert "Bash(gh issue view *)" in tail
    for rule in ["Bash(grep *)", "Bash(find *)", "Bash(gh api *)", "Bash(git -C *)", "Bash(git grep *)"]:
        assert rule not in tail
    assert set(fr.RESEARCH_READ) == {"Bash(gh api *)", "Bash(grep *)", "Bash(git grep *)", "Bash(find *)"}


def test_pipe_and_chain():
    assert fr.research_bash_refusal("grep -rn x skills | head") == "not on the allowlist: head"
    assert fr.research_bash_refusal("gh pr diff 1 | grep foo") is None
    assert fr.research_bash_refusal("git log -1 && find . -delete") == "find action off the read-only list: find . -delete"


def test_hook_message_names_the_read_forms():
    code, msg = fr.research_hook('{"agent_type": "superlite:researcher", "tool_name": "Bash", "tool_input": {"command": "touch x"}}')
    assert code == 2
    line = msg.splitlines()[1]
    assert "gh issue view, " in line and "gh api, grep, git grep, find" in line
    assert "git -C" not in line
    assert "gh api only as a GET" in line and "find without actions" in line


def test_git_grep_textconv_refused():
    for command in ["git grep --textconv foo", "git grep --text foo", "git grep --te foo", "git grep --textconv=x foo"]:
        assert fr.research_bash_refusal(command) == "git grep option off the read-only list: " + command, command
    assert fr.research_bash_refusal("git grep --no-textconv foo") is None


def test_git_grep_glob_after_dashdash():
    assert fr.research_bash_refusal("git grep needle -- '*.py'") is None
    assert fr.research_bash_refusal("git grep needle -- *.py") == "expands a value: git grep needle -- *.py"
    assert fr.research_bash_refusal("git log -- *.py") is None


def test_short_options_follow_flag_arity():
    for command in ["gh repo view --json owner -q.owner.login", "gh repo view --json owner -qw", "grep -eQ needle .",
                    "git grep -eO needle", "grep -m5Q needle ."]:
        assert fr.research_bash_refusal(command) is None, command
    for command in ["gh issue view 1 -wq x", "gh issue view 1 -cw", "grep -nQ x .", "grep -rQ x .", "git grep -nOx foo"]:
        assert fr.research_bash_refusal(command) is not None, command
