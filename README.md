# 招聘来源连接器（fd-recruitment-mcp）

把用户已经从合法面拿到**一个**岗位，变成带来源、时间、捕获方式与企业主体锚状态的记录。
首版全部模式零系统侧凭据：不登录、不抓取、不批量、不代投、不解析简历。

## 首版模式（openspec: recruitment-source-connectors）

| 来源 | 模式 | 状态 | 系统侧凭据 |
|---|---|---|---|
| BOSS 直聘 | `manual_paste` | available | 无（用户粘贴文本） |
| BOSS 直聘 | `official_api` | unsupported | 需书面授权（协议 9.1 禁止第三方接入） |
| BOSS 直聘 | `local_cli` (experimental) | user 自跑 `boss-agent-cli` 只读信封 | 系统只导入 JSON |
| 领英 | `user_export` | available | 用户自己的 `Jobs.csv` |
| 领英 | `manual_paste` | available | 无 |
| 领英 | `official_api` | gated | Apply Connect/RSC，首版只有 401 stub |
| 领英 | `local_mcp` (experimental) | user 自跑只读 MCP | 系统只连 127.0.0.1 + Bearer 文件 |

## 诚实降级

- 无凭据 / 无端点 → 返回结构化错误（`auth_required` / `local_tool_unreachable` / `unlawful_access_mode` / `user_operated_only` / `write_tools_blocked`），**不伪造岗位或投递事件**。
- 薪资未知存 `null` + `salary_text`（不写 0）；公司只有品牌名时 `company_anchor=unresolved`，不推定法律全称。

## MCP 工具（六个）

`list_recruitment_sources` · `preview_job_posting` · `import_job_posting` · `get_job_posting` · `record_application_event` · `list_application_events`

## 安装与运行

```bash
pip install -e ".[mcp]"
fd-recruitment-mcp sources
FD_RECRUITMENT_DB=./recruitment.db fd-recruitment-mcp preview \
  --source boss --capture-mode manual_paste --text-file fixtures/boss_paste.txt
```

测试：`pytest -q`（pydantic 单测 + store + e2e，全部本地可跑，无网络）。