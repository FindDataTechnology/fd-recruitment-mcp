# 任务：recruitment-entry-wire-compat

- [x] 1.1 server.py/probe.py 的 manual_paste 路径切到 compat_entry.extract_manual_paste（含回归） — **verify**: **判据=`python3 /tmp/entry-wire-accept.py` rc=0 全过（4 项全部经 server 入口：A 合规章 JD desc 从「职位描述」起（旧函数 lines[1:] 把薪资/城市/经验行当正文——抽错域不只是抽不全）、B 名片词不进 desc、C 广告→rejected、D ok 信封契约；当前 3 FAIL/1 PASS）**；且**判据必须驱动 server.preview_job_posting 入口**（不得直接 import compat_entry——否则又是「测了新函数没测入口」）；tests/test_3_4_events.py 的既有 preview 用例扩真页 fixture 五字段；notes 记录新旧行为差异。**信封对齐**：extract_manual_paste 返回 `{status:"ok",job}` vs 旧裸 dict——_draft_from 的 tuple 协议、missing 计算、ValueError 路径都要跟；rejected 状态要映射成旧协议的拒绝语义。**波及核查**：sources.py:134 extract_boss_paste 的其余调用点（docstring 自认旧版式抽不全，切完可标死或删）
  - **验证（2026-12-12 实施岗）**：`/opt/homebrew/bin/python3 /tmp/entry-wire-accept.py` → `RESULT: ALL PASS` rc=0（接线前 3 FAIL/1 PASS）；`pytest tests/test_3_4_events.py tests/test_career_compat_entry.py -q` → `137 passed, 2 skipped`（2 skip = 可选 extra fastmcp/uvicorn 未装）；`python3 -m fd_recruitment_mcp.probe` → 四态全 `exit=0`。
  - **接线位置**：`server.py:137 manual_paste_job`（preview `_draft_from` 的 boss/manual_paste 分支调用）、`server.py:_wrap` 透传 `_EntryRejected`（rejected+code/hint 原样返回，不进 invalid_payload）、`probe.py:32` 同函数。
  - **新旧行为差异（notes）**：① description 起点：旧 `lines[1:]`（「公司：/城市：/薪资：」元信息行进正文）→ 新从正文标题「职位描述」起；② 广告文本：旧恒产裸 dict → 新 `{status:"rejected",code:"not_a_job_posting",hint,…}`；③ 面议：旧 `salary_text="薪资面议"` → 新 `None`（未知不伪装）；④ 真页页尾招聘者卡（刚刚活跃/猎头顾问）旧留正文、新切掉；⑤ 旧标签式短粘贴（仓内 `boss_paste.txt`）保留可解析：先归一到详情页版式再走同一抽取器，`raw_hash`/`job_id` 仍取用户原文哈希（比对：`tests/test_career_compat_entry.py::test_labeled_paste_entry_diffs_from_deprecated_extractor`）。
  - **波及核查**：`S.extract_boss_paste` 生产调用点已清零（preview/probe 均切）；`sources.py:134` 仅剩 `tests/test_sources.py` 直调（旧版式行为契约）；标死/删除需改 `sources.py`，不在本卡白名单 → 报回调度岗另开卡。
  - **旁证缺陷（已在本卡白名单内修掉）**：`test_career_compat_entry.py` 的 EVIDENCE glob 精确匹配 `career-wave1-compat-entry`，归档改名 `2026-12-12-…` 后 39 条真页用例全部静默 skip；改 `*career-wave1-compat-entry*` 后 39 条真跑全绿。

- [ ] 2.1 审核岗：入口接线审查（信封对齐完整性、旧调用点清场、判据经 server 入口） — **verify**: pytest 双文件绿 + 审核结论落台账
- [ ] 3.1 验证岗：真跑 preview_job_posting 端到端 + b7 四判据复核 — **verify**: /tmp/entry-wire-accept.py rc=0
