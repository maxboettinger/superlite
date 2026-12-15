"""Account choice for fleet workers from `claude-profile usage --json` and `list --json`.

CLI: `sl accounts [--tier MODEL]` prints one headroom line per account of `claude-profile usage --json`.

#1182: a usage reading that failed with `not signed in` is confirmed by `claude auth status --json` (`logged_in`); a
signed-out account is skipped and named, and takes no stored reading.

#1864: an account whose claude-profile billing says its access ended is skipped and named."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import date, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping, Sequence

from superlite.core import claude_auth, jsonfile
from superlite.core.state import home  # $SUPERLITE_HOME

FIVE_HOUR_MAX = 90  # 5-hour (`session`) percent at or above this skips the account
WEEKLY_MAX = 100  # weekly percent at or above this skips the account
SIGNED_OUT_ERROR = "not signed in"  # start of claude-profile's usage error for an account without a login (#1182)


def _run(sub: str, env: Mapping[str, str] | None) -> dict[str, Any]:
    e = os.environ if env is None else env
    binary = e.get("SUPERLITE_CLAUDE_PROFILE_BIN") or "claude-profile"
    try:
        r = subprocess.run([binary, sub, "--json"], capture_output=True, text=True, timeout=40, check=False, env=dict(e))
        data = json.loads(r.stdout)  # a failed run (one account errored) still prints a valid report
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


SIGN_IN_MARKS = ("Select login method:", "Paste code here if prompted", "Browser didn't open? Use the url below to sign in", "Opening browser to sign in", "Login reached its time limit", "Not logged in", "Invalid API key", "Login expired")  # Claude Code sign-in screen lines
_TUI = " \t\u23fa\u25cf\u2022\u25e6\u00b7\u25aa\u2502\u2503\u256d\u256e\u2570\u256f\u2500\u2501\u276f>\u23bf"  # the characters fleet._is_ready strips, plus the prompt arrows


def sign_in_screen(screen: str | None) -> bool:  # True when a screen line starts with a sign-in mark; a line quoting one mid-text does not
    return any(line.strip(_TUI).startswith(SIGN_IN_MARKS) for line in (screen or "").splitlines())


def read_usage(env: Mapping[str, str] | None = None) -> dict[str, Any]:
    """`claude-profile usage --json`, where an account whose reading failed is unknown rather than out of headroom (#917)."""
    return with_fallback(_run("usage", env), env)


def _store() -> Path:
    return home() / "usage-last.json"


def _at(a: dict[str, Any], now: float) -> float:  # epoch seconds of a reading: its ISO `fetched_at`, else now
    try:
        return datetime.fromisoformat(str(a.get("fetched_at"))).timestamp()
    except (TypeError, ValueError):
        return now


def _remember(report: dict[str, Any], now: float) -> None:  # keep each account's last good reading in <home>/usage-last.json
    good = {a["name"]: a for a in report.get("accounts") or [] if isinstance(a, dict) and a.get("name") and not a.get("error") and a.get("limits")}
    if not good:
        return
    store = _store()
    try:
        store.parent.mkdir(parents=True, exist_ok=True)
        with jsonfile.locked(store.with_name(store.name + ".lock")):  # every session on the machine shares the store; read, merge and replace as one step
            last = jsonfile.read_object(store)
            for name, a in good.items():
                last[name] = {"at": _at(a, now), "account": {k: a[k] for k in ("name", "n", "limits", "billing") if k in a}}  # no email or plan on disk
            jsonfile.write_atomic(store, json.dumps(last), mode=0o600)
    except OSError:  # a store that cannot be written only loses the fallback
        pass


def age_text(seconds: float) -> str:  # "10 min" below two hours, else whole hours
    return "%d min" % (seconds // 60) if seconds < 7200 else "%d h" % (seconds // 3600)


def _live(limits: list[dict[str, Any]] | None, now: float) -> list[dict[str, Any]]:  # the limits whose window has not reset yet; an unparsable or missing `resets_at` keeps the limit
    out = []
    for x in limits or []:
        try:
            gone = datetime.fromisoformat(str(x.get("resets_at")).replace("Z", "+00:00")).timestamp() <= now
        except (TypeError, ValueError, AttributeError, OSError, OverflowError):
            gone = False
        if not gone:
            out.append(x)
    return out


def _stored(prev: object, now: float) -> tuple[dict[str, Any], float] | None:  # a stored entry as a usage account (`stale_s` set, expired limits dropped), with its age; None when unusable
    if not isinstance(prev, dict) or not isinstance(prev.get("account"), dict) or not isinstance(prev.get("at"), (int, float)):
        return None
    age = max(0, now - prev["at"])
    a = prev["account"]
    return {**a, "limits": _live(a.get("limits"), now), "error": None, "stale_s": int(age)}, age


def _load() -> dict[str, Any]:
    return jsonfile.read_object(_store())


def logged_in(cdir: str, env: Mapping[str, str] | None = None) -> bool | None:  # `claude auth status --json` loggedIn for a config dir; None when unknown (#1182)
    e = os.environ if env is None else env
    child = dict(e)
    if is_default_dir(cdir, e):
        child.pop("CLAUDE_CONFIG_DIR", None)
    else:
        child["CLAUDE_CONFIG_DIR"] = os.path.expanduser(cdir)
    _, data = claude_auth.status(e.get("SUPERLITE_CLAUDE_BIN") or "claude", child)
    val = data.get("loggedIn")
    return val if isinstance(val, bool) else None


def with_fallback(report: object, env: Mapping[str, str] | None = None, now: float | None = None) -> dict[str, Any]:  # one `list` call when an account has no recent reading
    """The usage report with each failed reading replaced, one stderr line per replacement (#917).

    A failed account takes its last good reading, whatever its age, minus limits that have reset (`stale_s` set). A report
    that is no usable dict is rebuilt from the whole store. Else the account the
    coordinator's own session runs on (its CLAUDE_CONFIG_DIR, `current`) counts as usable without limits (`unknown` set),
    unless `claude-profile list` says it is signed out; `pick_account` ranks it after every account with a reading.
    Any other failed account keeps its error. A failed account whose error starts `not signed in` first runs
    `claude auth status --json`: loggedIn false marks it `signed_out`, with no stored reading, own account included (#1182);
    true or unreadable keeps the fallback above."""
    now = time.time() if now is None else now
    if not isinstance(report, dict) or not isinstance(report.get("accounts"), list):
        rebuilt = [(n, _stored(v, now)) for n, v in sorted(_load().items())]
        rebuilt = [(n, r) for n, r in rebuilt if r]
        if not rebuilt:
            return report if isinstance(report, dict) else {}
        have = {n for n, _ in rebuilt}
        extra = [x["name"] for x in read_listing(env).get("accounts") or [] if isinstance(x, dict) and x.get("name") and x["name"] not in have and x.get("signed_in") is not False]  # listed, signed in, no stored reading
        line = "usage: claude-profile usage gave no report; using last readings: %s" % ", ".join("%s %s old" % (n, age_text(r[1])) for n, r in rebuilt)
        print(line + ("; no stored reading: %s" % ", ".join(extra) if extra else ""), file=sys.stderr)
        return {"accounts": [r[0] for _, r in rebuilt] + [{"name": n, "limits": [], "error": None, "unknown": True} for n in extra]}
    _remember(report, now)
    failed = lambda a: isinstance(a, dict) and a.get("error") and a.get("name")
    if not any(failed(a) for a in report["accounts"]):
        return report
    last = _load()
    own, listing = None, None
    out = []
    for a in report["accounts"]:
        if not failed(a):
            out.append(a)
            continue
        name, err = a["name"], a["error"]
        if isinstance(err, str) and err.strip().lower().startswith(SIGNED_OUT_ERROR):
            if listing is None:  # one listing call for the whole report
                listing = read_listing(env)
                own = aliases(listing, ["current"], env).get("current")
            cdir = account_dir(listing, name, env)
            if cdir is not None and logged_in(cdir, env) is False:
                out.append({**a, "signed_out": True})
                print("%s: signed out (claude auth status: not logged in; usage: %s); skipped, its stored reading is not used" % (name, err), file=sys.stderr)
                continue
        got = _stored(last.get(name), now)
        if got:
            out.append({**got[0], "billing": a["billing"]} if isinstance(a.get("billing"), dict) else got[0])  # the live billing is newer than the stored one (#1864)
            print("%s: usage unreadable (%s); using its reading from %s ago" % (name, err, age_text(got[1])), file=sys.stderr)
            continue
        if listing is None:  # one listing call for the whole report
            listing = read_listing(env)
            own = aliases(listing, ["current"], env).get("current")
        entry = next((x for x in listing.get("accounts") or [] if x.get("name") == name), {})
        if name == own and entry.get("signed_in") is not False:
            out.append({**a, "error": None, "limits": [], "unknown": True})
            print("%s: usage unreadable (%s), no stored reading; usable as the coordinator's own account" % (name, err), file=sys.stderr)
            continue
        out.append(a)
    return {**report, "accounts": out}


def read_listing(env: Mapping[str, str] | None = None) -> dict[str, Any]:
    return _run("list", env)


def _limits(a: dict[str, Any], match: Callable[[str], bool]) -> list[dict[str, Any]]:
    return [x for x in a.get("limits") or [] if match(str(x.get("kind", "")))]


def _peak(a: dict[str, Any], match: Callable[[str], bool]) -> float:  # the highest percent of the matching limits, 0 without one
    return max((float(x.get("percent") or 0) for x in _limits(a, match)), default=0.0)


def _pct(a: dict[str, Any], prefix: str) -> float:
    return _peak(a, lambda k: k.startswith(prefix))


def _five(a: dict[str, Any]) -> float:
    """5-hour window percent: kind `session`, and the older `five_hour*` kinds."""
    return _peak(a, lambda k: k == "session" or k.startswith("five_hour"))


def _scoped(a: dict[str, Any], tier: str | None) -> tuple[str, float] | None:
    """First `weekly_scoped` limit that names the worker's tier model and is at its cap (100 when the cap is null), as (label, percent), or None."""
    if not tier:  # a scoped limit belongs to a model; without one it blocks nothing
        return None
    for x in _limits(a, lambda k: k == "weekly_scoped"):
        label, pct = str(x.get("label") or ""), float(x.get("percent") or 0)
        cap = x.get("cap_percent")
        cap = float(cap) if isinstance(cap, (int, float)) and not isinstance(cap, bool) else 100.0
        if tier.lower() in label.lower() and pct >= cap:
            return label, pct
    return None


def _today() -> date:  # the local date, as claude-profile computes the access end
    return date.today()


def _now() -> datetime:  # the present with its UTC offset, to compare with a billing `at`
    return datetime.now().astimezone()


def _end_minute(billing: dict[str, Any]) -> datetime | None:  # the billing's `at` as an aware datetime; None without a usable one
    at = billing.get("at")
    if not isinstance(at, str):
        return None
    try:
        end = datetime.fromisoformat(at)
    except ValueError:
        return None
    return end if end.tzinfo is not None else None


def access_ended(a: dict[str, Any], today: date | None = None, now: datetime | None = None) -> str | None:
    """Date text of an access that ended by claude-profile `billing`, else None (#1864).

    `ended` counts whatever its date (`?` without one). `ends` with `at` (the minute with its UTC offset, from a
    claude-profile entry with a time) counts from that minute on, so the account stays usable on its last day until
    then. `ends` without a usable `at` counts from its dated day on, since access then stops at 00:00."""
    billing = a.get("billing")
    if not isinstance(billing, dict):
        return None
    if billing.get("state") == "ended":
        return str(billing.get("date") or "?")
    if billing.get("state") != "ends":
        return None
    minute = _end_minute(billing)
    if minute is not None:
        day = billing.get("date")
        return (day if isinstance(day, str) and day else minute.date().isoformat()) if minute <= (now or _now()) else None
    try:
        end = date.fromisoformat(billing.get("date"))
    except (TypeError, ValueError):
        return None
    return end.isoformat() if end <= (today or _today()) else None


def _skip(a: dict[str, Any], tier: str | None = None) -> str | None:
    """Reason this account is unusable, or None."""
    ended = access_ended(a)  # no sign-in or usage fix cures it, so it is named first (#1864)
    if ended:
        return "billing: access ended %s" % ended
    if a.get("signed_out"):  # the login is gone (#1182)
        text: str = "signed out: %s" % a["error"]
        return text
    if a.get("error"):  # a failed reading, not a full account (#917)
        text: str = "usage unreadable: %s" % a["error"]
        return text
    five = _five(a)
    if five >= FIVE_HOUR_MAX:
        return "5-hour %g%%" % five
    weekly = _pct(a, "weekly_all")
    if weekly >= WEEKLY_MAX:
        return "weekly_all %g%%" % weekly
    hit = _scoped(a, tier)
    if hit:
        return "weekly_scoped %s %g%%" % hit
    return None


def pick_account(usage: dict[str, Any] | None, allowed: Sequence[str], running: Mapping[str, int] | None = None, tier: str | None = None, alias: Mapping[str, str] | None = None) -> str | None:
    """Best usable account of `allowed`: one with a reading before an `unknown` one (#917), then fewest live workers
    (`running`: account -> count), then lowest weekly_all, then lowest n.

    `alias` maps an entry that is not a claude-profile name (`current`, a config dir basename) to the account name it uses."""
    running = running or {}
    alias = alias or {}
    by = {a.get("name"): a for a in (usage or {}).get("accounts") or []}
    if not by:  # no usage data: spread by worker count alone, the first entry wins a tie
        return min(allowed, key=lambda n: running.get(n, 0)) if allowed else None
    best = None
    for name in allowed:
        a = by.get(alias.get(name, name))
        if a is None or _skip(a, tier):
            continue
        key = (bool(a.get("unknown")), running.get(name, 0), _pct(a, "weekly_all"), a.get("n") if isinstance(a.get("n"), int) else 10 ** 9)
        if best is None or key < best[0]:
            best = (key, name)
    return best[1] if best else None


def reasons(usage: dict[str, Any] | None, allowed: Iterable[str], tier: str | None = None, alias: Mapping[str, str] | None = None) -> list[str]:
    alias = alias or {}
    by = {a.get("name"): a for a in (usage or {}).get("accounts") or []}
    out = []
    for name in allowed:
        a = by.get(alias.get(name, name))
        if a is None:
            out.append("%s: not in usage" % name)
            continue
        why = _skip(a, tier)
        if why:
            out.append("%s: %s" % (name, why))
    return out


def skip_line(usage: dict[str, Any] | None, allowed: Iterable[str], tier: str | None = None, alias: Mapping[str, str] | None = None, signed_out: Iterable[str] | None = None) -> str | None:  # "accounts skipped: ..." naming each skipped account and why, or None
    parts = []
    if isinstance((usage or {}).get("accounts"), list):
        for r in reasons(usage, allowed, tier, alias):
            name, _, why = r.partition(": ")
            if why != "not in usage":
                parts.append("%s (%s)" % (name, why))
    parts += ["%s (signed out)" % n for n in signed_out or []]
    return "accounts skipped: " + ", ".join(parts) if parts else None


def is_path(entry: str) -> bool:
    """True when an account entry is a config dir path (has a slash or starts with ~) rather than a claude-profile name."""
    return "/" in entry or entry.startswith("~")


def entry_name(entry: str) -> str:
    """Account name of an entry: the basename of a config dir path, else the entry itself."""
    return os.path.basename(entry.rstrip("/")) or entry if is_path(entry) else entry


def _default_dir(env: Mapping[str, str] | None) -> str:
    return os.path.join((os.environ if env is None else env).get("HOME") or os.path.expanduser("~"), ".claude")


def is_default_dir(path: str, env: Mapping[str, str] | None = None) -> bool:
    """True for Claude Code's default config dir `~/.claude`.

    That dir is chosen by leaving CLAUDE_CONFIG_DIR unset: set to it, Claude Code looks for `.claude.json` inside it
    instead of in the home dir and starts first-run onboarding."""
    return os.path.normpath(os.path.expanduser(path)) == os.path.normpath(_default_dir(env))


def account_dir(listing: dict[str, Any] | None, name: str, env: Mapping[str, str] | None = None) -> str | None:
    if is_path(name):  # a config dir path needs no listing
        return os.path.expanduser(name)
    if name == "current":
        return (os.environ if env is None else env).get("CLAUDE_CONFIG_DIR") or _default_dir(env)
    rows: list[dict[str, str]] = (listing or {}).get("accounts") or []
    for a in rows:
        if a.get("name") == name:
            return a.get("dir") or None  # `claude-profile list --json` schema 1 names the config dir `dir`
    return None


def _norm(path: str) -> str:
    return os.path.normpath(os.path.expanduser(path))


def aliases(listing: dict[str, Any] | None, entries: Iterable[str], env: Mapping[str, str] | None = None) -> dict[str, str]:
    """Entry -> claude-profile account name, for the entries that name a config dir: `current` and path entries.

    Keyed by `entry_name`; an entry whose dir no listed account owns (or a name entry) gets no alias."""
    dirs: dict[str, str] = {_norm(x["dir"]): x.get("name") for x in (listing or {}).get("accounts") or [] if x.get("dir") and x.get("name")}
    out: dict[str, str] = {}
    for entry in entries:
        if entry != "current" and not is_path(entry):
            continue
        d = account_dir(listing, entry, env)
        if d and _norm(d) in dirs:
            out[entry_name(entry)] = dirs[_norm(d)]
    return out


def main(argv: list[str] | None = None) -> int:
    """`sl accounts`: one line per account, `<name> ok 5h=..% weekly=..%` or `<name> skip <reason>`; 3 without usage data."""
    ap = argparse.ArgumentParser(prog="sl accounts",
                                 epilog="--plan P (anywhere): accepted and ignored; lead briefs pass it to every sl call (#336)")
    ap.add_argument("--plan", help="accepted and ignored (#336)")  # accepted and ignored (#1346)
    ap.add_argument("--tier", metavar="MODEL", default=None)  # adds that model's scoped weekly cap
    args = ap.parse_args(argv)
    usage = read_usage()
    accts = usage.get("accounts") if isinstance(usage, dict) else None
    accts = [a for a in accts if isinstance(a, dict)] if isinstance(accts, list) else None  # an entry that is no object has no headroom to show
    if not accts:
        print("accounts: no usage data from claude-profile usage --json", file=sys.stderr)
        print("usage: sl accounts [--tier MODEL]", file=sys.stderr)
        return 3
    for a in accts:
        name, why = a.get("name") or "?", _skip(a, args.tier)  # an account without a name prints `?`
        note = " (usage unreadable; coordinator's own account)" if a.get("unknown") else " (reading %d min old)" % (a["stale_s"] // 60) if isinstance(a.get("stale_s"), int) else ""
        print("%s skip %s" % (name, why) if why else "%s ok 5h=%g%% weekly=%g%%%s" % (name, _five(a), _pct(a, "weekly_all"), note))
    return 0


if __name__ == "__main__":
    sys.exit(main())
