# 任务：career-wave1-compat-entry

- [ ] 1.1 manual_paste 抽取器正例：真实 BOSS 岗位页文本 → JobPosting 核心 5 字段非空（title/company_display_name/location/salary_text/description）；company_anchor 必须 unresolved — **verify**: pytest 新用例（fixtures/ 放一段脱敏真实文本）
- [ ] 1.2 反例：广告文本 → 结构化错误（code + 提示），不产假岗位 — **verify**: pytest 新用例
- [ ] 1.3 us-h-seeker-choose-path 建议函数：输入 {has_platform_account, has_demonstrable_skills} → 路径建议（兼容/自建/两者）+ 理由 — **verify**: pytest 三态

## 注意

- 筛选维度（experience/degree/scale/stage）不进 schema——通道层职责（b7 裁决 b）。
- acc-a-search/acc-a-fetch 的通道侧判据物在 boss-agent-cli 仓，跨仓依赖记录在 proposal。
