# Verifier verdict — career-compat-paste-fixes

verdict: fail

- role: tide-verifier (evidence only; no code edits, no merge, no acceptance-criteria edits)
- card: `bl-career-compat-paste-fixes--verify` (legacy change verify row, no tasks.yaml)
- wave: `backlog-1797026157915-mue8gx`
- repo: `/Users/chengsishi/finddata/fd-recruitment-mcp`
- baseline / HEAD: `7d1d4d4e8f5360aa96ca5286408adb1404860f27` (0 commits since; patch uncommitted)
- branch: `integrate/recruitment-boss`
- detailed evidence: `openspec/changes/career-compat-paste-fixes/notes/verify-20261212-061308.md`
- probe (re-runnable): `openspec/changes/career-compat-paste-fixes/notes/probe_career_compat_paste_fixes.py`

## checks

| check | status | evidence |
|---|---|---|
| CI | **BLOCKED** | `gh api .../commits/7d1d4d4.../check-runs` → `total_count=0`; no branch runs; no PR; `test.yml` triggers only on push main / PR. Repo is public and `gh` works — the block is "no run exists for this uncommitted tree", not "no remote". |
| acceptance | **FAIL** | Literal 10/10 Scenarios green, but 6 real counterexamples: A1 `location='资深后端工程师'` (title), A2 `'朝阳区'` (北京 dropped), C1 `'南山区'` (from body), B1 `'35K'` (lower bound lost), B2 `'20-35'` (unit lost; HEAD preserved it — regression), S3 `'南山区'` (city lost). |
| acceptance judge integrity | **FAIL** | R2-S2 test (`tests/test_career_compat_entry.py:78-99`) has no `location` assertion. Mutating `_pick_location` to return `'互联网'` still yields `55 passed`; probe shows `location='互联网'`. |
| openspec strict | pass | `openspec validate "career-compat-paste-fixes" --strict` → `Change 'career-compat-paste-fixes' is valid`, rc=0 |
| local tests | pass (not a substitute for CI) | `/opt/homebrew/bin/python3 -m pytest tests/test_career_compat_entry.py tests/test_sources.py -q` → `55 passed in 1.73s` (baseline `41 passed`) |
| file whitelist | pass | `tide-regate --dry-run` → `file-whitelist: pass`; but note actual tracked diff is 3 files, `tasks.md` claims 2 (undeclared `career-wave1-compat-entry/tasks.md` hunk) |
| core flow (ego-browser) | **BLOCKED(no-runnable-surface)** | `compat_entry` has zero importers outside tests; `server.preview_job_posting` still calls `sources.extract_boss_paste` (deprecated). No browser/HTTP surface reaches the changed code, so no recording can be honest evidence for this change. |

## per-task

- 1.1 metadata delimiters — **FAIL** (space/tab Scenarios pass; `20 - 35K`→`35K`, `20-35 万 / 年`→`20-35` violate "must not lose salary"; B2 is a regression)
- 1.2 city-only / `_pick_location` — **FAIL** (A1/A2/C1/S3; violates R2 and R3 general statements)
- 1.3 `_EXPERIENCE_RE` new forms — **PASS** (R3-S1..S3 + 8 forms; `14 passed` focused subset)
- 1.4 strict + tests + red/green matrix — **FAIL** (strict and 55 green are real; the "10 Scenarios all reach the judge" claim is falsified by the R2-S2 mutation)
- CI — **BLOCKED** (no run id exists)
- core flow — **BLOCKED(no-runnable-surface)**

## reproduce

```bash
cd /Users/chengsishi/finddata/fd-recruitment-mcp
openspec validate "career-compat-paste-fixes" --strict
/opt/homebrew/bin/python3 -m pytest tests/test_career_compat_entry.py tests/test_sources.py -q
/opt/homebrew/bin/python3 openspec/changes/career-compat-paste-fixes/notes/probe_career_compat_paste_fixes.py

# baseline comparison (clean 7d1d4d4 tree)
git archive 7d1d4d4e8f5360aa96ca5286408adb1404860f27 | tar -x -C /tmp/tide-verify-head
cp openspec/changes/career-compat-paste-fixes/notes/probe_career_compat_paste_fixes.py \
   /tmp/tide-verify-head/openspec/changes/career-compat-paste-fixes/notes/
cd /tmp/tide-verify-head && /opt/homebrew/bin/python3 openspec/changes/career-compat-paste-fixes/notes/probe_career_compat_paste_fixes.py

# CI (real query, will stay empty until the patch is committed/pushed)
gh api repos/FindDataTechnology/fd-recruitment-mcp/commits/7d1d4d4e8f5360aa96ca5286408adb1404860f27/check-runs --jq .total_count
```

Release conditions are listed in §9 of the detailed evidence file. The change stays ready; it must not enter merged until CI has a real run id and the six counterexamples are fixed with red-first tests.
