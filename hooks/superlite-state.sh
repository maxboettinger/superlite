# Sourced by session-start, t3-claude-launch, telemetry.sh and dispatch (not a hook itself): superlite_state picks the
# session's .superlite folder in the order of src/superlite/core/state.py (and superlite.hooks.state); the harness
# functions cache the T3 profile; find_py finds the Python 3.10+ that runs the hook checks. Bash builtins only.
_sl_line() {
  SL_LINE=""
  [ -f "$1" ] || return 0
  IFS= read -r SL_LINE < "$1" || true
  SL_LINE="${SL_LINE%$'\r'}"
}
_sl_trim() {
  local v="${!1}"
  v="${v//\\//}"
  while [[ $v == */ && $v != / ]]; do v="${v%/}"; done
  printf -v "$1" '%s' "$v"
}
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
_sl_cwd() {
  local re
  SL_CWD=""
  re='"cwd"[[:space:]]*:[[:space:]]*"(([^"\\]|\\.)*)"'
  [[ $input =~ $re ]] && SL_CWD="${BASH_REMATCH[1]//\\\\//}"
  [ -n "$SL_CWD" ] || SL_CWD="${CLAUDE_PROJECT_DIR:-$PWD}"
  _sl_trim SL_CWD
}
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
_sl_real() {
  local d="$1" rest=""
  SL_REAL=""
  [ -n "$d" ] || return 0
  while [ -n "$d" ] && [ ! -d "$d" ] && [ "${d%/*}" != "$d" ]; do rest="/${d##*/}$rest"; d="${d%/*}"; done
  d="$(cd -P -- "${d:-/}" 2>/dev/null && pwd)" || return 0
  SL_REAL="${d%/}$rest"
  _sl_norm SL_REAL
}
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
  [ -n "$top" ] || return 0
  _sl_top "$sd"; proj="$SL_TOP"
  [ -n "$proj" ] || return 0
  [ "$top" != "$proj" ] || return 0
  _sl_common "$top"; mine="$SL_COMMON"; lmine="$mine"
  _sl_common "$proj"; theirs="$SL_COMMON"; ltheirs="$theirs"
  [ -z "$lmine" ] || _sl_norm lmine
  [ -z "$ltheirs" ] || _sl_norm ltheirs
  ! _sl_same "$top" "$proj" "${sd%/}/repos" "$lmine" "$ltheirs" || return 0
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
  local re sid="" o a b sessions="${SUPERLITE_HOME:-$HOME/.superlite}/sessions"
  SL_SD=""; SL_PROJ=""; SL_ENV=""
  _sl_trim sessions
  if [ -n "${SUPERLITE_STATE_DIR:-}" ]; then
    SL_ENV="$SUPERLITE_STATE_DIR"
    _sl_trim SL_ENV
    case "$SL_ENV" in /*|[A-Za-z]:/*) ;; *) SL_ENV="$PWD/$SL_ENV" ;; esac
    _sl_foreign "$SL_ENV"
    [ -z "$SL_FOREIGN" ] || SL_ENV=""   # inherited into another project: counts as unset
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
          [ -z "$SL_FOREIGN" ] || SL_SD=""   # bound into another project
        fi
      fi
    fi
    if [ -z "$SL_SD" ]; then
      _sl_launch
      SL_PROJ="$SL_LAUNCH"
      SL_SD="$SL_PROJ/.superlite"
      _sl_line "$SL_SD/session"; o="$SL_LINE"
      if [ -n "$sid" ] && [ -n "$o" ] && [ "$o" != "$sid" ] && [[ $o =~ ^[A-Za-z0-9_-]{1,128}$ ]]; then
        _sl_line "$sessions/$o"; a="$SL_LINE"; _sl_trim a; b="$SL_SD"
        al="$(printf '%s' "$a" | LC_ALL=C tr '[:upper:]' '[:lower:]')"; bl="$(printf '%s' "$b" | LC_ALL=C tr '[:upper:]' '[:lower:]')"
        if [ "$al" = "$bl" ]; then SL_SD=""; SL_PROJ=""; return 1; fi   # another live session's folder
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
superlite_has_run() {
  local m
  [ -n "${SL_SD:-}" ] && [ -d "$SL_SD" ] || return 1
  for m in orchestrator.json backlog.json stable.json prime.md pool.json inline-flow.json; do
    [ -f "$SL_SD/$m" ] && return 0
  done
  return 1
}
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
superlite_harness_file() {
  local LC_ALL=C key="${T3CODE_THREAD_ID:-}"
  SL_HARNESS_FILE=""
  [ -n "$key" ] || return 0
  key="${key//[^A-Za-z0-9_-]/_}"
  SL_HARNESS_FILE="${SUPERLITE_HOME:-$HOME/.superlite}/harness/${key:0:200}"
  return 0
}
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
superlite_t3_probe() {
  local out="" tmp re
  SL_T3_WORD=t3-unknown; SL_T3_TITLE=""
  tmp="$(mktemp "${TMPDIR:-/tmp}/sl-t3-probe.XXXXXX" 2>/dev/null)" || return 0
  perl -e 'alarm 2; exec @ARGV' "${SUPERLITE_T3_BIN:-${T3CODE_CLI_PATH:-t3}}" thread show "${T3CODE_THREAD_ID:-}" --json --messages 0 \
    2>/dev/null >"$tmp" || true
  IFS= read -r -d '' out < "$tmp" 2>/dev/null || true
  rm -f "$tmp" 2>/dev/null || true
  re='"relationshipToParent"[[:space:]]*:[[:space:]]*"subagent"'
  if [[ $out =~ $re ]]; then
    SL_T3_WORD=t3-child
  else
    re='"threadId"[[:space:]]*:[[:space:]]*"'
    [[ $out =~ $re ]] && SL_T3_WORD=t3
  fi
  re='"title"[[:space:]]*:[[:space:]]*"(([^"\\]|\\.)*)"'
  [[ $out =~ $re ]] && SL_T3_TITLE="${BASH_REMATCH[1]}"
  return 0
}
superlite_harness_write() {
  local tmp
  superlite_harness_file
  [ -n "$SL_HARNESS_FILE" ] || return 0
  tmp="$SL_HARNESS_FILE.$$"
  mkdir -p "${SL_HARNESS_FILE%/*}" 2>/dev/null || true
  if { printf '%s\n' "$1" > "$tmp"; } 2>/dev/null; then
    mv -f "$tmp" "$SL_HARNESS_FILE" 2>/dev/null || rm -f "$tmp" 2>/dev/null || true
  else
    rm -f "$tmp" 2>/dev/null || true
  fi
  return 0
}
superlite_harness_check() {
  local w=""
  if [ "${CLAUDE_CODE_ENTRYPOINT:-}" = t3-code ] && [ -z "${SUPERLITE_HARNESS:-}" ] \
     && [ -z "${SUPERLITE_FLEET_WORKER:-}" ]; then
    superlite_harness_file
    if [ -n "$SL_HARNESS_FILE" ]; then
      if [ -f "$SL_HARNESS_FILE" ]; then
        IFS= read -r w < "$SL_HARNESS_FILE" 2>/dev/null || true
        w="${w%$'\r'}"
      fi
      case "$w" in
        t3|t3-child) ;;
        *) superlite_t3_probe; superlite_harness_write "$SL_T3_WORD" ;;
      esac
    fi
  fi
  superlite_harness
  return 0
}
find_py() {   # [nocache]: into PY: $SUPERLITE_PYTHON, else the cached interpreter while it is the one PATH finds, else the first 3.10+ probe (cached)
  local cache_dir="${SUPERLITE_CACHE_DIR:-${XDG_CACHE_HOME:-$HOME/.cache}/superlite}" cache cached="" key exe cand line n nl=$'\n' tab=$'\t'
  local -a c
  cache="$cache_dir/python"; key="${PATH}|${PWD}|${VIRTUAL_ENV:-}"; PY=()
  if [ -n "${SUPERLITE_PYTHON:-}" ]; then
    if [ -f "$SUPERLITE_PYTHON" ]; then PY=("$SUPERLITE_PYTHON"); else read -r -a PY <<< "$SUPERLITE_PYTHON"; fi
    { [ -x "${PY[0]:-}" ] || command -v "${PY[0]:-}" >/dev/null 2>&1; } && return 0
    PY=()
  fi
  if [ "${1:-}" != nocache ] && [ -f "$cache" ]; then
    while IFS= read -r line || [ -n "$line" ]; do
      [[ $line == *"$tab"* ]] && [ "${line%"$tab"*}" = "$key" ] && { cached="${line##*"$tab"}"; break; }
    done < "$cache" 2>/dev/null
    if [ -n "$cached" ] && [ -x "$cached" ]; then
      for cand in python3 python; do
        exe="$(command -v "$cand" 2>/dev/null)" && [ -n "$exe" ] && [ "$cached" -ef "$exe" ] && { PY=("$cached"); return 0; }
      done
    fi
  fi
  for cand in python3 python "py -3" "uv run --no-project python"; do
    read -r -a c <<< "$cand"
    command -v "${c[0]}" >/dev/null 2>&1 || continue
    exe="$("${c[@]}" -c 'import sys; sys.exit(1) if sys.version_info < (3, 10) else print(sys.executable.replace("\\", "/"))' 2>/dev/null)" || continue
    [ -n "$exe" ] || continue
    [ -x "$exe" ] || { PY=("${c[@]}"); return 0; }
    if [[ $exe != *"$tab"* && $exe != *"$nl"* && $key != *"$nl"* ]] && mkdir -p "$cache_dir" 2>/dev/null; then
      { printf '%s\t%s\n' "$key" "$exe"; n=1
        if [ -f "$cache" ]; then while IFS= read -r line || [ -n "$line" ]; do
          [[ $line == *"$tab"* ]] && [ "${line%"$tab"*}" != "$key" ] || continue
          [ "$n" -lt 32 ] || break
          printf '%s\n' "$line"; n=$((n + 1))
        done < "$cache"; fi
      } > "$cache.$$" 2>/dev/null && mv -f "$cache.$$" "$cache" 2>/dev/null || rm -f "$cache.$$" 2>/dev/null
    fi
    PY=("$exe"); return 0
  done
  return 1
}
