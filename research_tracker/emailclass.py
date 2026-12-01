"""Suggest what an email was about, from its subject and the first lines of its text.

Keyword rules (English and Portuguese), not a language model: quick, private (runs on this
computer, nothing is sent anywhere) and predictable. Each topic maps to the CRA activity type that
time spent on it usually falls under; the suggestion is written into the time entry for you to
check. The email text itself is never stored, only the suggested topic.
"""
import re

from .entities import NON_SRED

# (topic, SR&ED activity, keywords). Earlier topics win ties.
TOPICS = [
    ("Analysis", "Data Analysis",
     r"analys[ie]s|anális|regression|regress|cox|hazard|odds ratio|model(l)?ing|modelo|propensity|weighting|imputation|"
     r"sensitivity analys|subgroup|statistic|estat[ií]stic|p-?value|confidence interval|bootstrap|\bcode\b|script|"
     r"\br\b script|python|sas\b|stata|output|tables? \d|figure|plot|gráfico"),
    ("Results", "Preliminary Results",
     r"results?|resultado|findings|preliminary|estimates?|effect size|hr\b|\bor\b|incidence|prevalence|cohort size|"
     r"counts?\b|flow ?chart|strobe"),
    ("Data", "Data Collection",
     r"\bdata\b|dados|dataset|database|extract(ion)?|linkage|variables?|variáve|data dictionary|cleaning|"
     r"\bclif\b|ices|cihi|ehr|chart review|abstraction|access request|data access|sharing agreement|dsa\b|transfer"),
    ("Methods", "Study Design",
     r"method|método|protocol|protocolo|\bsap\b|analysis plan|design|desenho|target trial|emulation|exposure|"
     r"outcome definition|definition|inclusion|exclusion|criteria|critérios|cohort definition|confound|bias|"
     r"sample size|power calculation|hypothes[ie]s|hipótese"),
    ("Planning", "Study Design",
     r"plan(ning)?|planej|aims?\b|objectives?|objetivo|proposal|proposta|idea|ideia|scope|timeline|cronograma|"
     r"next steps|kick-?off|brainstorm|feasibility|viabilidade"),
    ("Conclusions", "Conclusions",
     r"conclusion|conclus|interpretation|interpreta|discussion section|implications|limitations"),
    ("Manuscript", NON_SRED,
     r"manuscript|manuscrito|draft|rascunho|paper\b|artigo|journal|revista|submission|submiss|resubmi|revision|"
     r"reviewer|revisor|response to|abstract|resumo|poster|conference|congresso|presentation|apresenta|slides|"
     r"co-?author|authorship|autoria|proofs?\b|cover letter"),
    ("Ethics and admin", NON_SRED,
     r"\breb\b|\birb\b|ethics|ética|comitê|amendment|emenda|consent|approval|aprovação|renewal|annual review|"
     r"contract|contrato|agreement|invoice|budget|orçamento|reimburse|grant|funding|financiamento|award|report due"),
    ("Meeting", "Study Design",
     r"meeting|reunião|agenda|pauta|minutes|ata\b|call\b|zoom|teams|catch[- ]up|schedul|agendar|availability|"
     r"disponibilidade|doodle|invitation|convite"),
]
_COMPILED = [(t, a, re.compile(k, re.I)) for t, a, k in TOPICS]


DEFAULT = ("Planning/Methods", "Study Design")  # when nothing matches


def classify(subject, text=""):
    """(topic, SR&ED activity) for an email; DEFAULT if nothing matches. The subject counts most."""
    subject = re.sub(r"^\s*((re|fw|fwd|res|enc|tr)\s*:\s*)+", "", subject or "", flags=re.I)
    best, best_score = DEFAULT, 0
    for topic, activity, rx in _COMPILED:
        score = 3 * len(rx.findall(subject)) + len(rx.findall((text or "")[:600]))
        if score > best_score:
            best, best_score = (topic, activity), score
    return best


def classify_group(messages):
    """One suggestion for a group of emails (a conversation)."""
    subject = " ".join(m.get("subject", "") for m in messages)
    text = " ".join(m.get("preview", "") for m in messages)
    return classify(subject, text)
