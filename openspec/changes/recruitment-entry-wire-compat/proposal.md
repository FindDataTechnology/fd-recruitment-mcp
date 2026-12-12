---
story: none
story_exempt_reason: "生产入口仍调 deprecated 抽取器（acc-a-import 证据链的接线缺口）——机制面"
---
# Proposal: recruitment-entry-wire-compat

## Why（2026-12-12 10:55，acceptance 证据链排查发现）

career-wave1-compat-entry 交付了新抽取器 `compat_entry.extract_manual_paste`（含 9 轮
审核修出的合规岗/页脚/名片/状态条全部语义），但**生产入口没接线**：

- `server.py:55 _draft_from` 的 manual_paste 分支仍调 `S.extract_boss_paste`（sources.py:134，已标 DEPRECATED）；
- `probe.py:32` 同样调用旧抽取器。

后果：`preview_job_posting`（story 判据 acc-a-import-1 的 WHEN）跑的是旧抽取器——新交付
的语义词条对生产行为零影响；且 story 证据声明会被迫拿新测试证明旧入口（判据域错位）。
另：`sources.py:141` 的 docstring 自己就写着「新代码一律走 compat_entry.extract_manual_paste」。

## What Changes

1. `server.py _draft_from` 的 boss/manual_paste 分支切到 `compat_entry.extract_manual_paste`
   （返回形状与旧 extractor 对齐——JobPosting dict + company_anchor 等字段；必要时加轻薄适配）。
2. `probe.py:32` 同步切换。
3. 回归：tests/test_3_4_events.py（preview 路径）+ tests/test_sources.py + compat 测试全绿；
   真实 BOSS 页 fixture 走 server.preview_job_posting 端到端五字段断言。

## 判据

- `server.preview_job_posting(boss_page_text, "boss", "manual_paste")` 的输出与
  `compat_entry.extract_manual_paste(boss_page_text)` 一致（含 badges/legal 剔除）。
- 旧 path 的行为差异在测试里显式对照（该变更前后差异清单进 notes）。
- 接线后 career.yaml acceptance.yaml 可诚实声明 acc-a-import-1/2（另卡）。
