# site_draw fixture

Public data only (the public online-retail dataset; no company data). A copy of the draw output of the integration
public run (`/workspace/aib-dev/集成/e2e-public`, read-only there): `ws/report_blocks.{zh,en}.json` and
`ws/flow/chk_*.out.json` (the check tools' output: got / want / gap / closed, `labels` on one of them).

One edit to the copied blocks: the `单位` of the charts that said `GBP` (en) or `英镑` (zh) now say `currency`.
`aib.report._check_unit` (card 7) accepts only None / ratio / count / currency, and `draw` hands `单位` on as written,
so the original blocks come back from `draw` with 4 `参数格式` problems on this commit. Nothing else was changed.

Not copied (their names say answers): `confirm_answers.json`, `ws/intake.json`. Not opened.
