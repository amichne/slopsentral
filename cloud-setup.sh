#!/usr/bin/env bash
# Install Slopsentral plugins in a cloud agent environment before the agent starts.
#
# Run it from the environment's setup script. A Claude Code setup script holds
# at most 100 lines, so download this file and run it (docs/cli-install.md):
#   f=$(mktemp)
#   if curl -fsSL https://raw.githubusercontent.com/amichne/slopsentral/main/cloud-setup.sh -o "$f"; then
#     SLOPSENTRAL_HOSTS=claude SLOPSENTRAL_PLUGINS=software-engineering bash "$f"
#   fi
# It also runs from a shell: bash cloud-setup.sh
#
# Settings. Claude Code sets environment variables only after the setup script,
# so put the settings on the command line that runs this file. Codex passes
# environment variables to setup, so SLOPSENTRAL_HOSTS=codex can come from there.
#   SLOPSENTRAL_HOSTS    "auto" or a list of: claude codex. auto selects each host
#                        whose CLI is already on PATH.
#   SLOPSENTRAL_PLUGINS  "all" or a list of plugin names.
#   SLOPSENTRAL_CLOUD_STRICT  1 exits nonzero when a step fails. Leave it 0 in a
#                        setup field: a nonzero exit stops the session from starting.
SLOPSENTRAL_HOSTS="${SLOPSENTRAL_HOSTS:-auto}"
SLOPSENTRAL_PLUGINS="${SLOPSENTRAL_PLUGINS:-all}"
SLOPSENTRAL_CLOUD_STRICT="${SLOPSENTRAL_CLOUD_STRICT:-0}"

# The setup script runs before the agent boots, so plugins installed here are on
# disk when the host enumerates them. The environment snapshot keeps them for
# later sessions until the snapshot is rebuilt.
set -u

UV_VERSION=0.12.9
RELEASE=https://github.com/amichne/slopsentral/releases/latest/download
CODEX_PACKAGE=@openai/codex
HOME="${HOME:?MISSING_ENV: HOME must name the user home directory}"
DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
UV_DIR="$DATA_HOME/slopsentral/cloud/uv"
PATH="$UV_DIR:$HOME/.local/bin:$PATH"
export PATH

failures=0
passed=""
failed=""

say() { printf 'slopsentral cloud setup: %s\n' "$*"; }
pass() { passed="$passed $1"; say "✓ $1"; }
fail() { failures=$((failures + 1)); failed="$failed $1"; say "✗ $1: $2"; }

fetch() {
  curl --fail --silent --show-error --location --proto '=https' --proto-redir '=https' \
    --retry 2 --retry-max-time 30 --max-time 120 "$1" -o "$2"
}

# The command's lock requires uv >= UV_VERSION. Cloud images can ship an older uv
# (the Codex universal image installs 0.7), and the bootstrap keeps an existing uv,
# so place the pinned uv first on PATH in a directory this script owns.
uv_current() {
  command -v uv >/dev/null 2>&1 || return 1
  found="$(uv --version 2>/dev/null | awk '{print $2}')"
  [ -n "$found" ] || return 1
  [ "$(printf '%s\n%s\n' "$UV_VERSION" "$found" | sort -V | head -n 1)" = "$UV_VERSION" ]
}

ensure_uv() {
  if uv_current; then
    pass "uv $(uv --version | awk '{print $2}')"
    return 0
  fi
  work="$(mktemp -d)" || { fail uv "mktemp failed"; return 1; }
  # github.com is on the default allowlist of both hosts; astral.sh is not.
  if fetch "https://github.com/astral-sh/uv/releases/download/$UV_VERSION/uv-installer.sh" "$work/uv-installer.sh" &&
    UV_UNMANAGED_INSTALL="$UV_DIR" sh "$work/uv-installer.sh" >/dev/null 2>&1; then
    rm -rf "$work"
    hash -r
    if uv_current; then
      pass "uv $UV_VERSION"
      return 0
    fi
    fail uv "installed uv $UV_VERSION into $UV_DIR, but PATH resolves $(command -v uv)"
    return 1
  fi
  rm -rf "$work"
  fail uv "could not download uv $UV_VERSION from github.com"
  return 1
}

ensure_command() {
  if command -v slopsentral >/dev/null 2>&1; then
    if slopsentral self update >/dev/null; then
      pass "slopsentral command (updated)"
      return 0
    fi
    fail "slopsentral command" "self update failed"
    return 1
  fi
  work="$(mktemp -d)" || { fail "slopsentral command" "mktemp failed"; return 1; }
  if fetch "$RELEASE/install.sh" "$work/install.sh" && sh "$work/install.sh" >/dev/null; then
    rm -rf "$work"
    hash -r
    if command -v slopsentral >/dev/null 2>&1; then
      pass "slopsentral command"
      return 0
    fi
    fail "slopsentral command" "bootstrap finished but slopsentral is not on PATH"
    return 1
  fi
  rm -rf "$work"
  fail "slopsentral command" "bootstrap from $RELEASE failed"
  return 1
}

ensure_host_cli() {
  case "$1" in
    claude)
      command -v claude >/dev/null 2>&1 && return 0
      fail "claude CLI" "not on PATH; install Claude Code in this environment first"
      return 1
      ;;
    codex)
      command -v codex >/dev/null 2>&1 && return 0
      # The Codex cloud image does not ship the codex CLI. npm's registry is on
      # the default allowlist of both hosts.
      if command -v npm >/dev/null 2>&1 && npm install --global --silent "$CODEX_PACKAGE" >/dev/null 2>&1; then
        hash -r
        command -v codex >/dev/null 2>&1 && return 0
      fi
      fail "codex CLI" "not on PATH and npm install --global $CODEX_PACKAGE failed"
      return 1
      ;;
  esac
}

install_host() {
  host="$1"
  ensure_host_cli "$host" || return 1
  set --
  if [ "$SLOPSENTRAL_PLUGINS" = all ]; then
    set -- --all
  else
    # Word splitting of the plugin list is intended.
    # shellcheck disable=SC2086
    for plugin in $(printf '%s' "$SLOPSENTRAL_PLUGINS" | tr ',' ' '); do set -- "$@" --plugin "$plugin"; done
  fi
  if ! slopsentral install --host "$host" "$@"; then
    fail "$host plugins" "slopsentral install --host $host $* failed"
    return 1
  fi
  # install skips plugins that are already present; update refreshes them when
  # this script runs again on an existing filesystem.
  if ! slopsentral update --host "$host" "$@"; then
    fail "$host plugins" "slopsentral update --host $host $* failed"
    return 1
  fi
  pass "$host plugins ($*)"
}

hosts=""
case "$SLOPSENTRAL_HOSTS" in
  auto)
    for candidate in claude codex; do
      command -v "$candidate" >/dev/null 2>&1 && hosts="$hosts $candidate"
    done
    [ -n "$hosts" ] || fail hosts "auto found neither claude nor codex on PATH; set SLOPSENTRAL_HOSTS"
    ;;
  *)
    for candidate in $(printf '%s' "$SLOPSENTRAL_HOSTS" | tr ',' ' '); do
      case "$candidate" in
        claude | codex) hosts="$hosts $candidate" ;;
        *) fail hosts "unsupported host '$candidate'; use claude or codex" ;;
      esac
    done
    ;;
esac

if [ -n "$hosts" ] && ensure_uv && ensure_command; then
  for host in $hosts; do
    install_host "$host"
  done
fi

say "passed:${passed:- none}"
say "failed:${failed:- none}"
if [ "$failures" -gt 0 ] && [ "$SLOPSENTRAL_CLOUD_STRICT" = 1 ]; then
  exit 1
fi
exit 0
