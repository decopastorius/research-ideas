"""RIS import/export, the format EndNote uses to exchange references.

EndNote export: File > Export, output style "RefMan (RIS) Export".
EndNote import: File > Import, import option "Reference Manager (RIS)".
"""
import re

TAG_RE = re.compile(r"^([A-Z][A-Z0-9])  -(?: (.*))?$")
TYPE_FOR_KIND = {"journal": "JOUR", "conference": "CONF", "book": "BOOK", "report": "RPRT"}


def split_authors(authors):
    return [a.strip() for a in re.split(r";|\s+and\s+", authors or "") if a.strip()]


def decode_bytes(raw):
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def parse(text):
    """Parse RIS text into a list of paper dicts (title, authors, year, venue, doi, url, notes)."""
    records, rec, last = [], None, None
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        m = TAG_RE.match(line.rstrip())
        if not m:
            if rec is not None and last and line.strip():  # continuation of the previous tag
                rec[last][-1] += " " + line.strip()
            continue
        tag, value = m.group(1), (m.group(2) or "").strip()
        if tag == "TY":
            rec, last = {}, None
        elif tag == "ER":
            if rec is not None:
                records.append(rec)
            rec, last = None, None
        elif rec is not None:
            rec.setdefault(tag, []).append(value)
            last = tag
    papers = []
    for r in records:
        first = lambda *tags: next((r[t][0] for t in tags if r.get(t) and r[t][0]), "")
        title = first("TI", "T1", "CT", "BT")
        if not title:
            continue
        year = re.search(r"\d{4}", first("PY", "Y1", "DA") or "")
        doi = first("DO")
        doi = re.sub(r"^(https?://(dx\.)?doi\.org/|doi:\s*)", "", doi, flags=re.I)
        papers.append({
            "title": title,
            "authors": "; ".join(r.get("AU", []) + r.get("A1", [])),
            "year": year.group(0) if year else "",
            "venue": first("T2", "JO", "JF", "JA", "J2", "T3"),
            "doi": doi,
            "url": first("UR", "L2"),
            "notes": "\n".join(r.get("N1", [])),
        })
    return papers


def export(papers):
    out = []
    for p in papers:
        lines = ["TY  - JOUR", f"TI  - {p['title']}"]
        lines += [f"AU  - {a}" for a in split_authors(p.get("authors"))]
        for tag, key in (("PY", "year"), ("T2", "venue"), ("DO", "doi"), ("UR", "url")):
            if p.get(key):
                lines.append(f"{tag}  - {p[key]}")
        if p.get("notes"):
            lines.append("N1  - " + re.sub(r"\s*\n\s*", " ", p["notes"]))
        lines.append("ER  - ")
        out.append("\r\n".join(lines))
    return "\r\n\r\n".join(out) + "\r\n"
