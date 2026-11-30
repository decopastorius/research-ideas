# 272 — Design of Experiments

**Status:** skeleton ({{date}}). Fill §1 when the SAP is written. Add one §2 entry *before*
running each experiment (planned design), then link its result in 277.

---

## 1. Common experimental framework

| Element | Specification |
|---|---|
| Experimental unit | *[patient / hospitalisation / episode]* |
| Cohort | *[inclusion and exclusion criteria; sites]* |
| Exposure | *[definition: minimum duration, dose, timing; comparator]* |
| Outcomes | *[safety: …; effectiveness: …]* |
| Confounders | *[measured at time zero]* |
| Design | *[e.g. target trial emulation; time zero; grace period]* |
| Analysis | *[e.g. weighting / g-methods; site-level estimates pooled by meta-analysis]* |
| Bias controls | *[immortal time, confounding by indication, informative censoring]* |
| Data | Developed on synthetic data (`03_synthetic_data/`); run at each site by the site investigator |

## 2. Experiments

Template for each experiment:

### E1 — *[title]* (H?, U?)

- **Question:**
- **Design / comparison:**
- **Response measures:**
- **Decision rule** (what result confirms or rejects the hypothesis):
- **Planned on:** *[date; lab-notebook link]*
- **Result:** see 277 §3.1
