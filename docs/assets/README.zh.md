# README 用的演示素材

[English](README.md)

| 文件 | 内容 |
|---|---|
| `demo.mp4` | 演示店会话短片（≤ 12 MB） |
| `session.{zh,en}.png` | 演示站首页会话框（数据体检 7 / 自检 9 / 证据 4） |
| `split.{zh,en}.png` | 演示站报告：拆解树 |
| `learn.{zh,en}.png` | 演示站学习页 |
| `world.{zh,en}.png` | 演示站业务知识图 |
| `report.{zh,en}.png` | case HTML 报告「本次结论」页签 |
| `workspace.{zh,en}.png` | case HTML 报告「工作区已沉淀」页签 |

重生成：

```bash
# 影片 → demo.mp4
docs/assets/make_demo_assets.sh mp4 path/to/film.mp4

# 先建演示站，再用无头 Chromium 截图
docs/assets/make_demo_assets.sh png
```

Chromium / Chrome **不是**仓库依赖。`png` 子命令会找 `/opt/google/chrome/chrome`，再找 `chromium` / `google-chrome`；找不到就给出明确提示。截图使用临时 `--user-data-dir` 并加超时，避免共享 VM 上的浏览器配置把整段脚本卡住。
