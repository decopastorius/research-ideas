# Project template

Research Tracker copies everything in this folder (except this file) into each **new** project,
on the computer and on the phone. Edit, add or delete files and folders here to change what new
projects start with. Existing projects are never changed, unless you choose **Add missing template
parts** on a project's page in the desktop app (it only adds what's missing, never overwrites).

In text files (.md, .txt), these placeholders are filled in:

| Placeholder | Becomes |
|---|---|
| `{{title}}` | the project title |
| `{{key}}` | the project's folder name |
| `{{date}}` | the date the project was created (YYYY-MM-DD) |
| `{{name}}` | your name (from Settings) |

A file ending in `.link` becomes a link to the folder written inside it. `04_code.link` contains
`~/Code/{{key}}`, so each project gets a `04_code` link to its code repository in `~/Code`, kept
outside Dropbox. The desktop app makes the link. Create the repository itself there (for a CLIF
project, the new-clif-project scaffold with `--name <folder name>`; otherwise `git init`).

To stop using a template, empty this folder (don't delete it; the desktop app recreates the
default one if the folder is missing).
