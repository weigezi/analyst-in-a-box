# box 上 analyst-in-a-box 全部本地改动 → GitHub（2026-12-23 22:20 北京时间盘点）

只读打包，没有 push，没有改任何 worktree。

## 文件
- all.git：裸克隆，里面有全部 box1223/* ref（refs/heads/box1223/...），以及从 GitHub 取来的 refs/gh/*、refs/ghpull/*（只用于比对）
- all-box1223.bundle：2,420,529 字节，含 142 个要推的 ref，前提是 415681ef（GitHub main）。不用拆分。
- refs.tsv：全部 298 个 ref（来源、类型、原名、SHA、相对 main 领先提交数、GitHub 上没有的提交数、最后提交时间（北京时间）、tip 是否已在 GitHub、是否需要推、是否快照 2b）
- push-needed.txt：需要推的 142 个 ref
- uncommitted/：各 worktree 未提交的代码改动 patch（50 个）

## 数量
- ref 总数 298：本地分支 134、detached 的 worktree HEAD 129、只在 reflog 里的提交 24、refs/pr/47–51 共 10、stash 1
- tip 已在 GitHub 上：156 个，不用推
- tip 不在 GitHub 上：142 个（122 个不同 SHA），需要推。其中 77 分支、40 detached、24 reflog、1 stash
- 快照 2b：box1223/aib-dev__采集与口径__repo/cursor/landing-port-snap2b = e8c7c1050a36d9dfdbaaa5b07cb97f8ecb2a112f
- 注意：cursor/landing-port-snap2b-fix 和 -overfit 已经走到 7e28501（在 e8c7c10 之后），也在要推的列表里

## 推送说明（交给负责推送的 agent）
    git clone https://github.com/weigezi/analyst-in-a-box.git aib-push && cd aib-push
    git bundle verify /path/all-box1223.bundle
    git bundle unbundle /path/all-box1223.bundle
    git fetch /path/all-box1223.bundle 'refs/heads/box1223/*:refs/heads/box1223/*'
    # 逐个推成新分支（只新建，不覆盖，不推 main）：
    git push origin refs/heads/box1223/<来源>/<名字>:refs/heads/box1223/<来源>/<名字>
或一次：
    git push origin 'refs/heads/box1223/*:refs/heads/box1223/*'
已在 /tmp 用只有 main 的空仓库试过：fetch 后 142 个 ref 全部对上 SHA，e8c7c10 在里面。
分支名里有中文来源目录名（如 aib-dev__报告与图__repo），git 支持。

## 敏感扫描
扫了要推的 ref 新增的 508 个提交、984 个文件版本，以及提交说明。
- 数据文件：4 个 csv，都在 demo/intake/workspace/flow/，是演示店「花果篮」的汇总，虚构数据；11 个 png 是 aib-design 的设计流程图。
- 考场、kx-、私家团、包车游、马尔代夫、考生、考官、题丙、suc_np、dw_diydb、edw_、携程、/Users/、token、私钥、内网地址：无命中。
- 「花果篮」命中都是虚构演示店；「成绩」只有 docs/decisions.zh.md 里的「实测成绩放片尾」；「Hive」只是入职说明里的虚构示例表 demo_fact_line。
- 结论：没有真的公司数据或考试数据。

## 没纳入 bundle 的
- 未提交改动：见 uncommitted/。273 个 worktree 查过，57 个有改动。
- /workspace/aib-onboard-1222/clean-test-v2/runs/ 是考试运行目录，按红线没碰，没纳入。
- 两个 worktree 目录已不存在（报告与图/wt-old7e2、采集与口径/wt-card4-shim），只剩登记。
