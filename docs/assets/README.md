# Demo assets for the README

[中文](README.zh.md)

| File | What it shows |
|---|---|
| `demo.mp4` | Short film of a demo-shop session (≤ 12 MB) |
| `session.{zh,en}.png` | Demo-site home: session checklist (data health 7 / self-check 9 / evidence 4) |
| `split.{zh,en}.png` | Demo-site report: breakdown tree |
| `learn.{zh,en}.png` | Demo-site learning page |
| `world.{zh,en}.png` | Demo-site knowledge graph |
| `report.{zh,en}.png` | Case HTML report, “this run” tab |
| `workspace.{zh,en}.png` | Case HTML report, “workspace” (structure) tab |

Rebuild:

```bash
# film → demo.mp4
docs/assets/make_demo_assets.sh mp4 path/to/film.mp4

# site build + headless Chromium screenshots
docs/assets/make_demo_assets.sh png
```

Chromium / Chrome is **not** a repository dependency. The `png` command looks for `/opt/google/chrome/chrome`, then `chromium` / `google-chrome`, and exits with a clear message if none is available. Screenshots use a temporary `--user-data-dir` and a timeout so a shared VM profile cannot stall the loop.
