#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# triweb optional companion: fetch libcurl-impersonate into the user data dir
# so net.c can match Chrome/Firefox/Safari TLS + HTTP/2 fingerprints without a
# browser or system packages.
#
# Installs only the runtime .so files under:
#   ${TRIWEB_DATA_DIR:-~/.local/share/triweb}/tls/
# triweb discovers that directory automatically. The binaries are downloaded
# directly from the upstream lwthiker/curl-impersonate GitHub release; this
# repository does not bundle or relicense them. Review upstream licenses and
# notices before redistributing them.
set -euo pipefail

DATA_DIR="${TRIWEB_DATA_DIR:-$HOME/.local/share/triweb}"
TARGET="$DATA_DIR/tls"
VERSION="${TRIWEB_CURL_IMPERSONATE_VERSION:-v0.6.1}"

case "$(uname -s)-$(uname -m)" in
  Linux-aarch64|Linux-arm64) arch="aarch64-linux-gnu" ;;
  Linux-x86_64|Linux-amd64) arch="x86_64-linux-gnu" ;;
  Linux-armv7l|Linux-armv6l|Linux-arm) arch="arm-linux-gnueabihf" ;;
  *)
    printf '[tls] unsupported platform: %s %s\n' "$(uname -s)" "$(uname -m)" >&2
    printf '[tls] download a libcurl-impersonate build manually and place its .so files in %s\n' "$TARGET" >&2
    exit 1
    ;;
esac

asset="libcurl-impersonate-${VERSION}.${arch}.tar.gz"
url="https://github.com/lwthiker/curl-impersonate/releases/download/${VERSION}/${asset}"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

mkdir -p "$TARGET"
printf '[tls] downloading %s\n' "$url" >&2
if command -v curl >/dev/null 2>&1; then
  curl -fsSL --retry 2 "$url" -o "$tmp/$asset"
elif command -v wget >/dev/null 2>&1; then
  wget -q "$url" -O "$tmp/$asset"
else
  printf '[tls] error: curl or wget is required\n' >&2
  exit 1
fi

tar -xzf "$tmp/$asset" -C "$TARGET" --wildcards 'libcurl-impersonate-*.so*'
chmod 755 "$TARGET"/libcurl-impersonate-*.so.* 2>/dev/null || true
printf '[tls] installed libcurl-impersonate into %s\n' "$TARGET"
ls -1 "$TARGET"/libcurl-impersonate-*.so.* | sed 's/^/[tls]   /'
