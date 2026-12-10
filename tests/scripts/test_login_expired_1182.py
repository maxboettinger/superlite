"""A worker whose account shows Claude Code's `Login expired` text counts as signed out (#1182)."""
import sys
import pytest
from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import accounts as ac  # noqa: E402
import fleet_remote_account as fra  # noqa: E402

EXPIRED = "Login expired · Run /login to sign in again, or re-authenticate your Anthropic profile"
OLD = ["Login reached its time limit · Please run /login", "Not logged in · Please run /login", "Invalid API key · Please run /login"]


@pytest.mark.parametrize("t", ["Login expired · Please run /login", EXPIRED])
def test_signed_out_stop_login_expired(t):
    assert fra.signed_out_stop({"last": t}) is True


def test_login_expired_quoted_in_report_is_no_stop():
    assert fra.signed_out_stop({"last": "Done.\nLogin expired · Please run /login"}) is False
    assert fra.signed_out_stop({"last": "Login expired"}) is False


def test_sign_in_screen_login_expired():
    assert ac.sign_in_screen("│ " + EXPIRED) is True
    assert ac.sign_in_screen("the Login expired case") is False


def test_login_screen_login_expired():
    assert fra.login_screen("> \nLogin expired · Run /login to sign in again") is True


@pytest.mark.parametrize("t", OLD)
def test_old_marks_kept(t):
    assert fra.signed_out_stop({"last": t}) is True
    assert ac.sign_in_screen(t) is True


def test_login_screen_ignores_midsentence_login_expired():
    assert fra.login_screen("Investigate the Login expired case") is False
    assert fra.login_screen("│ " + EXPIRED) is True
    assert fra.login_screen("»» Login expired · Run /login to sign in again") is True
