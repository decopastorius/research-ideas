# Research Tracker

A small app for keeping track of research ideas. It runs on your own computer
and keeps everything as plain files in **Dropbox**, so your projects sync across
your computers and can be shared one project at a time. There's no server, no
database and no account to manage.

Each research idea is a **project**, and each project holds:

| Section | What it tracks |
|---|---|
| **Stage** | seed → exploring → active → writing → submitted → published / parked |
| **Next actions & open questions** | To-dos with due dates, and questions you still need to answer |
| **Hypotheses** | Falsifiable claims, marked open / supported / refuted / revised / abandoned |
| **Datasets & data access** | The databases you use or need: custodian, access application status, approval and expiry dates, ethics (REB/IRB) number and expiry, where the data lives, key variables and linkage |
| **Analyses & results** | Each analysis: hypothesis tested, dataset, cohort definition, model, code location, result, and whether it supports or refutes the hypothesis |
| **Papers of interest** | Reading list with notes. **Imports from and exports to EndNote** (RIS) |
| **Collaborators** | People involved or worth approaching, with their status |
| **Discussions** | Dated notes from meetings and calls, linked to a collaborator, with follow-ups |
| **Venues & funding** | Target journals, conferences and grants, with deadlines |
| **Timeline** | Work you log (with optional hours), plus automatic entries for stage changes, results and new items, each marked with who made it |

The **dashboard** shows every idea on a board by stage. It also lists deadlines
for the next 90 days, including journal or grant deadlines and dataset access
or ethics approvals about to expire, plus your open actions and recent
activity. Search covers everything, and any project can be exported as a single
Markdown summary.

## Getting started

1. **Install Python 3** if you don't have it, from <https://www.python.org/downloads/>.
   On Windows, tick *"Add python.exe to PATH"* during installation.
2. **Put this folder somewhere convenient.** Inside Dropbox is fine, and it
   means the app is available on all your computers.
3. **Double-click the launcher:**
   - macOS: `Start Research Tracker.command`. The first time, macOS may refuse
     because the file isn't from the App Store. If so, right-click it, choose
     **Open**, then **Open** again.
   - Windows: `Start Research Tracker.bat`

   The first start takes about a minute while it sets itself up. After that it
   starts in seconds. Your browser opens at <http://127.0.0.1:5151>. Leave the
   small terminal window open while you use the app, and close it to stop.
4. **On first start,** enter your name and the folder for your projects. It
   suggests `Dropbox/Research Projects`.

## On your phone

The app itself runs on a computer, but the Dropbox app on your phone lets you
read your projects and add notes on the go.

**Reading.** Each project folder has an **`_Overview.md`**: summary, next
actions, deadlines, hypotheses, datasets, analyses, recent discussions and
activity. At the top of your projects folder, **`_Dashboard.md`** lists
deadlines and next actions across every project. Open either in the Dropbox
app. The app on your computer updates them whenever anyone uses it, and
changes made in these files are overwritten, so don't edit them.

**Adding notes.** In the Dropbox app, open `Research Projects/Inbox`, tap **+**,
then **Create text file**. Any notes app that saves to Dropbox works too. The
first line is the title. Start it with a keyword to say what the note is:

| Start with | Becomes |
|---|---|
| `todo:` / `q:` | Next action / open question |
| `met:` / `call:` | Discussion (the rest of the note is what was discussed) |
| `paper:` | Paper (paste a DOI or a title) |
| `hyp:` | Hypothesis |
| `idea:` | A new research idea |
| `did:` | Work log entry on the timeline |
| `data:` / `analysis:` / `grant:` / `journal:` | Dataset / analysis / venue or grant |

Notes dropped into a project's own `Inbox` folder are filed into that project,
which also works for collaborators on shared projects. Next time you open the
app on your computer, the dashboard shows how many notes are waiting. On the
**Inbox** page, pick the project and click **File**. The app opens the matching
form, already filled in, and deletes the note once you save. A guide to the
keywords sits in the Inbox folder itself.

## How the files are organised

```
Dropbox/Research Projects/
  _Dashboard.md                          ← phone-readable summary of everything
  Inbox/                                 ← quick notes from your phone
  statin-use-and-dementia-risk/          ← one folder per project
    project.md                           ← title, stage, tags, summary
    _Overview.md                         ← phone-readable project summary
    Inbox/                               ← quick notes for this project
    hypotheses/20261127-153012-a1b2-statin-users-have-lower.md
    datasets/…
    analyses/…
    papers/…
    timeline/…
```

Every item is a small Markdown file that any text editor can open:

```markdown
---
id: 20261127-202012-369e
title: Primary Cox model, new-user design
dataset_id: 20261127-202012-ecc3
status: done
outcome: supports
code: P-1123/code/02_cox.R
---

## Result
HR 0.84 (95% CI 0.79–0.90)
```

You can edit these files by hand, and the app picks up the changes. Your data
isn't locked into this app: it stays readable even without it.

## Sharing a project

Sharing is done in Dropbox, one project folder at a time:

1. In Dropbox, share the project's folder (for example
   `Research Projects/statin-use-and-dementia-risk`). Choose **Can edit** for
   collaborators who will add to it, or **Can view** for people who should only
   read it. The app shows view-only projects as read-only.
2. Each collaborator who wants to use the app runs their own copy, in the same
   way as above. When the shared folder appears in their Dropbox, they either
   move it into their own project folder, or add the folder containing it as an
   extra line in **Settings**.
3. People who don't use the app can still open the Markdown files directly.

To stop sharing, remove the person from the folder in Dropbox. To delete a
project, delete its folder in Dropbox, which can be restored from Dropbox's
deleted files for a while. To set a project aside, change its stage to *parked*.

**Simultaneous edits.** Every item, and every timeline entry, is a separate
file. Two people adding things at the same time therefore never touch the same
file. If two people edit the *same* item at the same moment, Dropbox keeps both
versions as a "conflicted copy". The app shows a warning on that project listing
the files, so you can merge them and delete the copy.

**Offline files.** If you use Dropbox's online-only files, right-click your
`Research Projects` folder and choose **Make available offline**. Otherwise the
app may have to wait for files to download.

## Working with EndNote

- **EndNote → Research Tracker:** in EndNote, select the references and choose
  *File › Export*. Set the output style to **RefMan (RIS) Export** and save. In
  the project's *Papers* section, click **Import from EndNote…** and choose that
  file. Papers already in the project (same DOI or title) are skipped.
- **Research Tracker → EndNote:** click **Export to EndNote** in the *Papers*
  section. In EndNote, choose *File › Import*, pick the file, and set the import
  option to **Reference Manager (RIS)**.

## A note on data security

Store only *notes about* your datasets in Dropbox, such as where the data
lives, the variables and the approval numbers. Do not store the data itself.
Most data-use agreements and ethics approvals for administrative or registry
data forbid copying it to cloud storage. Keep code and outputs in the approved
research environment, and record their location in the analysis's *Code /
output location* field.

## For developers

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt pytest
.venv/bin/python -m pytest
```

- Every section is defined in `research_tracker/entities.py`. To add a field,
  add a `Field(...)` there. Forms, display, storage, search and export pick it
  up automatically.
- `research_tracker/store.py` reads and writes the Markdown files.
- `research_tracker/ris.py` handles EndNote's RIS format.
- `run.py` sets up a private environment in `~/.research-tracker/`, outside
  Dropbox, then starts the app on `127.0.0.1` only. Your settings (name and
  folders) are stored there too, so each computer can have Dropbox in a
  different place.
