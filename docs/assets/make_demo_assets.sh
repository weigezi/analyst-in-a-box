#!/usr/bin/env bash
# Rebuild README demo assets.
#
#   mp4  docs/assets/demo.mp4   from an external film (limit 12 MB)
#   png  session/split/learn/world/report/workspace.{zh,en}.png
#        from the demo site via Playwright element screenshots (shot_png.mjs)
#
# Usage:
#   docs/assets/make_demo_assets.sh mp4 path/to/film.mp4
#   docs/assets/make_demo_assets.sh png
#   AIB_FILM=path/to/film.mp4 docs/assets/make_demo_assets.sh mp4
#
# Chromium / Chrome / playwright is NOT a repository dependency. The png command
# uses tools/browser-check's playwright-core and a local Chrome binary.

set -euo pipefail

OUT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$OUT/../.." && pwd)"
CMD="${1:-}"
MP4_MAX_BYTES=$((12 * 1024 * 1024))

die() { echo "$*" >&2; exit 1; }

do_mp4() {
  SRC="${1:-${AIB_FILM:-}}"
  [ -n "$SRC" ] || die "usage: $0 mp4 path/to/film.mp4   (or set AIB_FILM)"
  [ -f "$SRC" ] || die "film not found: $SRC"
  command -v ffmpeg >/dev/null || die "ffmpeg is not on PATH"
  echo "mp4: $SRC -> demo.mp4"
  ffmpeg -y -v error -i "$SRC" \
    -vf "scale=1280:720:flags=lanczos" \
    -c:v libx264 -crf 28 -preset slow -pix_fmt yuv420p -movflags +faststart -an \
    "$OUT/demo.mp4"
  size=$(stat -f %z "$OUT/demo.mp4" 2>/dev/null || stat -c %s "$OUT/demo.mp4")
  printf '%-12s %9d bytes\n' demo.mp4 "$size"
  [ "$size" -le "$MP4_MAX_BYTES" ] || die "demo.mp4 is over 12 MB"
}

do_png() {
  command -v uv >/dev/null || die "uv is required to build the demo site"
  command -v node >/dev/null || die "node is required for element screenshots"
  echo "building demo site…"
  (cd "$ROOT" && uv run --frozen python site/build.py)
  DIST="$ROOT/site/dist"
  [ -f "$DIST/index.html" ] || die "site/dist/index.html missing after build"

  BC="$ROOT/tools/browser-check"
  if [ ! -d "$BC/node_modules/playwright-core" ]; then
    die "playwright-core missing in tools/browser-check. Run: (cd tools/browser-check && npm install --no-fund --no-audit)"
  fi
  (cd "$ROOT" && node "$OUT/shot_png.mjs")
  ls -la "$OUT"/*.png
}

case "$CMD" in
  mp4) shift; do_mp4 "$@" ;;
  png) do_png ;;
  "")
    if [ -n "${1:-}" ] || [ -n "${AIB_FILM:-}" ]; then
      do_mp4 "$@"
    else
      die "usage: $0 mp4 path/to/film.mp4 | $0 png"
    fi
    ;;
  *)
    do_mp4 "$CMD" "$@"
    ;;
esac
