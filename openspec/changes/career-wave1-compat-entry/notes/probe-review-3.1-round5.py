"""3.1 round5 审核复现脚本（只读；不写库、不改功能代码）。

用法：
    cd ~/finddata/fd-recruitment-mcp
    /opt/homebrew/bin/python3 openspec/changes/career-wave1-compat-entry/notes/probe-review-3.1-round5.py

复现 round5 打回的两条 MUST 与两条 SHOULD，并给出负向对照：
  M1  F1 编号+句末标点+「Copyright ©」正文条目 → description 只剩「职位描述」
      F2 去掉 © 的同一句 → 正文完整（对照）
      F4 ICP 注册号+编号+「；」 → 正文完整（对照，证明守卫只覆盖 ICP/弱标记）
  M2  F5 真实证据 job1_full.txt 删掉「招聘中」行 → title='职位'、location='海外·无障碍专区'
      F6 真实证据 job1_full.txt「招聘中」→「已关闭」 → 同上
      F7 原文 job1_main.txt（有「招聘中」） → title/location 正确（对照）
  S1  G1 job1_main.txt 末行换成无编号无标点的短句 → 该行被名片回溯吃掉（444→407）
  S2  G3 猎头帖 company=None + 正文信用代码 → company_anchor='credit_code'
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))
from fd_recruitment_mcp.compat_entry import extract_manual_paste as X  # noqa: E402

EVIDENCE = ROOT / "openspec" / "changes" / "career-wave1-compat-entry" / "notes" / "evidence-20261212"


def show(label, text):
    r = X(text)
    if r["status"] != "ok":
        print(f"{label}: REJECT {r['code']} missing={r['missing_signals']}")
        return
    j = r["job"]
    d = j["description"] or ""
    print(f"{label}: title={j['title']!r} loc={j['location']!r} co={j['company_display_name']!r} "
          f"anchor={j['company_anchor']} desc_len={len(d)}")
    print(f"    tail={d[-80:]!r}")


HEAD = "版权法务\n15-25K\n北京·朝阳区\n3-5年\n本科\n星盾科技\n职位描述\n"

show("F1_copyright_numbered_punct",
     HEAD + "1. 审核对外文案中的 Copyright © 声明与授权链；\n2. 输出合规月报。\n")
show("F2_control_copyright_plain",
     HEAD + "1. 审核对外文案中的 Copyright 声明与授权链；\n2. 输出合规月报。\n")
show("F4_control_icp_numbered_punct",
     HEAD + "1. 负责公司京ICP备14013441号-5 的年审换证；\n2. 输出合规月报。\n")

full1 = (EVIDENCE / "job1_full.txt").read_text(encoding="utf-8")
show("F5_job1_no_status", full1.replace("\n招聘中\n", "\n", 1))
show("F6_job1_status_closed", full1.replace("\n招聘中\n", "\n已关闭\n", 1))
show("F7_control_job1_main", (EVIDENCE / "job1_main.txt").read_text(encoding="utf-8"))

main1 = (EVIDENCE / "job1_main.txt").read_text(encoding="utf-8")
last = "5、能独立负责项目，擅于解决问题、独立分析，有较强的学习能力和沟通能力;"
assert last in main1
show("G1_recruiter_card_overshoot", main1.replace(last, "以上岗位均提供五险一金", 1))

full4 = (EVIDENCE / "job4_full.txt").read_text(encoding="utf-8")
show("G2_job4_status_closed", full4.replace("\n招聘中\n", "\n已关闭\n", 1))

show("G3_credit_code_with_null_company", """高级后端工程师
15-30K
客户公司：某知名通信公司深圳 经验不限 本科
职位描述
1. 负责通信协议开发。
统一社会信用代码：91110108551385082Q
""")
