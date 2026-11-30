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
- **Work log.** Research Tracker writes `07_SRED_documentation/records/lab_notebook/YYYY-MM-DD_work-log.md`:
  the day's time entries with the files created, changed or opened and the commits made during each.
  Use it for the times, files and commits in the lab-notebook entry; don't edit it (it's rewritten).
- **Reading notes.** Research Tracker copies the investigator's PDF highlights and comments into
  `07_SRED_documentation/records/lab_notebook/YYYY-MM-DD_reading-notes.md`. Read the day's notes when
  writing the lab-notebook entry, and cite them (and the papers' IDs in `02_literature/LITERATURE_INDEX.md`)
  where they informed a decision. Don't edit the reading-notes files; add to your own entry instead.
- Do not edit Research Tracker files (`_Overview.md`, `project.md`, `Inbox/`, `activity/`,
  `timeline/`, `07_SRED_documentation/Research Tracker/`).
