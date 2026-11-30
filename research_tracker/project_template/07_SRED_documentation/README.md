# SR&ED supporting documentation: {{title}}

*Set up {{date}}.*

This folder holds the supporting evidence for a Scientific Research and Experimental Development
(SR&ED) claim, organised by the evidence categories of CRA Form T661, Part 2, lines 270–282. Under
the T4088 guide these documents are **not submitted with the claim**. They are kept and given to a
CRA reviewer on request.

The primary records are written **as the work happens** (`records/`, the decision log, git history,
Research Tracker time entries). The numbered documents compile them at the end of each tax year.
Research Tracker also writes Word/PDF summaries from its own records into `Research Tracker/`.

| T661 line | Evidence category (T661 / T4088 wording) | Document | Status |
|---|---|---|---|
| 270 | Project planning documents | [270_project_planning.md](270_project_planning.md) | Skeleton |
| 271 | Records of resources allocated to the project, time sheets | [271_resources_time_records.md](271_resources_time_records.md) | Skeleton; source = Research Tracker |
| 272 | Design of experiments | [272_design_of_experiments.md](272_design_of_experiments.md) | Skeleton |
| 273 | Project records, laboratory notebooks | [273_project_records_lab_notebook.md](273_project_records_lab_notebook.md) + [records/lab_notebook/](records/lab_notebook/) | Live |
| 274 / 275 | Design, system architecture and source code; records of trial runs | [274-275_source_code_and_trial_runs.md](274-275_source_code_and_trial_runs.md) | Skeleton |
| 276 | Progress reports, minutes of project meetings | [276_progress_reports.md](276_progress_reports.md) + [records/](records/) | Skeleton |
| 277 | Test protocols, test data, analysis of test results, conclusions | [277_test_protocols_results_conclusions.md](277_test_protocols_results_conclusions.md) | Skeleton |
| — | Draft T661 project descriptions, lines 242 / 244 / 246 | [T661_Part2_draft_lines_242-246.md](T661_Part2_draft_lines_242-246.md) | Skeleton |
| — | PDF copies of cited documents | [references/REFERENCES_INDEX.md](references/REFERENCES_INDEX.md) | Empty |

---

## 1. Conformance with CRA requirements

| CRA requirement | Where it is evidenced |
|---|---|
| **Definition (ITA s.248(1))**: systematic investigation or search, in a field of science or technology, by experiment or analysis | 272, 273, 277 |
| **"Why"**: work undertaken to advance scientific knowledge or achieve a technological advancement (conceptual knowledge, not facts or routine measurements) | 270 §3–4; 277 §4 |
| **Scientific or technological uncertainty**: the knowledge base (in-house + reasonably available public knowledge) cannot tell whether or how a result can be achieved | 270 §3; `../02_literature/LITERATURE_INDEX.md`; line 242 |
| **"How": systematic investigation**: problem → hypothesis → planned test → logical conclusion, with records kept as the work progresses | 270 §4; 272; 273 + `records/`; 277 |
| **Advancement**: success is not the test; a rejected hypothesis is an advancement | 277 §4 records confirmed *and* rejected hypotheses |
| **Line 244 chronological and limited to the tax year** | `records/lab_notebook/` (dated); line 244 |
| **Support work** (programming, data collection, testing) eligible only if directly in support of, and commensurate with, the experimental work | 273 §2 classifies each script as core or support |
| **Exclusions (s.248(1)(e)–(k))**: routine data collection, quality control, social sciences, commercial production, etc. | §3 below |
| **Evidence generated as the work progresses** | `records/`, `../01_protocol/decision_log.md`, git history, Research Tracker `../timeline/` |

## 2. ⚠ Claimant eligibility: resolve first

These documents show whether the work **is** SR&ED. They do not settle **who may claim it**:

1. **Hospitals cannot claim.** Publicly funded hospitals and universities are non-taxable and are not
   eligible for the SR&ED investment tax credit. Work done and paid for through the hospital cannot be
   claimed by the hospital.
2. **A claim needs a taxpayer that did the work and incurred the expenditures.** A physician or
   medical professional corporation may claim only its own eligible expenditures, actually incurred
   and paid, reduced by compensation from the hospital. CRA recommends a written agreement naming the
   performing entity (`../08_admin/agreements/`).
3. **Assistance reduces expenditures.** Any grant for this project reduces qualified expenditures
   (`../08_admin/funding/`).
4. **Filing deadline.** T661 within 18 months (corporations) or 17.5 months (individuals) after the
   end of the tax year in which the expenditures were incurred.

## 3. Activities excluded from this documentation

| Activity | Reason |
|---|---|
| Routine clinical data capture (EHR) and routine data exports | Routine data collection, s.248(1)(k). Only project-specific extraction and transformation code counts as support work |
| REB submissions, agreements, administration, budget | Administrative |
| Manuscript writing, presentations, this documentation | Dissemination and administration; generally not SR&ED (confirm with advisor) |
| Literature review *on its own* | Eligible only as part of defining the knowledge base and uncertainties for the experimental work |

## 4. Provenance: primary (contemporaneous) records

| Primary record | Location | Evidence category |
|---|---|---|
| Protocol and SAP versions; decision log | `../01_protocol/` | 270, 273 |
| Lab notebook (one dated entry per working session) | `records/lab_notebook/` | 273, 244 chronology |
| Meeting minutes | `records/meeting_minutes/` | 276 |
| Progress reports (internal, quarterly; grant reports) | `records/progress_reports/` | 276 |
| Time entries per activity (Research Tracker) | `../timeline/`, `../activity/sessions.json` | 271 |
| Source code and git history | `~/Code/{{key}}` (`../04_code`) | 273, 274 |
| Synthetic test data and build script | `../03_synthetic_data/` | 274, 277 |
| Sandbox explorations (including failed ones) | `../05_sandbox/` | 275 |
| Aggregate results by run (never overwritten) | `../06_results/` | 275, 277 |
| Literature and knowledge base | `../02_literature/` | 270 §3, 242 |

**Use of AI-assisted coding.** Code is written with an AI coding assistant (Claude Code) under the
project lead's direction, on synthetic data only. Commits list it as co-author. Hypotheses, design
decisions and interpretation are the project lead's.

## 5. End-of-tax-year procedure

1. Freeze the year's records: tag the repo (`git tag sred-YYYY`) and note the commit in 274-275.
2. Compile 270–277 from the records. Cite the original files; mark any statement that is inferred
   rather than recorded as **[Inferred — confirm]**.
3. Draft lines 242/244/246 within the word limits (350/700/350). Line 244 covers only work in that
   tax year.
4. Render the cited documents to PDF in `references/` (code-only notebooks, redacted paths) and fill
   the index, including what is **not shared** for privacy.
5. Privacy check: aggregate results only, small cells suppressed, no identifiers or dates of care.
