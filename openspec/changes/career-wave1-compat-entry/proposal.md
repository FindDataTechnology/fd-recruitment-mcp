---
stories:
  - us-a-seeker-search
  - us-a-fetch-truth
  - us-h-seeker-choose-path
---
# Proposal: career-wave1-compat-entry —— 兼容层入口故事（career 蓝图 v4 wave 1）

## Why

career 蓝图 v4（paas-tide/product-blueprints/career.yaml，2026-12-12 用户定稿 23 stories）
的第一刀：让只有平台账号的传统资源求职者，经兼容通道走通「搜索→取数真相→路径建议」。
数据源为本仓 JobPosting 归一化 + boss-agent-cli 通道，二者均已可用，verified 距离最短。

## 归一化最小集（产品侧裁决 2026-12-12，b7 依 models.py:78-101 真源）

- 硬性（schema 已有，缺一构造不出合法 JobPosting）：source / capture_mode / captured_at /
  raw_hash / job_id（manual_paste 无真 id 时用 raw_hash 派生）。
- 业务下限（缺项显式 null，不推定）：title / company_display_name + company_anchor
  （只有品牌名时**必须 unresolved**）/ location / salary_text（"面议"→null，不写 0、
  不估算）/ description。
- **裁决 (b)**：experience/degree/scale/stage 等筛选维度**不进** JobPosting schema——
  筛选是通道层（boss-agent-cli JSON 面）的职责；导入只负责「变成可核记录」。
  JobPosting schema 不扩字段。

## What Changes

1. manual_paste 抽取器正/反例工程化：真实 BOSS 岗位页文本→核心 5 字段非空；
   广告文本→结构化错误（不产假岗位）。
2. 搜索命令七键 JSON 信封 + 筛选闭集校验（不在闭集→结构化参数错误列可选值，
   不静默丢弃）——与 us-a-seeker-search 的 acceptance 对齐，验证面在 boss-agent-cli
   通道（跨仓；本 change 只做本仓侧判据物 + 记录跨仓依赖）。
3. us-h-seeker-choose-path（路径建议读面）在本仓落「资源→路径」建议函数的最小实现。

## 判据物（acceptance.yaml 声明）

- acc-a-search-1/2、acc-a-fetch-1/2、acc-h-path-1：见 career.yaml 场景原文；
  本仓侧能以 command-succeeds（pytest）跑到的是 1/3 的抽取器正反例与路径建议函数；
  通道侧场景（boss-agent-cli）作为跨仓依赖记录（不是本 change 的 gate 对象）。

## Non-goals

- 不改 boss-agent-cli 本体；不给 JobPosting 扩筛选字段；不碰自建层（承诺市场）故事。
