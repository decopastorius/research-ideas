# {{title}}

*Folder created {{date}} (Research Tracker).*

*[What the project is about, in 2–3 sentences: question, data, design.]*

**Open work is in [TODO.md](TODO.md).**

## Layout

| Folder | What goes in it | PHI? |
|---|---|---|
| [01_protocol/](01_protocol/) | Protocol and statistical analysis plan (versioned), plus the dated **decision log** | No |
| [02_literature/](02_literature/) | Papers of interest (PDF) and [LITERATURE_INDEX.md](02_literature/LITERATURE_INDEX.md) | No |
| [03_synthetic_data/](03_synthetic_data/) | Synthetic data used to develop and test the code | No (synthetic only) |
| `04_code` → `~/Code/{{key}}` | **Link** to the git repository with the code | Code only |
| [05_sandbox/](05_sandbox/) | Exploratory notebooks and scratch scripts, run on synthetic data only | No |
| [06_results/](06_results/) | Aggregate, de-identified results, archived by date and site | Aggregate only |
| [07_SRED_documentation/](07_SRED_documentation/) | CRA SR&ED evidence file (T661 lines 270–277) and contemporaneous records | No |
| [08_admin/](08_admin/) | Ethics (REB), data-sharing and collaboration agreements, funding | No |
| `Inbox/`, `activity/`, `timeline/`, `_Overview.md`, `project.md` and the other app folders | Managed by the **Research Tracker** app. Do not edit by hand. `timeline/` holds dated hour entries per activity, which are the time records for SR&ED line 271 | No |

## Rules

1. **Real patient data never enters this folder.** It stays in institutional secure storage. Code
   is written and debugged against `03_synthetic_data/` only. Real-data runs are done by the
   investigator, never by an AI assistant.
2. **Code lives in git, not Dropbox.** `04_code` is a link, so Dropbox syncs only the link. On
   another computer, clone the repository to `~/Code/{{key}}`.
3. **Only aggregate results leave a site.** Results go into `06_results/` after a small-cell check
   (suppress counts < 10, or the stricter institutional rule).
4. **Records are kept as the work happens.** Each working session gets a lab-notebook entry
   (`07_SRED_documentation/records/lab_notebook/`). Each design change gets a dated entry in
   `01_protocol/decision_log.md`. Do not overwrite superseded results; keep them under new names.
   They are SR&ED trial-run records (line 275).
