#!/usr/bin/env bash
# Rebuild README demo assets.
#
#   mp4  docs/assets/demo.mp4   from an external film (limit 12 MB)
#   png  session/split/learn/world/report/workspace.{zh,en}.png
#        from the demo site (and a public-data HTML report) via headless Chromium
#
# Usage:
#   docs/assets/make_demo_assets.sh mp4 path/to/film.mp4
#   docs/assets/make_demo_assets.sh png
#   AIB_FILM=path/to/film.mp4 docs/assets/make_demo_assets.sh mp4
#
# Chromium / Chrome / playwright is NOT a repository dependency. The png command
# looks for google-chrome, chromium, chromium-browser, or `npx playwright`, and
# exits with a clear message if none is available.

set -euo pipefail

OUT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$OUT/../.." && pwd)"
CMD="${1:-}"
MP4_MAX_BYTES=$((12 * 1024 * 1024))

die() { echo "$*" >&2; exit 1; }

find_browser() {
  # Prefer the real Chrome binary. Wrappers under /usr/bin or /usr/local/bin
  # sometimes inject a shared --user-data-dir / remote-debugging-port and then
  # refuse to exit after --screenshot, which stalls the png loop on shared VMs.
  for c in /opt/google/chrome/chrome /usr/lib/chromium/chromium /usr/lib/chromium-browser/chromium-browser; do
    [ -x "$c" ] && { echo "$c"; return; }
  done
  for c in chromium chromium-browser google-chrome-stable google-chrome; do
    command -v "$c" >/dev/null 2>&1 && { echo "$c"; return; }
  done
  return 1
}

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
  BROWSER="$(find_browser || true)"
  if [ -z "$BROWSER" ]; then
    die "no Chromium/Chrome on PATH; install chromium or use playwright, then re-run: $0 png"
  fi
  echo "building demo site…"
  (cd "$ROOT" && uv run --frozen python site/build.py)
  DIST="$ROOT/site/dist"
  [ -f "$DIST/index.html" ] || die "site/dist/index.html missing after build"

  shot() {
    local url="$1" dest="$2" w="${3:-1280}" h="${4:-900}"
    local ud rc=0
    ud="$(mktemp -d "${TMPDIR:-/tmp}/aib-chrome.XXXXXX")"
    echo "png: $dest"
    # Unique --user-data-dir avoids SingletonLock clashes. timeout so a hung
    # headless process cannot stall the whole asset rebuild.
    timeout 60 "$BROWSER" --headless=new --disable-gpu --no-sandbox --hide-scrollbars \
      --user-data-dir="$ud" --window-size="${w},${h}" \
      --screenshot="$dest" \
      "file://${url}" >/dev/null 2>&1 || rc=$?
    rm -rf "$ud"
    # 124 = timeout killed the browser after a successful write; accept the PNG.
    if [ ! -f "$dest" ]; then
      die "screenshot failed: $dest (exit $rc)"
    fi
  }

  # Home session box / evidence areas (zh + en)
  shot "$DIST/index.html" "$OUT/session.zh.png" 1280 1100
  shot "$DIST/en/index.html" "$OUT/session.en.png" 1280 1100
  # Breakdown / graph / learning pages
  shot "$DIST/reports/revenue_last_week.html" "$OUT/split.zh.png" 900 1100
  shot "$DIST/en/reports/revenue_last_week.html" "$OUT/split.en.png" 900 1100
  shot "$DIST/graph.html" "$OUT/world.zh.png" 1280 900
  shot "$DIST/en/graph.html" "$OUT/world.en.png" 1280 900
  shot "$DIST/learning.html" "$OUT/learn.zh.png" 1280 900
  shot "$DIST/en/learning.html" "$OUT/learn.en.png" 1280 900
  # Case HTML report tabs (public data when present, else demo revenue)
  local case_zh="$DIST/reports/public.case.html"
  local case_en="$DIST/en/reports/public.case.html"
  [ -f "$case_zh" ] || case_zh="$DIST/reports/revenue_last_week.case.html"
  [ -f "$case_en" ] || case_en="$DIST/en/reports/revenue_last_week.case.html"
  shot "${case_zh}#t-sum" "$OUT/report.zh.png" 1280 900
  shot "${case_en}#t-sum" "$OUT/report.en.png" 1280 900
  shot "${case_zh}#t-struct" "$OUT/workspace.zh.png" 1280 900
  shot "${case_en}#t-struct" "$OUT/workspace.en.png" 1280 900
  ls -la "$OUT"/*.png
}

case "$CMD" in
  mp4) shift; do_mp4 "$@" ;;
  png) do_png ;;
  "")
    # backwards compatible: old usage was just the film path
    if [ -n "${1:-}" ] || [ -n "${AIB_FILM:-}" ]; then
      do_mp4 "$@"
    else
      die "usage: $0 mp4 path/to/film.mp4 | $0 png"
    fi
    ;;
  *)
    # old usage: first arg is the film path
    do_mp4 "$CMD" "$@"
    ;;
esac
