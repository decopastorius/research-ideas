"""Declarative description of each section of a project.

Every section (hypotheses, papers, ...) is a table with a project_id column.
Forms, validation, listing and the automatic timeline entries are all driven
from these specs, so adding a field means adding one line here plus a column
in schema.sql.
"""
from dataclasses import dataclass, field

PROJECT_STATUSES = [
    "seed", "exploring", "active", "writing", "submitted", "published", "parked",
]
ROLES = ["owner", "editor", "viewer"]


@dataclass
class Field:
    name: str
    label: str
    type: str = "text"  # text | textarea | select | date | url | number | ref | checkbox
    choices: list = field(default_factory=list)
    required: bool = False
    ref: str = ""  # for type == "ref": the entity key it points to
    help: str = ""


@dataclass
class Entity:
    key: str            # URL segment and table name
    singular: str
    plural: str
    fields: list
    title_field: str    # used in lists and timeline messages
    order_by: str = "created_at DESC"
    blurb: str = ""

    def field(self, name):
        return next(f for f in self.fields if f.name == name)


ENTITIES = {
    e.key: e
    for e in [
        Entity(
            key="hypotheses", singular="Hypothesis", plural="Hypotheses",
            title_field="statement",
            order_by="CASE status WHEN 'open' THEN 0 ELSE 1 END, created_at DESC",
            blurb="Falsifiable claims this project is testing.",
            fields=[
                Field("statement", "Statement", "textarea", required=True),
                Field("rationale", "Rationale / prior evidence", "textarea"),
                Field("status", "Status", "select",
                      ["open", "supported", "refuted", "revised", "abandoned"]),
            ],
        ),
        Entity(
            key="experiments", singular="Experiment", plural="Experiments & results",
            title_field="title", order_by="date DESC, created_at DESC",
            blurb="What you tried, what happened, and what it means for a hypothesis.",
            fields=[
                Field("title", "Title", required=True),
                Field("hypothesis_id", "Tests hypothesis", "ref", ref="hypotheses"),
                Field("date", "Date", "date"),
                Field("method", "Method / setup", "textarea"),
                Field("result", "Result", "textarea"),
                Field("outcome", "Outcome", "select",
                      ["pending", "supports", "refutes", "inconclusive"]),
            ],
        ),
        Entity(
            key="papers", singular="Paper", plural="Papers of interest",
            title_field="title",
            order_by="CASE relevance WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END, created_at DESC",
            blurb="Reading list, with notes on why each paper matters here.",
            fields=[
                Field("title", "Title", required=True),
                Field("authors", "Authors"),
                Field("year", "Year"),
                Field("venue", "Venue / journal"),
                Field("doi", "DOI", help="e.g. 10.1145/3292500.3330701"),
                Field("url", "Link", "url"),
                Field("status", "Reading status", "select", ["to read", "reading", "read", "cited"]),
                Field("relevance", "Relevance", "select", ["medium", "high", "low"]),
                Field("notes", "Notes", "textarea"),
            ],
        ),
        Entity(
            key="collaborators", singular="Collaborator", plural="Collaborators",
            title_field="name", order_by="name COLLATE NOCASE",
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
            title_field="summary", order_by="date DESC, created_at DESC",
            blurb="Meetings, calls and email threads, with follow-ups.",
            fields=[
                Field("date", "Date", "date", required=True),
                Field("collaborator_id", "With", "ref", ref="collaborators"),
                Field("summary", "What was discussed", "textarea", required=True),
                Field("follow_ups", "Follow-ups", "textarea"),
            ],
        ),
        Entity(
            key="actions", singular="Next action", plural="Next actions & open questions",
            title_field="text",
            order_by="done, CASE WHEN due_date = '' THEN 1 ELSE 0 END, due_date, created_at",
            blurb="What to do next, and questions still unanswered.",
            fields=[
                Field("text", "Description", required=True),
                Field("kind", "Kind", "select", ["task", "question"]),
                Field("due_date", "Due", "date"),
                Field("done", "Done / answered", "checkbox"),
            ],
        ),
        Entity(
            key="opportunities", singular="Venue or grant", plural="Venues & funding",
            title_field="name",
            order_by="CASE WHEN deadline = '' THEN 1 ELSE 0 END, deadline",
            blurb="Target conferences, journals and funding calls, with deadlines.",
            fields=[
                Field("name", "Name", required=True),
                Field("kind", "Kind", "select", ["venue", "grant"]),
                Field("deadline", "Deadline", "date"),
                Field("url", "Link", "url"),
                Field("status", "Status", "select",
                      ["considering", "preparing", "submitted", "accepted", "rejected", "skipped"]),
                Field("notes", "Notes", "textarea"),
            ],
        ),
    ]
}

# Order sections appear on the project page.
SECTION_ORDER = [
    "actions", "hypotheses", "experiments", "papers",
    "collaborators", "discussions", "opportunities",
]
