# Sourced by the hooks (not a hook itself): which .superlite folder this session uses. The same order as
# skills/subagent-driven-development/scripts/state.py, so hooks and sl always agree:
#   1. $SUPERLITE_STATE_DIR, ignored (as if unset) while the cwd is in another project than that folder;
#   2. the run of the linked worktree the cwd is in (the nearest `.git` above it is a file) while its .superlite holds a
#      run marker (stable.json, prime.md or pool.json): it wins over the session's binding (#178);
#   3. the session's binding: ${SUPERLITE_HOME:-$HOME/.superlite}/sessions/<session_id from the hook input>, whose
#      first line is the bound .superlite path (written by `sl orchestrator set|approve|bind` and `lint --stable`);
#      used while that folder exists, its `session` file names no other session and the cwd is in no other project;
#   4. legacy: <CLAUDE_PROJECT_DIR, else the input's cwd, else $PWD>/.superlite; after step 1 or 3 rejected a folder
#      (#1812) <the cwd (_sl_cwd)>/.superlite as state.resolve() picks it; when that folder lies in <plugin root>/skills
#      (normalized, then resolved) the session's launch folder (CLAUDE_PROJECT_DIR, else SUPERLITE_PROJECT_DIR), else as before;
#      either way unless its `session` file names another live session (one whose binding points at that folder):
#      another session's run never gates this one.
# Another project (steps 1 and 3, state.foreign_project, #1221 #1229): the cwd (the input's, else CLAUDE_PROJECT_DIR,
# else $PWD) and the folder lie in two git checkouts with different tops and git common dirs. Same project: a cwd or
# folder outside git (a probe folder excepted, below; or no existing absolute cwd), a private folder, an equal top, a direct child of <folder>/repos/,
# or a common dir (read from `.git`, no git call) equal to or below the folder's project's (a linked worktree, a
# submodule). A repository nested below the project with its own `.git` folder is another project. Hooks say nothing.
# A cwd outside git is another project only as a probe folder (#1221, #1812): it holds a `.superlite` folder that is
# neither the folder nor the superlite home, the launch folder (CLAUDE_PROJECT_DIR, else SUPERLITE_PROJECT_DIR) is
# known and the cwd is not it; the hooks then ignore the variable and the binding as state.py does.
# superlite_state: reads $input (the raw hook JSON); sets SL_SD (the .superlite folder), SL_PROJ (the project its
# paths are judged against: the folder's parent, or the launch directory for a session's private folder under
# sessions/) and SL_ENV (SUPERLITE_STATE_DIR, absolute, while honoured, else empty); returns 1 when the launch folder
# belongs to another session. Bash builtins only: no process is spawned, except `cd -P` subshells that resolve
# symlinks when no logical path match shows the same project.

# _sl_line FILE: first line of FILE, CR dropped, into SL_LINE (empty when unreadable).
_sl_line() {
  SL_LINE=""
  [ -f "$1" ] || return 0
  IFS= read -r SL_LINE < "$1" || true
  SL_LINE="${SL_LINE%$'\r'}"
}

# _sl_trim VAR: forward slashes, no trailing slash.
_sl_trim() {
  local v="${!1}"
  v="${v//\\//}"
  while [[ $v == */ && $v != / ]]; do v="${v%/}"; done
  printf -v "$1" '%s' "$v"
}

# _sl_launch: the launch directory into SL_LAUNCH.
_sl_launch() {
  local re
  SL_LAUNCH="${CLAUDE_PROJECT_DIR:-}"
  if [ -z "$SL_LAUNCH" ]; then
    re='"cwd"[[:space:]]*:[[:space:]]*"(([^"\\]|\\.)*)"'
    [[ $input =~ $re ]] && SL_LAUNCH="${BASH_REMATCH[1]//\\\\//}"
  fi
  [ -n "$SL_LAUNCH" ] || SL_LAUNCH="$PWD"
  _sl_trim SL_LAUNCH
}

# _sl_cwd: the call's folder into SL_CWD: the input's cwd, else CLAUDE_PROJECT_DIR, else $PWD.
_sl_cwd() {
  local re
  SL_CWD=""
  re='"cwd"[[:space:]]*:[[:space:]]*"(([^"\\]|\\.)*)"'
  [[ $input =~ $re ]] && SL_CWD="${BASH_REMATCH[1]//\\\\//}"
  [ -n "$SL_CWD" ] || SL_CWD="${CLAUDE_PROJECT_DIR:-$PWD}"
  _sl_trim SL_CWD
}

# _sl_norm VAR: an absolute path with `//`, `.` and `..` collapsed by string operations (symlinks kept).
_sl_norm() {
  local _p="${!1}/" _pre="" _seg _out=""
  case "$_p" in [A-Za-z]:/*) _pre="${_p:0:2}"; _p="${_p:2}" ;; esac
  while [ -n "$_p" ]; do
    _seg="${_p%%/*}"; _p="${_p#*/}"
    case "$_seg" in
      ""|.) ;;
      ..) _out="${_out%/*}" ;;
      *) _out="$_out/$_seg" ;;
    esac
  done
  printf -v "$1" '%s' "$_pre${_out:-/}"
}

# _sl_top P: the nearest folder holding `.git` at or above P (above P's parent when P is no folder) into SL_TOP, else
# empty (state.git_root).
_sl_top() {
  local d="$1"
  SL_TOP=""
  [ -d "$d" ] || d="${d%/*}"
  while :; do
    [ -e "$d/.git" ] && { SL_TOP="${d:-/}"; return 0; }
    [ -n "$d" ] && [ "${d%/*}" != "$d" ] || return 0
    d="${d%/*}"
  done
}

# _sl_common TOP: the git common dir of the checkout at TOP into SL_COMMON, read from `.git` as state.common_dir does
# (not resolved, `..` kept); empty when `.git` is neither a folder nor a `gitdir:` file. SL_GITDIR gets the checkout's own
# git dir (`.git` or the `gitdir:` target), empty in the same cases.
_sl_common() {
  local top="${1%/}" gd c up
  SL_COMMON=""; SL_GITDIR=""
  if [ -d "$top/.git" ]; then SL_COMMON="$top/.git"; SL_GITDIR="$top/.git"; return 0; fi
  _sl_line "$top/.git"
  case "$SL_LINE" in gitdir:*) ;; *) return 0 ;; esac
  gd="${SL_LINE#gitdir:}"
  gd="${gd#"${gd%%[![:space:]]*}"}"; gd="${gd%"${gd##*[![:space:]]}"}"
  _sl_trim gd
  case "$gd" in /*|[A-Za-z]:/*) ;; *) gd="$top/$gd" ;; esac
  SL_GITDIR="$gd"
  if [ -f "$gd/commondir" ]; then
    _sl_line "$gd/commondir"; c="$SL_LINE"
    c="${c%"${c##*[![:space:]]}"}"
    _sl_trim c
    case "$c" in /*|[A-Za-z]:/*) SL_COMMON="$c" ;; *) SL_COMMON="$gd/$c" ;; esac
  else   # a submodule, or a tree git has not written in full
    up="${gd%/*}"
    if [ "${up##*/}" = worktrees ]; then SL_COMMON="${up%/*}"; else SL_COMMON="$gd"; fi
  fi
}

# _sl_real P: P with symlinks resolved into SL_REAL: the nearest existing folder's physical path plus the rest (empty
# for an empty P or an unreadable folder). Spawns one subshell, so only the slow path calls it.
_sl_real() {
  local d="$1" rest=""
  SL_REAL=""
  [ -n "$d" ] || return 0
  while [ -n "$d" ] && [ ! -d "$d" ] && [ "${d%/*}" != "$d" ]; do rest="/${d##*/}$rest"; d="${d%/*}"; done
  d="$(cd -P -- "${d:-/}" 2>/dev/null && pwd)" || return 0
  SL_REAL="${d%/}$rest"
  _sl_norm SL_REAL
}

# _sl_same TOP PROJ REPOS MINE THEIRS: 0 when the paths show one project: TOP is PROJ or a direct child of REPOS, or
# the common dir MINE is THEIRS or below it. Letter case is ignored when TOP or the cwd (SL_CWD: Git Bash resolves to
# /c/...) is a drive-letter path, as state.py's WindowsPath does.
_sl_same() {
  local rc=1 nc=""
  case "$1" in [A-Za-z]:/*) nc=1 ;; esac
  case "${SL_CWD:-}" in [A-Za-z]:/*) nc=1 ;; esac
  if [ -n "$nc" ]; then
    if shopt -q nocasematch; then nc=""; else shopt -s nocasematch; fi   # nc stays set only when restored below
  fi
  if [[ $1 == "$2" || ${1%/*} == "$3" ]]; then
    rc=0
  elif [ -n "$4" ] && [ -n "$5" ]; then
    case "$4" in "$5"|"${5%/}"/*) rc=0 ;; esac
  fi
  [ -z "$nc" ] || shopt -u nocasematch
  return "$rc"
}

# _sl_eq A B: 0 when the strings A and B are equal; letter case is ignored when either is a drive-letter path.
_sl_eq() {
  local rc=1 nc=""
  case "$1" in [A-Za-z]:/*) nc=1 ;; esac
  case "$2" in [A-Za-z]:/*) nc=1 ;; esac
  if [ -n "$nc" ]; then
    if shopt -q nocasematch; then nc=""; else shopt -s nocasematch; fi   # nc stays set only when restored below
  fi
  [[ $1 == "$2" ]] && rc=0
  [ -z "$nc" ] || shopt -u nocasematch
  return "$rc"
}

# _sl_links P Q: 0 when a folder of P below the part P shares with Q is a symlink (one file test per folder).
_sl_links() {
  local p="$1"
  while :; do
    case "$2/" in "$p"/*) return 1 ;; esac
    [ -L "$p" ] && return 0
    [ "${p%/*}" != "$p" ] || return 1
    p="${p%/*}"
  done
}

# _sl_apart A B: 0 when the normalized absolute paths A and B differ, logical and resolved. Two paths that differ
# logically differ resolved too unless a symlink lies in their unshared parts; only then `cd -P` subshells resolve them.
_sl_apart() {
  local ra
  ! _sl_eq "$1" "$2" || return 1
  _sl_links "$1" "$2" || _sl_links "$2" "$1" || return 0
  _sl_real "$1"; ra="$SL_REAL"
  _sl_real "$2"
  ! _sl_eq "$ra" "$SL_REAL"
}

# _sl_skills: the plugin's skills folder (this file's folder's parent, then skills) into SL_SKILLS, normalized.
_sl_skills() {
  local self="${BASH_SOURCE[0]//\\//}"
  case "$self" in /*|[A-Za-z]:/*) ;; *) self="${PWD//\\//}/$self" ;; esac
  SL_SKILLS="${self%/*}/../skills"; _sl_norm SL_SKILLS
}

# _sl_anylink P: 0 when P or a folder above it is a symlink (one file test per folder).
_sl_anylink() {
  local p="$1"
  while [ -n "$p" ]; do
    [ -L "$p" ] && return 0
    [ "${p%/*}" != "$p" ] || return 1
    p="${p%/*}"
  done
  return 1
}

# _sl_in_plugin DIR: 0 when the `.superlite` folder of the normalized absolute folder DIR lies in the plugin's skills
# folder (state.in_plugin: DIR is skills or below it), logical, then resolved. The `cd -P` subshells run only when a
# symlink lies on DIR's or the skills folder's path; a symlink as the `.superlite` itself is not followed.
_sl_in_plugin() {
  local rp
  _sl_skills
  case "$1" in "$SL_SKILLS"|"$SL_SKILLS"/*) return 0 ;; esac
  _sl_anylink "$1" || _sl_anylink "$SL_SKILLS" || return 1
  _sl_real "$1"; rp="$SL_REAL"
  _sl_real "$SL_SKILLS"
  [ -n "$rp" ] && [ -n "$SL_REAL" ] || return 1
  case "$rp" in "$SL_REAL"|"$SL_REAL"/*) return 0 ;; esac
  return 1
}

# _sl_session_project: SL_SESSP := the session's launch folder as state.session_project: $CLAUDE_PROJECT_DIR, else
# $SUPERLITE_PROJECT_DIR (the first absolute one whose `.superlite` lies outside the plugin's skills), else empty (returns 1).
_sl_session_project() {
  local v
  SL_SESSP=""
  for v in "${CLAUDE_PROJECT_DIR:-}" "${SUPERLITE_PROJECT_DIR:-}"; do
    v="${v//\\//}"
    case "$v" in /*|[A-Za-z]:/*) ;; *) continue ;; esac
    _sl_trim v; _sl_norm v
    ! _sl_in_plugin "$v" || continue
    SL_SESSP="$v"; return 0
  done
  return 1
}

# _sl_probe CWD SD HOME: 0 when CWD (outside git) is a probe folder (state.foreign_project): CWD/.superlite is a folder,
# neither SD nor HOME, and the launch folder (_sl_session_project) is known and is not CWD. Logical paths first, then
# resolved ones.
_sl_probe() {
  local own="$1/.superlite"
  [ -d "$own" ] || return 1
  _sl_session_project || return 1
  _sl_apart "$1" "$SL_SESSP" && _sl_apart "$own" "$2" && _sl_apart "$own" "$3"
}

# _sl_foreign SD: SL_FOREIGN := the cwd's checkout top when it is another project than the state folder SD
# (state.foreign_project), else empty. Reads $input and $sessions. Logical paths first, then resolved ones.
_sl_foreign() {
  local sd="$1" base="$sessions" cwd top proj mine theirs lmine ltheirs rsd rbase rtop rproj rrepos
  SL_FOREIGN=""
  _sl_cwd; cwd="$SL_CWD"
  case "$cwd" in /*|[A-Za-z]:/*) ;; *) return 0 ;; esac
  _sl_norm cwd
  [ -d "$cwd" ] || return 0
  _sl_trim sd; _sl_norm sd; _sl_norm base
  case "$sd" in "$base"|"$base"/*) return 0 ;; esac   # a private folder
  _sl_top "$cwd"; top="$SL_TOP"
  if [ -z "$top" ]; then   # outside git: a probe folder with its own .superlite, away from the launch folder (#1812)
    _sl_probe "$cwd" "$sd" "${base%/*}" && SL_FOREIGN="$cwd"
    return 0
  fi
  _sl_top "$sd"; proj="$SL_TOP"
  [ -n "$proj" ] || return 0
  [ "$top" != "$proj" ] || return 0
  _sl_common "$top"; mine="$SL_COMMON"; lmine="$mine"
  _sl_common "$proj"; theirs="$SL_COMMON"; ltheirs="$theirs"
  [ -z "$lmine" ] || _sl_norm lmine
  [ -z "$ltheirs" ] || _sl_norm ltheirs
  ! _sl_same "$top" "$proj" "${sd%/}/repos" "$lmine" "$ltheirs" || return 0
  # slow path: resolve; the common dirs come unnormalized, as `cd -P` takes their `..` physically
  _sl_real "$sd"; rsd="$SL_REAL"
  _sl_real "$base"; rbase="$SL_REAL"
  case "$rsd" in "$rbase"|"$rbase"/*) return 0 ;; esac
  _sl_real "$top"; rtop="$SL_REAL"
  _sl_real "$proj"; rproj="$SL_REAL"
  _sl_real "$sd/repos"; rrepos="$SL_REAL"
  _sl_real "$mine"; mine="$SL_REAL"
  _sl_real "$theirs"; theirs="$SL_REAL"
  ! _sl_same "$rtop" "$rproj" "$rrepos" "$mine" "$theirs" || return 0
  SL_FOREIGN="$top"
}

# _sl_worktree_run: SL_SD := <linked worktree above the cwd>/.superlite when it holds a run marker, else SL_SD stays
# empty. The cwd is _sl_cwd's. Builtins only; one file test per ancestor and three on a worktree.
_sl_worktree_run() {
  local d m
  _sl_cwd
  d="$SL_CWD"
  case "$d" in /*) ;; *) return 0 ;; esac   # a relative cwd names no ancestor chain
  while :; do
    if [ -e "$d/.git" ]; then
      [ -f "$d/.git" ] || return 0   # a main checkout keeps `.git` as a folder
      for m in stable.json prime.md pool.json; do
        [ -f "$d/.superlite/$m" ] && { SL_SD="$d/.superlite"; return 0; }
      done
      return 0
    fi
    [ -n "$d" ] && [ "$d" != / ] || return 0
    [ "${d%/*}" != "$d" ] || return 0   # no `/` left to strip
    d="${d%/*}"
  done
}

superlite_state() {
  local re sid="" o a b nc live="" rej="" sessions="${SUPERLITE_HOME:-$HOME/.superlite}/sessions"
  SL_SD=""; SL_PROJ=""; SL_ENV=""
  _sl_trim sessions
  if [ -n "${SUPERLITE_STATE_DIR:-}" ]; then
    SL_ENV="$SUPERLITE_STATE_DIR"
    _sl_trim SL_ENV
    case "$SL_ENV" in /*|[A-Za-z]:/*) ;; *) SL_ENV="$PWD/$SL_ENV" ;; esac
    _sl_foreign "$SL_ENV"
    [ -z "$SL_FOREIGN" ] || { SL_ENV=""; rej=1; }   # inherited into another project: counts as unset
  fi
  if [ -n "$SL_ENV" ]; then
    SL_SD="$SL_ENV"
  else
    re='"session_id"[[:space:]]*:[[:space:]]*"([A-Za-z0-9_-]{1,128})"'
    [[ $input =~ $re ]] && sid="${BASH_REMATCH[1]}"
    _sl_worktree_run
    if [ -z "$SL_SD" ] && [ -n "$sid" ]; then
      _sl_line "$sessions/$sid"
      if [ -n "$SL_LINE" ] && [ -d "$SL_LINE" ]; then
        SL_SD="$SL_LINE"
        _sl_line "$SL_SD/session"
        [ -z "$SL_LINE" ] || [ "$SL_LINE" = "$sid" ] || SL_SD=""   # taken over by another session
        if [ -n "$SL_SD" ]; then
          _sl_foreign "$SL_SD"
          [ -z "$SL_FOREIGN" ] || { SL_SD=""; rej=1; }   # bound into another project
        fi
      fi
    fi
    if [ -z "$SL_SD" ]; then
      _sl_launch
      SL_PROJ="$SL_LAUNCH"
      if [ -n "$rej" ]; then   # after a rejection the cwd's folder, as state.resolve(), outside the plugin's skills (#1812)
        _sl_cwd
        case "$SL_CWD" in
          /*|[A-Za-z]:/*)
            _sl_norm SL_CWD
            if ! _sl_in_plugin "$SL_CWD"; then SL_PROJ="$SL_CWD"
            elif _sl_session_project; then SL_PROJ="$SL_SESSP"   # state._outside_plugin: the session's launch folder
            fi ;;
          *) SL_PROJ="$SL_CWD" ;;
        esac
      fi
      SL_SD="$SL_PROJ/.superlite"
      _sl_line "$SL_SD/session"; o="$SL_LINE"
      if [ -n "$sid" ] && [ -n "$o" ] && [ "$o" != "$sid" ] && [[ $o =~ ^[A-Za-z0-9_-]{1,128}$ ]]; then
        _sl_line "$sessions/$o"; a="$SL_LINE"; _sl_trim a; b="$SL_SD"
        case "$a" in /*|[A-Za-z]:/*) _sl_norm a; _sl_norm b; nc=""   # a live owner's binding names this folder, letter case ignored
          shopt -q nocasematch || { shopt -s nocasematch; nc=1; }
          [[ $a == "$b" ]] && live=1
          [ -z "$nc" ] || shopt -u nocasematch ;;
        esac
        if [ -n "$live" ]; then SL_SD=""; SL_PROJ=""; return 1; fi   # another live session's folder
      fi
      return 0
    fi
  fi
  _sl_trim SL_SD
  case "$SL_SD" in
    "$sessions"/*) _sl_launch; SL_PROJ="$SL_LAUNCH" ;;   # a private folder: judge paths against the launch directory
    *) SL_PROJ="${SL_SD%/*}"; [ -n "$SL_PROJ" ] || SL_PROJ=/ ;;
  esac
  return 0
}

# _sl_exclude PROJ: keep PROJ/.superlite out of `git status` by listing it in the repo's info/exclude (idempotent; silent
# on any failure, e.g. not a git repo). Spawns one git process, so call it only when the folder is first created.
_sl_exclude() {
  local x line
  x="$(cd "$1" 2>/dev/null && git rev-parse --git-path info/exclude 2>/dev/null)" || return 0
  [ -n "$x" ] || return 0
  case "$x" in /*|[A-Za-z]:*) ;; *) x="$1/$x" ;; esac
  if [ -f "$x" ]; then
    while IFS= read -r line || [ -n "$line" ]; do
      line="${line%$'\r'}"
      [ "$line" = ".superlite" ] || [ "$line" = ".superlite/" ] && return 0
    done < "$x" 2>/dev/null
  fi
  mkdir -p "${x%/*}" 2>/dev/null || return 0
  printf '.superlite/\n' >> "$x" 2>/dev/null
  return 0
}

# superlite_has_run: 0 when $SL_SD holds a run's own file (an orchestrator choice, a backlog, a plan's markers or an
# inline flow); a folder that only keeps test summaries or incidents is not a run. Call after superlite_state. Builtins only.
superlite_has_run() {
  local m
  [ -n "${SL_SD:-}" ] && [ -d "$SL_SD" ] || return 1
  for m in orchestrator.json backlog.json stable.json prime.md pool.json inline-flow.json; do
    [ -f "$SL_SD/$m" ] && return 0
  done
  return 1
}

# superlite_tools: SL_ROOT (the plugin root, forward slashes: $CLAUDE_PLUGIN_ROOT, else the folder above this file's
# hooks/) and SL_PY (the Python a hook runs a script with: $SUPERLITE_PYTHON, else python, else python3).
superlite_tools() {
  local self
  SL_ROOT="${CLAUDE_PLUGIN_ROOT:-}"
  if [ -z "$SL_ROOT" ]; then
    self="${BASH_SOURCE[0]//\\//}"
    case "$self" in /*|?:/*) ;; *) self="${PWD//\\//}/$self" ;; esac
    SL_ROOT="${self%/hooks/*}"
  fi
  SL_ROOT="${SL_ROOT//\\//}"
  SL_PY="${SUPERLITE_PYTHON:-}"
  if [ -z "$SL_PY" ]; then
    if command -v python >/dev/null 2>&1; then SL_PY=python; else SL_PY=python3; fi
  fi
}

# Harness profile (T3 Code identity). The word is one of fleet-lead, fleet-worker, t3, t3-child, t3-unknown, claude-code.
# Cache: ${SUPERLITE_HOME:-$HOME/.superlite}/harness/<key>, key = $T3CODE_THREAD_ID with every byte outside
# [A-Za-z0-9_-] turned into `_`, cut to 200 characters; the file holds one word and a newline. Sourcing defines functions only.

# superlite_harness_file: SL_HARNESS_FILE := the cache file of this T3 thread (empty when T3CODE_THREAD_ID is empty).
# Builtins only.
superlite_harness_file() {
  local LC_ALL=C key="${T3CODE_THREAD_ID:-}"
  SL_HARNESS_FILE=""
  [ -n "$key" ] || return 0
  key="${key//[^A-Za-z0-9_-]/_}"
  SL_HARNESS_FILE="${SUPERLITE_HOME:-$HOME/.superlite}/harness/${key:0:200}"
  return 0
}

# superlite_harness: SL_HARNESS := the profile word. First match wins: fleet env, SUPERLITE_HARNESS, a non-T3 entrypoint,
# then the cache's first line (t3 or t3-child, else t3-unknown). Builtins only: no process, no probe.
# O(1): one file read, under T3 only.
superlite_harness() {
  local w
  SL_HARNESS=claude-code
  if [ -n "${SUPERLITE_FLEET_WORKER:-}" ]; then
    if [ "${SUPERLITE_FLEET_ROLE:-}" = lead ]; then SL_HARNESS=fleet-lead; else SL_HARNESS=fleet-worker; fi
    return 0
  fi
  case "${SUPERLITE_HARNESS:-}" in
    "") ;;
    t3|t3-child|t3-unknown) SL_HARNESS="$SUPERLITE_HARNESS"; return 0 ;;
    *) return 0 ;;
  esac
  [ "${CLAUDE_CODE_ENTRYPOINT:-}" = t3-code ] || return 0
  SL_HARNESS=t3-unknown
  superlite_harness_file
  [ -n "$SL_HARNESS_FILE" ] && [ -f "$SL_HARNESS_FILE" ] || return 0
  w=""
  IFS= read -r w < "$SL_HARNESS_FILE" 2>/dev/null || true
  w="${w%$'\r'}"
  case "$w" in t3|t3-child) SL_HARNESS="$w" ;; esac
  return 0
}

# superlite_t3_probe: ask T3 who this thread is and set SL_T3_WORD (t3, t3-child or t3-unknown) and SL_T3_TITLE (the
# thread's title, empty when unknown); writes no cache. `t3 thread show <id> --json --messages 0` runs under a 2 s perl
# alarm with stdout in a temp file (no pipe, so a child that outlives the alarm cannot hold us), exit status ignored. A
# `relationshipToParent` of "subagent" is t3-child, any other answer with a threadId is t3, no usable answer is
# t3-unknown. The binary is $SUPERLITE_T3_BIN, then $T3CODE_CLI_PATH, then t3. Spawns mktemp, perl and rm.
superlite_t3_probe() {  # O(1)
  local out="" tmp re  # O(1)
  SL_T3_WORD=t3-unknown; SL_T3_TITLE=""  # O(1)
  tmp="$(mktemp "${TMPDIR:-/tmp}/sl-t3-probe.XXXXXX" 2>/dev/null)" || return 0  # O(1)
  perl -e 'alarm 2; exec @ARGV' "${SUPERLITE_T3_BIN:-${T3CODE_CLI_PATH:-t3}}" thread show "${T3CODE_THREAD_ID:-}" --json --messages 0 \
    2>/dev/null >"$tmp" || true  # O(1)
  IFS= read -r -d '' out < "$tmp" 2>/dev/null || true  # O(n)
  rm -f "$tmp" 2>/dev/null || true  # O(1)
  re='"relationshipToParent"[[:space:]]*:[[:space:]]*"subagent"'  # O(1)
  if [[ $out =~ $re ]]; then  # O(n)
    SL_T3_WORD=t3-child  # O(1)
  else  # O(1)
    re='"threadId"[[:space:]]*:[[:space:]]*"'  # O(1)
    [[ $out =~ $re ]] && SL_T3_WORD=t3  # O(n)
  fi  # O(1)
  re='"title"[[:space:]]*:[[:space:]]*"(([^"\\]|\\.)*)"'  # O(1)
  [[ $out =~ $re ]] && SL_T3_TITLE="${BASH_REMATCH[1]}"  # O(n)
  return 0  # O(1)
}

# superlite_harness_write WORD: write WORD to this thread's cache file atomically (<file>.$$, then rename); a failed
# write leaves the old file. Needs T3CODE_THREAD_ID. Spawns mkdir, mv.
superlite_harness_write() {  # O(1)
  local tmp  # O(1)
  superlite_harness_file  # O(1)
  [ -n "$SL_HARNESS_FILE" ] || return 0  # O(1)
  tmp="$SL_HARNESS_FILE.$$"  # O(1)
  mkdir -p "${SL_HARNESS_FILE%/*}" 2>/dev/null || true  # O(1)
  if { printf '%s\n' "$1" > "$tmp"; } 2>/dev/null; then  # O(1)
    mv -f "$tmp" "$SL_HARNESS_FILE" 2>/dev/null || rm -f "$tmp" 2>/dev/null || true  # O(1)
  else  # O(1)
    rm -f "$tmp" 2>/dev/null || true  # O(1)
  fi  # O(1)
  return 0  # O(1)
}

# superlite_harness_check: like superlite_harness, but first asks T3 who this thread is when the cache does not say
# t3 or t3-child yet (superlite_t3_probe), then caches the answer (superlite_harness_write), t3-unknown included.
superlite_harness_check() {  # O(1)
  local w=""  # O(1)
  if [ "${CLAUDE_CODE_ENTRYPOINT:-}" = t3-code ] && [ -z "${SUPERLITE_HARNESS:-}" ] \
     && [ -z "${SUPERLITE_FLEET_WORKER:-}" ]; then  # O(1)
    superlite_harness_file  # O(1)
    if [ -n "$SL_HARNESS_FILE" ]; then  # O(1)
      if [ -f "$SL_HARNESS_FILE" ]; then  # O(1)
        IFS= read -r w < "$SL_HARNESS_FILE" 2>/dev/null || true  # O(1)
        w="${w%$'\r'}"  # O(1)
      fi  # O(1)
      case "$w" in  # O(1)
        t3|t3-child) ;;  # O(1)
        *) superlite_t3_probe; superlite_harness_write "$SL_T3_WORD" ;;  # O(1)
      esac  # O(1)
    fi  # O(1)
  fi  # O(1)
  superlite_harness  # O(1)
  return 0  # O(1)
}
