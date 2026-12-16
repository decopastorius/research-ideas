"""Declarative description of each section of a project.

Every section (hypotheses, papers, ...) is a sub-folder of the project folder
holding one Markdown file per item. Forms, validation, listing, storage and the
automatic timeline entries are all driven from these specs, so adding a field
means adding one line here.

Short fields are stored in the file's front matter; `textarea` fields are
stored as `## Label` sections in the body, so the files stay readable.
"""
from dataclasses import dataclass, field

PROJECT_STATUSES = [
    "seed", "exploring", "active", "writing", "submitted", "published", "parked",
]


@dataclass
class Field:
    name: str
    label: str
    type: str = "text"  # text | textarea | select | date | url | number | ref | checkbox
    choices: list = field(default_factory=list)
    required: bool = False
    ref: str = ""  # for type == "ref": the entity key it points to
    help: str = ""


def make_sort(spec):
    """Build a sort function from a declarative spec (shared with the phone app, see schema.py).

    dated:  newest `field` first (ties: newest created)
    due:    soonest `field` first, undated last; optionally items with `first` set go last
    ranked: by position of `field` in `order` (others last), newest created first within a rank
    alpha:  by `field`, case-insensitive
    """
    kind, fld = spec["type"], spec["field"]
    if kind == "dated":
        return lambda items: sorted(
            items, key=lambda i: (i.get(fld) or "", i.get("created", ""), i.get("id", "")), reverse=True)
    if kind == "due":
        def sort(items):
            items = sorted(items, key=lambda i: i.get("created", ""))
            items = sorted(items, key=lambda i: (not i.get(fld), i.get(fld) or ""))
            return sorted(items, key=lambda i: bool(i.get(spec["first"]))) if spec.get("first") else items
        return sort
    if kind == "ranked":
        rank = {v: n for n, v in enumerate(spec["order"])}
        return lambda items: sorted(
            sorted(items, key=lambda i: i.get("created", ""), reverse=True),
            key=lambda i: rank.get(i.get(fld), len(rank)))
    if kind == "alpha":
        return lambda items: sorted(items, key=lambda i: (i.get(fld) or "").lower())
    raise ValueError(f"unknown sort type {kind}")


@dataclass
class Entity:
    key: str            # folder name and URL segment
    singular: str
    plural: str
    fields: list
    title_field: str    # used in lists and timeline messages
    sort_spec: dict = None
    blurb: str = ""

    def __post_init__(self):
        self.sort = make_sort(self.sort_spec) if self.sort_spec else None

    def body_fields(self):
        return [f for f in self.fields if f.type == "textarea"]


ENTITIES = {
    e.key: e
    for e in [
        Entity(
            key="actions", singular="Next action", plural="Next actions & open questions",
            title_field="text", sort_spec={"type": "due", "field": "due_date", "first": "done"},
            blurb="What to do next, and questions still unanswered.",
            fields=[
                Field("text", "Description", required=True),
                Field("kind", "Kind", "select", ["task", "question"]),
                Field("due_date", "Due", "date"),
                Field("done", "Done / answered", "checkbox"),
            ],
        ),
        Entity(
            key="hypotheses", singular="Hypothesis", plural="Hypotheses",
            title_field="statement", sort_spec={"type": "ranked", "field": "status", "order": ["open", "revised"]},
            blurb="Falsifiable claims this project is testing.",
            fields=[
                Field("statement", "Statement", required=True),
                Field("status", "Status", "select",
                      ["open", "supported", "refuted", "revised", "abandoned"]),
                Field("rationale", "Rationale / prior evidence", "textarea"),
            ],
        ),
        Entity(
            key="datasets", singular="Dataset", plural="Datasets & data access",
            title_field="name", sort_spec={"type": "ranked", "field": "access_status", "order": ["data received", "approved", "submitted", "applying", "identified"]},
            blurb="Databases you use or need, and where each access application and ethics approval stands.",
            fields=[
                Field("name", "Name", required=True),
                Field("custodian", "Custodian / provider"),
                Field("access_status", "Access", "select",
                      ["identified", "applying", "submitted", "approved", "data received", "expired", "declined"]),
                Field("application_date", "Application submitted", "date"),
                Field("access_expires", "Access expires", "date"),
                Field("ethics", "Ethics approval (REB/IRB #)"),
                Field("ethics_expires", "Ethics expires", "date"),
                Field("location", "Where the data lives",
                      help="A path, server or research environment, not the data itself. Many data-use "
                           "agreements forbid copying data to cloud storage such as Dropbox."),
                Field("documentation", "Documentation / data dictionary", "url"),
                Field("variables", "Key variables & linkage", "textarea"),
                Field("notes", "Notes", "textarea"),
            ],
        ),
        Entity(
            key="analyses", singular="Analysis", plural="Analyses & results",
            title_field="title", sort_spec={"type": "dated", "field": "date"},
            blurb="Each analysis: the cohort, the model, where the code is, and what the result means for a hypothesis.",
            fields=[
                Field("title", "Title", required=True),
                Field("hypothesis_id", "Tests hypothesis", "ref", ref="hypotheses"),
                Field("dataset_id", "Dataset", "ref", ref="datasets"),
                Field("date", "Date", "date"),
                Field("status", "Status", "select", ["planned", "in progress", "done"]),
                Field("outcome", "Outcome", "select", ["pending", "supports", "refutes", "inconclusive"]),
                Field("code", "Code / output location"),
                Field("cohort", "Cohort & inclusion criteria", "textarea"),
                Field("method", "Exposures, outcomes & model", "textarea"),
                Field("result", "Result", "textarea"),
            ],
        ),
        Entity(
            key="papers", singular="Paper", plural="Papers of interest",
            title_field="title", sort_spec={"type": "ranked", "field": "relevance", "order": ["high", "medium", "low"]},
            blurb="Reading list, with notes on why each paper matters here.",
            fields=[
                Field("title", "Title", required=True),
                Field("authors", "Authors", help="Separate authors with semicolons"),
                Field("year", "Year"),
                Field("venue", "Journal / venue"),
                Field("doi", "DOI", help="e.g. 10.1093/aje/kwab123"),
                Field("url", "Link", "url"),
                Field("status", "Reading status", "select", ["to read", "reading", "read", "cited"]),
                Field("relevance", "Relevance", "select", ["medium", "high", "low"]),
                Field("notes", "Notes", "textarea"),
            ],
        ),
        Entity(
            key="collaborators", singular="Collaborator", plural="Collaborators",
            title_field="name", sort_spec={"type": "alpha", "field": "name"},
            blurb="People involved in, or worth approaching about, this project.",
            fields=[
                Field("name", "Name", required=True),
                Field("affiliation", "Affiliation"),
                Field("email", "Email"),
                Field("expertise", "Expertise"),
                Field("status", "Status", "select",
                      ["potential", "contacted", "interested", "active", "declined", "former"]),
                Field("notes", "Notes", "textarea"),
            ],
        ),
        Entity(
            key="discussions", singular="Discussion", plural="Discussions",
            title_field="topic", sort_spec={"type": "dated", "field": "date"},
            blurb="Meetings, calls and email threads, with follow-ups.",
            fields=[
                Field("topic", "Topic", required=True),
                Field("date", "Date", "date", required=True),
                Field("collaborator_id", "With", "ref", ref="collaborators"),
                Field("summary", "What was discussed", "textarea"),
                Field("follow_ups", "Follow-ups", "textarea"),
            ],
        ),
        Entity(
            key="opportunities", singular="Venue or grant", plural="Venues & funding",
            title_field="name", sort_spec={"type": "due", "field": "deadline"},
            blurb="Target journals, conferences and funding calls, with deadlines.",
            fields=[
                Field("name", "Name", required=True),
                Field("kind", "Kind", "select", ["journal", "conference", "grant"]),
                Field("deadline", "Deadline", "date"),
                Field("url", "Link", "url"),
                Field("status", "Status", "select",
                      ["considering", "preparing", "submitted", "accepted", "rejected", "skipped"]),
                Field("notes", "Notes", "textarea"),
            ],
        ),
    ]
}

SECTION_ORDER = list(ENTITIES)

# Not a page section: one file per timeline entry, so collaborators never edit the same file.
# --------------------------------------------------------------------------- SR&ED (CRA form T661)

# Evidence lines on T661 that this app produces records for.
SRED_LINES = {
    "270": "Project planning documents",
    "271": "Records of resources allocated to the project, time sheets",
    "272": "Design of experiments",
    "273": "Project records, laboratory notebooks",
    "276": "Progress reports, minutes of progress meetings",
    "277": "Test protocols, test data, analysis of test results, conclusions",
}

# Types of SR&ED work a time entry can be classified as.
SRED_ACTIVITIES = [
    "Study Design", "Experimentation", "Enrollment", "Data Collection", "Testing", "Data Analysis",
    "Statistical/Mathematical Modeling", "Preliminary Results", "Conclusions",
]

# Time you deliberately mark as not SR&ED work (kept out of the SR&ED totals).
NON_SRED = "Non-SR&ED"

# Which evidence line(s) each kind of record supports.
SECTION_SRED_LINES = {
    "actions": ["270"], "hypotheses": ["270", "272"], "datasets": ["271"], "analyses": ["272", "277"],
    "discussions": ["276"], "timeline": ["271", "273"],
}

TIMELINE = Entity(
    key="timeline", singular="Timeline entry", plural="Timeline", title_field="text",
    sort_spec={"type": "dated", "field": "date"},
    fields=[
        Field("date", "Date", "date"),
        Field("kind", "Kind", "select", ["work", "milestone", "note", "change", "discussion", "analysis"]),
        Field("by", "By"),
        Field("hours", "Hours", "number"),
        Field("auto", "Automatic", "checkbox"),
        Field("activity", "SR&ED activity", "select", [""] + SRED_ACTIVITIES + [NON_SRED]),
        # "auto": suggested by Research Tracker from the work recorded (classify.py), with the reason in
        # activity_why; empty: chosen by you. Confirming or editing an entry makes the activity yours.
        Field("activity_by", "Activity chosen by", "select", ["", "auto"]),
        Field("activity_why", "Why this activity"),
        # A suggested split of a mixed entry into activities (JSON list of [start, end, activity, reason]).
        Field("split_offer", "Suggested split"),
        Field("start", "Start time"),
        Field("end", "End time"),
        Field("source", "Source", "select", ["manual", "timer", "calendar", "activity", "email", "files", "reconstructed"]),
        Field("text", "Text", "textarea"),
        # Edits to a time entry are appended here (when, who, what changed), never silently overwritten.
        Field("history", "Change history", "textarea"),
    ],
)

# Fields of a time entry you can correct after the fact (each change is recorded in its history).
TIME_EDIT_FIELDS = ["date", "activity", "start", "end", "hours", "text"]

# Fields whose changes get an automatic timeline entry.
STATUS_FIELDS = ("status", "outcome", "done", "access_status")
MILESTONE_VALUES = {"supported", "refuted", "supports", "refutes", "accepted", "approved", "data received"}
