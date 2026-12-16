# Research Tracker

A small app for keeping track of research ideas. It runs on your own computer
and keeps everything as plain files in **Dropbox**, so your projects sync across
your computers and can be shared one project at a time. There's no server, no
database and no account to manage. A [phone app](#phone-app) works with the
same files.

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
2. **Put this folder in your home folder** (Finder: Go › Home), not in Documents, Desktop,
   Downloads or Dropbox: macOS doesn't let programs started at login read those folders.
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

## Phone access without the phone app

The Dropbox app on your phone also lets you read your projects and add notes on
the go. For the full experience, see [Phone app](#phone-app) below.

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

## Phone app

The `mobile/` folder is a separate phone version of Research Tracker. It's a web
page you add to your home screen, and it works directly with the same files in
your Dropbox, so no computer needs to be switched on. It has:

- **Quick capture** on the home screen. Type a note, tap what it is (to do,
  question, work log, discussion, paper, hypothesis, analysis, new idea), pick
  the project and save. Typing `todo:`, `met:`, `paper:` and so on picks the
  type for you.
- **Your dashboard:** deadlines, next actions (tap the box to tick one off) and
  projects by stage.
- **Full projects:** view and edit every section, change the stage, log work,
  and see the timeline.
- **Inbox:** file notes that arrived as text files.
- **Search** across all projects.
- **Works offline:** recently viewed projects stay available. Changes you make
  without signal are saved on the phone and uploaded when you're back online.
  If someone else changed the same item in the meantime, both versions are
  kept, and the desktop app flags the conflict.

The page talks only to Dropbox. There's no server in between, and your
research never leaves your Dropbox.

### One-time setup (about 15 minutes)

**1. Publish the page.** It needs a secure (`https://`) address.

- *GitHub Pages (free if this repository is public):* make sure this code is on the
  repository's default branch. Then in the repository's **Settings → Pages**, set **Source** to
  **GitHub Actions**. The included workflow publishes `mobile/` to
  `https://<your-github-username>.github.io/<repository-name>/`. Only the
  app's code becomes public; your research stays private in Dropbox.
- *Keeping the repository private:* GitHub Pages on a private repository needs
  a paid plan. Instead, you can drag the `mobile` folder onto
  <https://app.netlify.com/drop> (free) or use Cloudflare Pages. Either gives
  you an `https://` address.

**2. Register the app with Dropbox.** This lets the page reach your files.

1. Go to <https://www.dropbox.com/developers/apps> and click **Create app**.
   Choose **Scoped access** and **Full Dropbox**, and give it a name, e.g.
   "Research Tracker (your initials)".
2. On the **Permissions** tab, tick `files.metadata.read`,
   `files.content.read` and `files.content.write`, then click **Submit**. Do
   this before anyone signs in.
3. On the **Settings** tab:
   - Under **OAuth 2 › Redirect URIs**, add the exact page address from step
     1, including the trailing `/`.
   - Set **Allow public clients (Implicit Grant & PKCE)** to **Allow**.
   - Copy the **App key**. You don't need the App secret, and you shouldn't
     use it.
4. To let collaborators use your copy, click **Enable additional users** on the
   Settings tab. Up to 50 people can use it without Dropbox's production
   review.

**3. Open it on your phone.**

1. Open the page address in Safari (iPhone) or Chrome (Android). Paste the app
   key when asked and tap **Connect Dropbox**.
2. Add it to your home screen. On iPhone: **Share → Add to Home Screen**. On
   Android: **⋮ → Add to Home screen**.
3. **On iPhone,** the home-screen app keeps its own storage, separate from
   Safari, so open it and sign in once more. If the normal sign-in doesn't
   return to the app, use **"Sign in with a code"**: approve in Dropbox, copy
   the code it shows, and paste it in.
4. In **Settings**, check that the project folder matches where your projects
   are in Dropbox. The default is `/Research Projects`, a folder at the top of
   your Dropbox. Shared project folders can be added as extra lines.

To set up another device or a collaborator, use the **setup link** in the
app's Settings. It fills in the app key and folders; they then sign in with
their own Dropbox account.

To try the app on a computer before publishing it, run
`python3 -m http.server 8000 --directory mobile` and open
<http://localhost:8000/>. Add that address as a Dropbox redirect URI too.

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

### SR&ED claim summary (for filling in T661)
**Settings › SR&ED claim summary**: choose the tax year and the projects you'll claim, and it makes
a Word document (and PDF) in `SR&ED summaries/`: SR&ED hours in total and as a share of all research
hours, by project, by activity (overall and per project), by month and by week; a **Before you file**
checklist (suggestions not yet reviewed, reconstructed entries, entries without times); and for each
project the T661 Part 2 entries: title, start and completion dates, a suggested field of science,
lines 242, 244 and 246 with word counts against CRA's limits, and the evidence types on record for
lines 270-277. First, every entry still without an activity gets its most likely one. The evidence
itself stays in each project's folder, for an audit.

**The SR&ED narrative drafts itself.** For a project marked as SR&ED, empty *Technological
uncertainty*, *Work performed* and *Advancements* fields are filled with drafts from its records
(objective, papers, hypotheses and their outcomes, analyses and results, the year's work by quarter
and activity), marked as drafts on the Edit page. An untouched draft keeps up with the records;
once you change it, it's yours and never overwritten, and the summary uses your wording.

### Checking projects, and merging two that are one
**Settings › Check projects** lists every project with its Dropbox folder, its Outlook folder and
its time entries, flags projects whose names suggest they're the same, and lists folders not
tracked yet and Outlook folders not linked. **Merge** moves everything Research Tracker keeps for
one project (time entries, emails, discussions, papers, hypotheses, notes, its Outlook link, the
earlier start date, any fields the other lacks) into the one you keep; entries keep their identity,
so the Outlook calendar isn't disturbed. Its Dropbox folder, with your files, is moved into the kept
project's folder as a subfolder, or set aside in `_Merged projects/`; nothing is deleted. Keep the
project whose folder holds your real files.

### Reconstructing earlier work
For work done before Research Tracker watched a project (this year's, or a folder you've just
added), open the project and choose **Reconstruct earlier work**. It rebuilds the record from
sources with real dates: Dropbox's **version history** (every saved version of every file in the
project folder; kept 180 days on most paid plans, longer on some) and the **commits** in its code
repositories. Saves and commits become work sessions, as live file activity does: one covered by
an entry of yours adds a line *Files (from file history): …* to it, any other becomes a time entry
marked *reconstructed from file history*, with an activity suggested from the folders, to check.
The period defaults to 1 January (or the project's start) until the app began watching it.

Run it again any time (**Rebuild**): it removes the reconstructed entries you haven't edited and
rebuilds them. The first time, the Mac app asks for its own Dropbox access (Settings › *Dropbox for
the Mac app*: approve in Dropbox, paste the code it shows). Only names and dates are read.

### Projects that started before Research Tracker
A project's **Started** date (on its Edit page, also on the phone) can be set to any earlier day.
The app keeps the date the project was added separately, and notes the change on the timeline, so
the records stay honest about what was written when. The SR&ED project plan shows both.

### Project template (your folder structure)

Every new project, made on the computer or the phone, starts with the folders and starter files
in `_Project template`, inside your first project folder (e.g. `/Projetos/Current/_Project template`).
The default follows the ketamine project's layout:

```
01_protocol/          study brief, protocol and SAP versions, decision_log.md
02_literature/        PDFs and LITERATURE_INDEX.md
03_synthetic_data/    synthetic development data only
04_code               link to the code repository in ~/Code/<project folder name>
05_sandbox/           dated explorations (synthetic data only)
06_results/           aggregate results, one folder per run
07_SRED_documentation/  T661 lines 270–277, records/ (lab notebook, minutes, progress reports),
                        references/, and Research Tracker/ (the app's Word/PDF documents)
08_admin/             ethics/, agreements/, funding/
README.md, TODO.md, CLAUDE.md   layout and rules, open work, instructions for AI assistants
```

- **Change it** by editing `_Project template` in Dropbox: add, remove or rewrite anything. Text files
  can use `{{title}}`, `{{key}}` (folder name), `{{date}}` and `{{name}}`. Its
  `_About this template.md` explains the details. Empty the folder to start projects bare.
- **Code stays out of Dropbox.** `04_code.link` holds `~/Code/{{key}}`; the desktop app turns it into
  a link. Create the repository there yourself (for a CLIF project, the new-clif-project scaffold
  with `--name <folder name>`; otherwise `git init`); the project page reminds you until it exists.
  Commits and file saves in the linked repository count as file activity (only files git tracks or
  would add, so ignored outputs and data are never looked at).
- **Existing projects** are never changed on their own. A project's page shows **Add missing
  template parts** when some are missing; it adds only what's missing and never overwrites.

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

## SR&ED evidence (CRA form T661)

Tick **SR&ED project** when editing a project, on your phone or computer. You
can also record its objectives and the three T661 narratives: technological
uncertainty (line 242), work performed (line 244) and advancements (line 246).

**Time tracking.** Log time against the CRA activity types: Study Design,
Experimentation, Enrollment, Data Collection, Testing, Data Analysis,
Statistical/Mathematical Modeling, Preliminary Results and Conclusions. On the
phone, choose **Work log**, pick the activity and tap **Start timer**. A bar
shows the running timer (it survives closing the app); tap **Stop** to record
the time. You can also enter start and end times, or hours, when logging work.
Time sheets are produced from these entries, so there's nothing to type into a
spreadsheet.

**Documents.** The desktop app writes Word and PDF evidence into
`<project>/SR&ED/<year>/` (in a project with its own SR&ED folder, such as `07_SRED_documentation`,
in `07_SRED_documentation/Research Tracker/<year>/`). It does this whenever you open its dashboard, or
when you click **Generate documents** on a project:

| Line | Document |
|---|---|
| 270 | Project plan (as of a date): objectives, uncertainty, hypotheses, planned analyses, data resources |
| 271 | Time sheet for the year: hours by activity and by month, and every entry with start/end times |
| 272 | Design of each analysis (as of a date): hypothesis, data source, cohort, model |
| 273 | Project records for the year: the dated notebook of all work and changes |
| 276 | Monthly progress report: effort by activity, work done, meeting minutes, analyses, milestones |
| 277 | Results of each analysis (as of a date): protocol, results, conclusion |
| — | Evidence index for the year: everything above, plus your own files assigned to lines |

Documents marked "as of a date" are snapshots. When the content changes, a new
dated file is added and earlier versions are never overwritten. A monthly
report can still be updated until the 10th of the following month, then it is
frozen. Use **Assign project files** to tag your own documents (protocols,
notebooks, reports) with the lines they support. The phone shows the same
evidence summary and opens the generated PDFs from Dropbox.

Whether work qualifies for SR&ED, and how to present it, is for your SR&ED
preparer to judge. The app makes sure the evidence exists, is dated and is
organised by line.

## Outlook (without connecting the app to your organization's account)

### Emails into a project
1. In Outlook for Mac, keep a mail folder per project.
2. Drag that folder from Outlook's sidebar into the project's `Correspondence` folder in
   Dropbox (create it if needed). Outlook saves it as an `.mbox` file. Single emails
   (`.eml`/`.msg`) work too.
3. The desktop app reads it the next time it opens, or when you click **Import emails**.
   It records each email's **date and time, subject, sender and recipients** (never the
   message), groups replies into one Discussion per conversation, links known collaborators
   by email address, and deletes the export afterwards. You can turn deletion off in
   Settings.

Re-exporting the same folder later is fine: emails already recorded are recognised and skipped.
Exports that changed in the last two minutes are left until Outlook has finished writing them.

### One flow for all project folders (recommended)
One Power Automate flow reads every folder under *Inbox › 1 Projects* in Outlook (through its "Send
an HTTP request" action) and saves what it finds (date, subject, people, first lines) in
`_Outlook emails/` in your first project folder; a nightly copy picks up older emails of a folder
you've just added. Research Tracker links each Outlook folder to its project by name, or by the
project's **Outlook folder** (on its Edit page); folders it can't match are listed on the dashboard
to **Link** (their emails wait until then) or mark as not a project. A new project then only needs
its folder in Outlook. Steps: Settings › *How to set up a flow*. Adding an existing folder as a
project also reconstructs its earlier work in the background.

### Log emails with Power Automate, one flow per project (works with New Outlook)
Keep moving emails into a project's folder in Outlook. A Power Automate flow (one per project folder)
writes the email's date, subject and people, never the message, as a small text file into the
project's `Log email` folder in Dropbox. Within a few minutes the desktop app turns it into a 15-minute
time entry at the time the email was received (or sent, for your own; emails of one conversation
within 15 minutes of each other share an entry, so moving a batch at once is fine), adds it to the project's Discussions, and deletes the file. **Settings › How to set up a flow**
(or *Log emails from an Outlook folder* on a project's page) gives the steps, with the project's
Dropbox path and the exact text to paste. If your organization doesn't allow Outlook and Dropbox in
one flow, the page explains the OneDrive alternative.

**Every email in the folder counts.** Each gets a time entry (old emails included, each only once),
and a suggested topic (Planning, Methods, Data, Analysis, Results, Conclusions, Manuscript, Ethics
and admin, Meeting) with the matching SR&ED activity filled in, from the subject and, if the flow
sends it, the first lines of the email (Planning/Methods, i.e. Study Design, when nothing points
elsewhere). Check it, as with any entry: CRA treats manuscript writing
and administration as not SR&ED, so those are suggested as Not SR&ED. The suggestion uses simple
keyword rules on this computer; the email text is never stored.

**No double counting.** Email entries are a 15-minute estimate. When one overlaps time you
recorded yourself (timer, manual entry, calendar, or work logged from file activity), it's removed
and the email is added to that entry's description instead ("- Email 10:05: Subject (with …;
topic …)"), noted in the entry's change history; your entry's times aren't changed. Email entries
that overlap each other are merged into one. Email entries you've edited count as yours and are
never removed. This is checked every couple of minutes and whenever you log or correct time.

### Your time in the Outlook calendar with Power Automate (New Outlook)
The app keeps a list of changes in `_Time for Outlook.json` in your first project folder: time
entries to create in Outlook (new ones from the last 60 days), to update (edited) and to delete.
One flow (for all projects) does exactly that twice a day and leaves a receipt per event in
`_Outlook ids/` (the Outlook event's id), which the app reads, so each run only gets what changed
since the last one, and a day without changes is a run of a few seconds. The flow runs in
Microsoft's cloud (no VPN, laptop on or off), but skips a run while the Mac app hasn't yet read the
previous run's receipts, so a laptop that was off never causes duplicates; changes catch up once
it's on again. Entries older than 60 days
that are already in Outlook stay there. Steps: Settings › *How to set up a flow* › **Your time in
the Outlook calendar**. Use that calendar only for this.

### Gmail and Google Calendar (works with New Outlook)
New Outlook for Mac can't be automated, so emails and your time calendar go through Gmail instead,
using a small script in your own Google account. Set it up once from **Settings › Gmail and Google
Calendar › Set up** (about 5 minutes; the page walks you through it and gives you the script with
your key filled in).

- **Log an email:** forward it, from Outlook on any device, to `you+<project folder name>@gmail.com`
  (each project's page shows its address; save them as contacts). Within about 5 minutes it becomes
  a 15-minute time entry at the time the original email was received (emails of one conversation
  within 15 minutes of each other share an entry) and joins the project's Discussions, with the original sender, recipients, date
  and subject read from the forwarded email's header lines. The message text is never passed on.
  In Gmail the email is archived under the label "Research Tracker".
- **Your time in a calendar:** your time entries from the last 60 days are kept in a Google calendar
  called *SR&ED time*, updated within minutes when you log or correct time. Add your Gmail account to
  New Outlook (Settings › Accounts) to see it in Outlook, on the Mac, the web and your phone.

The script answers only requests carrying the key in your copy of it, which only this computer has.
Its address and key stay in this computer's settings, outside Dropbox. Don't share either.

### Log an email as time (legacy Outlook for Mac)
1. Pick a mail folder in your work account to hold the logging folders: an existing one such as
   `Inbox/1 Projects`, or a new one.
2. In Research Tracker **Settings**, enter its name or path under **Outlook mail folder for logging
   emails**.
3. Within a few minutes the app adds a subfolder named after each current project (stages seed to
   submitted). It reads only the folders it made itself (it knows them by Outlook's folder id, so
   renaming one is fine); your own folders there are never read. If you already have a folder with
   a project's name, the app's is called "<project> (log time)".

Move or drag an email into the app's folder for the project, from the Mac, the web or your phone. While Outlook
is open on the Mac, within about 5 minutes the app:
- adds a **15-minute time entry** at the time the email was received (or sent, for your own; emails
  of one conversation within 15 minutes of each other share an entry), titled "Email: subject", with the people involved and
  no activity yet: classify it and adjust the times as for any entry;
- adds the email to the project's **Discussions**, in its conversation.

Only the date and time, subject, sender and recipients are read, never the message itself. The
email stays where you put it, and is logged only once (also if the same email later arrives in an
exported folder). **Sync with Outlook now** on the dashboard checks at once.

### Your tracked time into Outlook

**Legacy Outlook for Mac (recommended):** the Mac app writes each time entry straight into a
calendar in your Outlook, and updates or removes the event when you correct or delete the entry.
Because the calendar belongs to your work account, it syncs to Outlook on the web and your phone.
Entries made on the phone are picked up within a few minutes while the Mac app runs.
1. In Outlook, go to Calendar, right-click your work account in the sidebar, choose **New Calendar**,
   and name it, e.g. `SR&ED time` (under your work account, not "On My Computer").
2. In Research Tracker, open **Settings** and enter that exact name under
   **Outlook calendar for your time**. Save.
3. The first time, macOS asks whether Terminal may control Microsoft Outlook: choose **Allow**.
   (If you clicked Don't Allow: System Settings › Privacy & Security › Automation › Terminal ›
   turn on Microsoft Outlook.)

It syncs every few minutes while Outlook is open (Outlook is never opened for this), and right after
you log or edit time. The dashboard shows when it last synced, any problem, and a **Sync with
Outlook now** button. Only events it created itself, in that calendar, are ever changed. This uses
Outlook's scripting support, which "New Outlook" doesn't have.

**Other ways:** every time entry (timer, work log, corrections) is also kept as a calendar in
`_Time tracking.ics`, in your first project folder. Both apps update it.

**Automatic, by subscribing (once), where your organization allows it:**
1. In Dropbox, find `_Time tracking.ics`, choose **Share → Copy link**.
2. In the copied link, change the `dl=0` at the end to `dl=1`.
3. In Outlook on the web, open **Calendar → Add calendar → Subscribe from web**, paste the
   link, and name it e.g. "Research time". It also appears in Outlook for Mac.

Outlook refreshes subscribed calendars on its own schedule, usually within a few hours.
Anyone with the link could see your time entries, so don't share it. Some organizations block
subscribing to outside calendars; if yours does, use batches.

**Batches:** on the desktop dashboard, **Add N new time entries to Outlook** downloads a file
with only the entries not sent before. Open it with Outlook (right-click › Open With ›
Microsoft Outlook).

## Activities chosen for you
Start the timer (or log time) without choosing an activity ("Decide for me", the default) and
Research Tracker suggests one, about 30 minutes after the entry ends, from what you actually did:
the folders and files you worked on and how often you saved them, what your code changes do (the
identifiers on the lines you added, in code files only; data files are never opened), commit
messages, the topics of emails folded into the entry, and your own note. Reading and annotating
papers is Study Design; cohort-building code is Data Collection; models are Statistical/Mathematical
Modeling; tests on synthetic data are Testing; figures and tables are Preliminary Results;
manuscripts and admin are Not SR&ED, and so on. With nothing recorded, it goes by what you've
mostly been doing on that project lately.

- The suggestion shows on the timeline with its reason and confidence, marked **to check**.
  Confirm it (one at a time or in a batch), or pick another activity with **Edit**: an activity
  you choose is never changed again.
- A mixed entry (say an hour of reading, then two of cohort code) is split by activity: the app's
  own entries automatically, yours with one click (**Split it like this**).
- Each correction teaches it (more strongly for that project); **Settings › Activity suggestions**
  shows how often its suggestions were right, what it has learned, and a switch to confirm
  high-confidence suggestions for you after a day (off until you've seen they're reliable).
- The SR&ED time sheet explains the method and counts entries chosen by you, suggested and
  confirmed, confirmed automatically, and not yet reviewed (marked †).

## More than one computer
Install Research Tracker on each Mac you use; they share everything through Dropbox, including the
running timer (start it on one, stop it on another, or on the phone) and the menu bar icon. Only
one computer should do the automatic work (file activity, email logging, the calendar flow's
changes, SR&ED documents): on every other one, open **Settings** and untick **This is my main
computer**. Work you do on the other computer is still recorded: its files sync through Dropbox and
the main computer picks them up, at their real save times, when it's on.

## Time tracking and file activity

**Timer first.** On the phone's home screen, pick the project and tap **▶ Start**. The clock
starts at once and a panel asks what you're working on and which activity it is: one of the
SR&ED activities, **Not SR&ED**, or **Decide later**. Tap the timer bar to change either while
it runs. **Stop** asks for the activity if you haven't chosen one. The confirmation has an
**Edit** link, and **Time today** on the home screen lists today's entries; tap one to correct
it. Corrections are recorded in the entry's history.

**One timer, everywhere.** The running timer is shared through Dropbox (`_Running timer.json`):
start it on the phone and stop it on the Mac, or the other way round. On the Mac, use **Start timer**
on the dashboard; a timer bar on every page shows what's running, with **Stop**.

**Menu bar icon (Mac).** While Research Tracker runs in the background, a ⏱ in the menu bar shows the
running time and activity. Its menu opens the timer, stops it (asking for the activity if needed),
starts a new one, opens the app, or checks for updates.

**File activity (Mac app).** While the desktop app runs, macOS tells it about every save the moment
it happens, so each save is recorded at its real time (three saves of a figure are three events).
A check every 15 minutes (published and parked projects every 3 hours) is the safety net. Saves made
while the laptop was asleep or off, or on another computer, are filled in from Dropbox's version
history after a gap and once a day for the day before (this needs the Mac app's Dropbox access,
Settings › *Dropbox for the Mac app*). It records
every file you save inside each project's folders, and every commit in git repositories
inside them (including the code repository `04_code` links to). Opening a Word, Excel or
PowerPoint document counts too, even without saving: Office keeps a hidden `~$` file next to it
while it's open. (Other programs, such as PDF readers, leave no trace when they only open a file.)
**Daily work log.** For each day with time entries or file activity, the app keeps
`07_SRED_documentation/records/lab_notebook/YYYY-MM-DD_work-log.md` (or `Reading notes/` in projects
without that folder): each time entry with its times, activity, hours and description, and under it
the files **created**, **changed** or **opened** and the commits made during it (with 15 minutes'
slack either side), as links. Activity with no time entry is listed separately. It's rewritten when
entries are added or corrected (for the last 7 days), so it always matches the time records; don't
edit it, and write your own thoughts in your own lab-notebook entry. Together with the reading
notes it gives the lab notebook (T661 line 273) a dated, contemporaneous record of what was done.

**Reading notes from PDFs.** When you save a PDF in a project folder after highlighting or
commenting (Preview, Acrobat and most readers save as you go or when you close it), the app copies
the new highlights, with the highlighted text, and comments into that day's
`07_SRED_documentation/records/lab_notebook/YYYY-MM-DD_reading-notes.md` (or
`Reading notes/` in projects without that folder), under the paper's name, with page numbers and
times. Each note is copied once; the app only adds to these files, so you can write in them too.
The saves themselves count as activity, so reading-and-annotating time shows up as a work session.
It records names, times and commit messages only. Then:
- each time entry shows the files and commits made during it (15 minutes' slack either side),
  and the SR&ED time sheet and project records list them as evidence;
- saves less than an hour apart form a work session. About 30 minutes after it ends:
  - **if one of your time entries covers it,** a line `Files (from file activity): created …;
    changed …; opened …; commits …` is written into that entry's description (noted in its change
    history; your times aren't changed);
  - **if none does,** a time entry is made for it: from when a Word/Excel/PowerPoint document was
    opened, or else 15 minutes before the first save (a save ends a stretch of work), to the last
    save, never reaching back into an entry of yours; with the files in its description and an activity suggested from where they are
    (`01_protocol`, `02_literature` → Study Design, `03_synthetic_data` → Data Collection, `04_code`
    and commits → Data Analysis, `05_sandbox` → Experimentation, `06_results` → Preliminary Results,
    `07_SRED_documentation`, `08_admin`, manuscripts → Not SR&ED; otherwise Study Design). It grows
    if the session goes on. Check its activity like any entry; delete it if it wasn't real work
    (it won't come back); once you edit it, it's yours and is left alone. If you later record time
    that covers it, it's folded into your entry.

The log is kept in each project's `activity` folder. The app's own folders, hidden files and tool
folders (`.git`, `node_modules`, `renv`, …) are ignored.

**Start at login (Mac).** Double-click **Start at login (Mac).command** once, and Research
Tracker runs in the background whenever you're logged in, recording file activity. Open it
any time at <http://127.0.0.1:5151> or with **Start Research Tracker.command**. At login a
Terminal window may flash up and close: the app is started through Terminal because macOS gives it
Terminal's access to Dropbox (a program started directly at login can't read Dropbox). To undo
it, double-click **Stop starting at login (Mac).command**.

## Updates

The Mac app updates itself from GitHub: each time it starts, and every six hours while it runs
in the background. It downloads only what changed, installs anything new the update needs, and
restarts in a few seconds. The first update turns a downloaded ZIP folder into a git checkout
(git must be installed; it comes with Apple's command line developer tools). **Settings** shows
the installed version and when it last updated.

To turn automatic updates off, run `touch ~/.research-tracker/no-auto-update` in Terminal
(delete that file to turn them back on). The phone app updates by itself whenever it's opened.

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
- `mobile/` is the phone app: plain JavaScript modules, no build step.
  `mobile/schema.js` is generated from `entities.py` by
  `python -m research_tracker.schema`, and a test fails if it's out of date.
  `tests/mobile_e2e.js` runs the phone app in a simulated iPhone against a
  simulated Dropbox, and `tests/test_mobile.py` checks with the desktop code
  that everything the phone wrote reads back correctly. That test needs Node.js
  with Playwright and is skipped otherwise.
- `run.py` sets up a private environment in `~/.research-tracker/`, outside
  Dropbox, then starts the app on `127.0.0.1` only. Your settings (name and
  folders) are stored there too, so each computer can have Dropbox in a
  different place.
