#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# triweb companion: optional user-space SearXNG setup for keyless JSON search.
#
# Everything is installed under $TRIWEB_DATA_DIR (default ~/.local/share/triweb):
#   searxng/        shallow pinned checkout of github.com/searxng/searxng
#   searxng-deps/   Python dependencies installed with pip --target
#   settings.yml    local settings: JSON enabled, limiter off, 127.0.0.1 only
#   searxng.url     discovery file read by triweb when SEARXNG_URL is unset
# No system packages, no root, no Docker. The optional SearXNG process is a
# companion service; the triweb binary itself is a short-lived CLI with no daemon.
set -euo pipefail

DATA_DIR="${TRIWEB_DATA_DIR:-$HOME/.local/share/triweb}"
PORT="${TRIWEB_SEARXNG_PORT:-8888}"
HOST="127.0.0.1"
URL="http://${HOST}:${PORT}"
REPO="${TRIWEB_SEARXNG_REPO:-https://github.com/searxng/searxng.git}"
PIN="${TRIWEB_SEARXNG_COMMIT:-3d7dbb6a3d56a70ee3126750a152168a9baca078}"
PY="${PYTHON:-python3}"

SRC="$DATA_DIR/searxng"
DEPS="$DATA_DIR/searxng-deps"
SETTINGS="$DATA_DIR/settings.yml"
PIDFILE="$DATA_DIR/searxng.pid"
LOGFILE="$DATA_DIR/searxng.log"
URLFILE="$DATA_DIR/searxng.url"
DEPS_MARK="$DATA_DIR/searxng-deps.commit"

log() { printf '[searxng] %s\n' "$*" >&2; }
die() { log "error: $*"; exit 1; }
need() { command -v "$1" >/dev/null 2>&1 || die "missing required command: $1"; }

write_settings() {
  mkdir -p "$DATA_DIR"
  if [ -f "$SETTINGS" ]; then
    return 0
  fi
  local secret
  secret="$("$PY" -c 'import secrets; print(secrets.token_hex(32))')"
  cat >"$SETTINGS" <<EOF
use_default_settings: true
general:
  instance_name: "triweb-local-searxng"
  contact_url: "${URL}/"
search:
  safe_search: 0
  formats:
    - html
    - json
server:
  port: ${PORT}
  bind_address: "${HOST}"
  limiter: false
  public_instance: false
  secret_key: "${secret}"
  image_proxy: false
ui:
  default_theme: simple
# Enable additional keyless general-web engines so one upstream CAPTCHA/rate
# limit (for example DuckDuckGo or Google CSE) does not empty results.
engines:
  - name: bing
    disabled: false
  - name: brave
    disabled: false
  - name: qwant
    disabled: false
  - name: yahoo
    disabled: false
EOF
  chmod 600 "$SETTINGS"
}

install_tree() {
  if [ ! -d "$SRC/.git" ]; then
    log "fetching pinned SearXNG ${PIN} (shallow)"
    rm -rf "$SRC"
    mkdir -p "$SRC"
    git -C "$SRC" init -q
    git -C "$SRC" remote add origin "$REPO"
    if git -C "$SRC" fetch --depth 1 origin "$PIN" 2>/dev/null; then
      git -C "$SRC" checkout -q FETCH_HEAD
    else
      log "pinned commit fetch failed; falling back to shallow default branch"
      rm -rf "$SRC"
      git clone -q --depth 1 "$REPO" "$SRC"
    fi
    [ -f "$SRC/searx/webapp.py" ] || die "SearXNG checkout looks incomplete: $SRC"
  fi
  if [ ! -f "$DEPS/.installed" ] || [ "$(cat "$DEPS_MARK" 2>/dev/null || true)" != "$(git -C "$SRC" rev-parse HEAD)" ]; then
    log "installing Python dependencies into $DEPS (first setup takes a few minutes)"
    mkdir -p "$DEPS"
    "$PY" -m pip install --disable-pip-version-check --no-input --quiet --target "$DEPS" -r "$SRC/requirements.txt"
    git -C "$SRC" rev-parse HEAD >"$DEPS_MARK"
    touch "$DEPS/.installed"
  fi
}

setup() {
  need git
  need "$PY"
  need curl
  mkdir -p "$DATA_DIR"
  install_tree
  write_settings
  chmod 700 "$DATA_DIR"
  log "setup complete: $DATA_DIR (SearXNG $(git -C "$SRC" rev-parse --short HEAD))"
}

healthy() { curl -fsS -m 2 "$URL/healthz" >/dev/null 2>&1; }

start() {
  need curl
  if [ ! -d "$SRC/.git" ] || [ ! -f "$DEPS/.installed" ] || [ ! -f "$SETTINGS" ]; then
    setup
  fi
  if healthy; then
    printf '%s\n' "$URL" >"$URLFILE"
    log "already running at $URL"
    return 0
  fi
  if [ -f "$PIDFILE" ]; then
    local old
    old="$(cat "$PIDFILE" 2>/dev/null || true)"
    if [ -n "$old" ] && kill -0 "$old" 2>/dev/null; then
      log "stale/unhealthy process $old; stopping it first"
      kill "$old" 2>/dev/null || true
      sleep 1
    fi
    rm -f "$PIDFILE"
  fi
  log "starting SearXNG on $URL"
  (
    cd "$SRC"
    PYTHONPATH="$SRC:$DEPS" SEARXNG_SETTINGS_PATH="$SETTINGS" \
      nohup "$PY" -m searx.webapp >>"$LOGFILE" 2>&1 &
    echo $! >"$PIDFILE"
  )
  local pid
  pid="$(cat "$PIDFILE")"
  local i
  for i in $(seq 1 120); do
    if healthy; then
      printf '%s\n' "$URL" >"$URLFILE"
      log "ready at $URL (pid $pid, log $LOGFILE)"
      return 0
    fi
    if ! kill -0 "$pid" 2>/dev/null; then
      log "SearXNG exited during startup; last log lines:"
      tail -n 20 "$LOGFILE" >&2 || true
      rm -f "$PIDFILE"
      return 1
    fi
    sleep 0.5
  done
  log "SearXNG did not become healthy within 60s; see $LOGFILE"
  return 1
}

ensure() {
  setup
  start
  # Verify JSON output, not just the health endpoint.
  curl -fsS -m 15 "${URL}/search?q=searxng&format=json" >/dev/null || die "JSON search check failed at $URL"
  printf 'TRIWEB_SEARXNG_URL=%s\n' "$URL"
}

stop() {
  local stopped=0
  if [ -f "$PIDFILE" ]; then
    local pid
    pid="$(cat "$PIDFILE" 2>/dev/null || true)"
    if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
      kill "$pid" 2>/dev/null || true
      local i
      for i in $(seq 1 40); do
        if ! kill -0 "$pid" 2>/dev/null; then break; fi
        sleep 0.25
      done
      if kill -0 "$pid" 2>/dev/null; then kill -9 "$pid" 2>/dev/null || true; fi
      stopped=1
      log "stopped pid $pid"
    fi
    rm -f "$PIDFILE"
  fi
  rm -f "$URLFILE"
  if [ "$stopped" = 0 ]; then log "no managed SearXNG process was running"; fi
}

status() {
  local pid="" state="stopped"
  if [ -f "$PIDFILE" ]; then pid="$(cat "$PIDFILE" 2>/dev/null || true)"; fi
  if healthy; then state="running"; fi
  printf 'status=%s url=%s pid=%s data=%s\n' "$state" "$URL" "${pid:-none}" "$DATA_DIR"
  [ "$state" = "running" ]
}

ret_url() {
  if [ -f "$URLFILE" ]; then cat "$URLFILE"; else printf '%s\n' "$URL"; fi
}

case "${1:-}" in
  setup) setup ;;
  start) start ;;
  ensure) ensure ;;
  stop) stop ;;
  status) status ;;
  url) ret_url ;;
  *)
    cat >&2 <<EOF
usage: scripts/searxng.sh <setup|start|ensure|stop|status|url>

  setup   install pinned SearXNG + Python deps + settings under \$TRIWEB_DATA_DIR
  start   start the managed instance on ${HOST}:${PORT} and wait for health
  ensure  setup + start + verify JSON search (recommended first command)
  stop    stop the managed process and remove searxng.url
  status  print running/stopped, URL, pid, data directory (exit 1 if stopped)
  url     print the discovery URL written by start/ensure
EOF
    exit 2
    ;;
esac
