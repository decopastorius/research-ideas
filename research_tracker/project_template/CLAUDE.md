# Instructions for AI-assisted work on this project

See [README.md](README.md) for the folder layout and [TODO.md](TODO.md) for open work.

- **PHI boundary.** Never read, run code against, or receive real patient data. Develop against
  `03_synthetic_data/` only. Real-data runs are done by the investigator. Results come back only as
  aggregate files in `06_results/`.
- **Code** lives in `~/Code/{{key}}` (git repository). `04_code` is a link to it. Commit there,
  never in Dropbox.
- **Contemporaneous SR&ED records.** At the end of every working session:
  1. add or extend a dated entry in `07_SRED_documentation/records/lab_notebook/` (use `_TEMPLATE.md`):
     what was attempted, why, the result, and the next step, with links to commits and output files;
  2. add a dated entry to `01_protocol/decision_log.md` for every design decision or change, with
     its justification;
  3. update `TODO.md` (remove closed items, keep the ordering by value per time spent).
  Keep failed attempts and rejected hypotheses. They are evidence of systematic investigation.
- Do not edit Research Tracker files (`_Overview.md`, `project.md`, `Inbox/`, `activity/`,
  `timeline/`, `07_SRED_documentation/Research Tracker/`).
