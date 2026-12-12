# 任务：recruitment-entry-wire-compat

- [ ] 1.1 server.py/probe.py 的 manual_paste 路径切到 compat_entry.extract_manual_paste（含回归） — **verify**: **判据必须驱动 server.preview_job_posting 入口**（不得直接 import compat_entry——否则又是「测了新函数没测入口」）；tests/test_3_4_events.py 的既有 preview 用例扩真页 fixture 五字段；notes 记录新旧行为差异。**信封对齐**：extract_manual_paste 返回 `{status:"ok",job}` vs 旧裸 dict——_draft_from 的 tuple 协议、missing 计算、ValueError 路径都要跟；rejected 状态要映射成旧协议的拒绝语义。**波及核查**：sources.py:134 extract_boss_paste 的其余调用点（docstring 自认旧版式抽不全，切完可标死或删）
