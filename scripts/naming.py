"""The ONLY place that builds data_lake file names (v2 standard).

YYYY-MM-DD_<TYPE>_<PERIOD>[_<subtype>][_vN].<ext>
Examples: 2026-08-13_FS_Q2-2569_statements.xlsx | 2026-03-26_One-Report_2568.pdf | 2026-08-15_Oppday_Q2-2569_transcript.md
"""
import re
from datetime import date

TYPES = {"FS", "MDA", "One-Report", "Oppday", "AGM", "PR", "NEWS", "BROKER", "THAIVI",
         # outside opinion / intake (approved 2026-11-13). GURU1, GURU2 are placeholders: rename here to the real guru names.
         "INTERVIEW", "VIDEO", "PAPER", "WEB", "SOCIAL", "GURU1", "GURU2",
         # added 2026-11-13 (Thstock migration): FACTSHEET (Jitta/SET) -> references; JUMP (JUMP+ plans) -> transcripts
         # renamed JUMP -> JUMP-plus 2026-11-18 (owner: "JUMP+ is like Oppday"; '_' separates name fields, so '-')
         "FACTSHEET", "JUMP-plus",
         # added 2026-11-17 (TASCO merge): IR = company IR decks (analyst meeting, roadshow, corporate day) -> transcripts
         "IR",
         # added 2026-11-17 (js_th_hospital): CV = company visit (references\cv\ since 2026-11-20);
         # GURU = named outside analyst (slug = guru name, e.g. eaw, pop) -> references\guru\<slug>\
         "CV", "GURU",
         # added 2026-11-20: MYSELF = the owner's own notes -> references\myself\ (never packed);
         # THAIVI-deepdive = ThaiVI deep-dive transcript (outside opinion) -> references\thaivi_deepdive\
         "MYSELF", "THAIVI-deepdive",
         # added 2026-11-26: CIPA = Camera & Imaging Products Association statistics (Japan) -> etc/sectors/Digital-camera/cipa/
         # (sector data, not a ticker folder: not in ROUTE). Date = data month end (report) or "As of" day (member list).
         "CIPA",
         # added 2026-11-28: MOC = Thai Ministry of Commerce trade statistics (tradereport.moc.go.th)
         # -> etc/sectors/<Sector>/moc/. Date = data month end; slug = report + HS code + years back,
         # e.g. export-hs4707-back5y (Jan-Oct and Oct by destination country, baht + KGM).
         "MOC",
         # added 2026-11-28: OIE = Office of Industrial Economics e-Statistic (i.index.oie.go.th) -> etc/sectors/<Sector>/moc/
         # (kept next to the MOC trade files). Date = last data month end; slug = what + TSIC/ISIC + years.
         "OIE",
         # added 2026-12-01 (owner): LEADING = outside leading-indicator data series used by ONE stock
         # -> <TICKER>/references/leading/ (Tier 3). Date = last data month end; slug = source + series,
         # e.g. customs-hs84717020. Series used by >= 2 stocks go to etc/sectors/<Sector>/ instead.
         "LEADING"}
FS_SUBTYPES = {"statements", "notes", "auditor-report",
               "proforma-statements", "proforma-notes", "proforma-auditor-report"}   # merger pro forma sets (e.g. CPAXT 2024-09-30)
# optional subtypes for other types: annual report family = One-Report (Thai, English, ESG); was "56-1" until 2026-11-14;
# Oppday: slides (Thai deck), slides-en (English deck), transcript (YouTube captions, added 2026-11-18).
# Oppday file dates are always the EVENT date (SET startDatetime), for slides and transcript alike.
OTHER_SUBTYPES = {"One-Report": {"en", "esg", "esg-en", "structure", "structure-en"}, "Oppday": {"slides", "slides-en", "transcript"},
                  "JUMP-plus": {"plan", "plan-en", "progress", "progress-en"},
                  # CIPA: dsc = production / shipment tables (d-YYYYMM_e.pdf), dsc-chart = monthly worldwide shipment
                  # charts (dw-YYYYMM_e.pdf), members = list of reporting companies (list_e.pdf)
                  "CIPA": {"dsc", "dsc-chart", "members"}}
ROUTE = {  # TYPE -> folder inside data_lake/<MKT>/<TICKER>/
    "FS": "filings", "MDA": "filings", "One-Report": "filings", "PR": "filings",
    "AGM": "transcripts",          # was filings until 2026-11-20 (owner: AGM / webcast / IR = company voice, packed)
    "Oppday": "transcripts",
    "NEWS": "references", "BROKER": "references", "THAIVI": "references",
    "INTERVIEW": "references", "VIDEO": "references", "PAPER": "references",
    "WEB": "references", "SOCIAL": "references", "GURU1": "references", "GURU2": "references",
    "FACTSHEET": "references", "JUMP-plus": "transcripts", "IR": "transcripts",
    # CV moved transcripts/cv -> references/cv 2026-11-20 (owner: company visit is not packed for NotebookLM)
    "CV": "references/cv", "GURU": "references/guru",
    "MYSELF": "references/myself", "THAIVI-deepdive": "references/thaivi_deepdive",
    "LEADING": "references/leading",
}
# INTERVIEW / VIDEO where COMPANY MANAGEMENT speaks belong in transcripts\ (management claims):
# the intake script passes folder_for(type, management=True).
_PERIOD = re.compile(r"^(Q[1-4]-25\d\d|FY-25\d\d|25\d\d)$")
_SLUG = re.compile(r"[^A-Za-z0-9._-]+")


def make_name(d, type_, period=None, subtype=None, version=None, ext="", slug=None):
    """d: date or 'YYYY-MM-DD'. period: Q1-2569 | FY-2568 | 2568 (One-Report). slug: for NEWS/BROKER (e.g. broker code)."""
    d = d.isoformat() if isinstance(d, date) else str(d)
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", d):
        raise ValueError(f"bad date {d!r}")
    if type_ not in TYPES:
        raise ValueError(f"unknown TYPE {type_!r}; allowed {sorted(TYPES)}")
    parts = [d, type_]
    if period:
        if not _PERIOD.match(period):
            raise ValueError(f"bad period {period!r}")
        parts.append(period)
    elif type_ in {"FS", "MDA", "One-Report", "Oppday"}:
        raise ValueError(f"{type_} needs a period")
    if type_ == "FS" and subtype not in FS_SUBTYPES:
        raise ValueError(f"FS subtype must be one of {sorted(FS_SUBTYPES)}")
    if subtype and type_ == "FS":
        parts.append(subtype)
    elif subtype:
        if subtype not in OTHER_SUBTYPES.get(type_, set()):
            raise ValueError(f"subtype {subtype!r} not allowed for {type_}")
        parts.append(subtype)
    if slug:
        parts.append(_SLUG.sub("-", slug).strip("-"))
    name = "_".join(parts)
    if version:
        name += f"_v{int(version)}"
    if ext:
        name += ext if ext.startswith(".") else "." + ext
    return name


def folder_for(type_, management=False):
    if management and type_ in {"INTERVIEW", "VIDEO"}:
        return "transcripts"
    return ROUTE[type_]


if __name__ == "__main__":
    assert make_name("2026-08-13", "FS", "Q2-2569", "statements", ext="xlsx") == "2026-08-13_FS_Q2-2569_statements.xlsx"
    assert make_name("2026-03-26", "One-Report", "2568", ext=".pdf") == "2026-03-26_One-Report_2568.pdf"
    assert make_name("2026-08-15", "Oppday", "Q2-2569", version=2, ext="md") == "2026-08-15_Oppday_Q2-2569_v2.md"
    assert make_name("2026-11-12", "BROKER", slug="KS", ext="pdf") == "2026-11-12_BROKER_KS.pdf"
    assert make_name("2025-03-28", "One-Report", "2567", "esg-en", ext="pdf") == "2025-03-28_One-Report_2567_esg-en.pdf"
    assert make_name("2022-09-06", "Oppday", "Q2-2565", "slides", ext="pdf") == "2022-09-06_Oppday_Q2-2565_slides.pdf"
    assert make_name("2026-11-16", "Oppday", "Q3-2569", "transcript", ext="md") == "2026-11-16_Oppday_Q3-2569_transcript.md"
    assert make_name("2026-11-16", "Oppday", "Q3-2569", "slides-en", ext="pdf") == "2026-11-16_Oppday_Q3-2569_slides-en.pdf"
    assert make_name("2026-08-28", "JUMP-plus", "Q2-2569", "progress", ext="pdf") == "2026-08-28_JUMP-plus_Q2-2569_progress.pdf"
    assert make_name("2026-03-31", "JUMP-plus", "2569", "plan", ext="pdf") == "2026-03-31_JUMP-plus_2569_plan.pdf"
    assert make_name("2015-03-05", "IR", slug="Analyst Meeting", ext="pdf") == "2015-03-05_IR_Analyst-Meeting.pdf"
    assert folder_for("IR") == "transcripts"
    assert make_name("2026-10-10", "CV", "Q4-2569", slug="part01", ext="txt") == "2026-10-10_CV_Q4-2569_part01.txt"
    assert folder_for("CV") == "references/cv" and folder_for("GURU") == "references/guru"
    assert make_name("2026-09-30", "CIPA", None, "dsc", ext="pdf") == "2026-09-30_CIPA_dsc.pdf"
    assert make_name("2026-10-31", "MOC", slug="export-hs4707-back5y", ext="csv") == "2026-10-31_MOC_export-hs4707-back5y.csv"
    assert make_name("2026-09-30", "OIE", slug="isic-1701-1702-monthly-2021-2026", ext="csv") == "2026-09-30_OIE_isic-1701-1702-monthly-2021-2026.csv"
    assert make_name("2026-10-31", "LEADING", slug="customs-hs84717020", ext="csv") == "2026-10-31_LEADING_customs-hs84717020.csv"
    assert folder_for("LEADING") == "references/leading"
    print("naming.py self-test OK")
