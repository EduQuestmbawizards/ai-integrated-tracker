from __future__ import annotations

from difflib import SequenceMatcher

from app.schemas.ai import UniversityCandidate

KNOWN_UNIVERSITIES: list[UniversityCandidate] = [
    UniversityCandidate(
        canonical_name="University of Southern California",
        short_name="USC",
        country="USA",
        official_domain="usc.edu",
    ),
    UniversityCandidate(
        canonical_name="University of South Carolina",
        short_name="USC",
        country="USA",
        official_domain="sc.edu",
    ),
    UniversityCandidate(
        canonical_name="New York University",
        short_name="NYU",
        country="USA",
        official_domain="nyu.edu",
    ),
    UniversityCandidate(
        canonical_name="Loyola Marymount University",
        short_name="LMU",
        country="USA",
        official_domain="lmu.edu",
    ),
    UniversityCandidate(
        canonical_name="Ludwig-Maximilians-Universität München",
        short_name="LMU",
        country="Germany",
        official_domain="lmu.de",
    ),
    UniversityCandidate(
        canonical_name="Lincoln Memorial University",
        short_name="LMU",
        country="USA",
        official_domain="lmunet.edu",
    ),
    UniversityCandidate(
        canonical_name="Savannah College of Art and Design",
        short_name="SCAD",
        country="USA",
        official_domain="scad.edu",
    ),
    UniversityCandidate(
        canonical_name="University of California, Los Angeles",
        short_name="UCLA",
        country="USA",
        official_domain="ucla.edu",
    ),
    UniversityCandidate(
        canonical_name="Chapman University",
        short_name="Chapman",
        country="USA",
        official_domain="chapman.edu",
    ),
    UniversityCandidate(
        canonical_name="Emerson College",
        short_name="Emerson",
        country="USA",
        official_domain="emerson.edu",
    ),
    UniversityCandidate(
        canonical_name="Boston University",
        short_name="BU",
        country="USA",
        official_domain="bu.edu",
    ),
    UniversityCandidate(
        canonical_name="University of Texas at Austin",
        short_name="UT Austin",
        country="USA",
        official_domain="utexas.edu",
    ),
    UniversityCandidate(
        canonical_name="University of British Columbia",
        short_name="UBC",
        country="Canada",
        official_domain="ubc.ca",
    ),
    UniversityCandidate(
        canonical_name="University of the Arts London",
        short_name="UAL",
        country="UK",
        official_domain="arts.ac.uk",
    ),
    UniversityCandidate(
        canonical_name="University of Oxford",
        short_name="Oxford",
        country="UK",
        official_domain="ox.ac.uk",
    ),
    UniversityCandidate(
        canonical_name="University of Cambridge",
        short_name="Cambridge",
        country="UK",
        official_domain="cam.ac.uk",
    ),
    UniversityCandidate(
        canonical_name="Imperial College London",
        short_name="Imperial",
        country="UK",
        official_domain="imperial.ac.uk",
    ),
    UniversityCandidate(
        canonical_name="London School of Economics",
        short_name="LSE",
        country="UK",
        official_domain="lse.ac.uk",
    ),
    UniversityCandidate(
        canonical_name="University College London",
        short_name="UCL",
        country="UK",
        official_domain="ucl.ac.uk",
    ),
    UniversityCandidate(
        canonical_name="Stanford University",
        short_name="Stanford",
        country="USA",
        official_domain="stanford.edu",
    ),
    UniversityCandidate(
        canonical_name="Harvard University",
        short_name="Harvard",
        country="USA",
        official_domain="harvard.edu",
    ),
    UniversityCandidate(
        canonical_name="Massachusetts Institute of Technology",
        short_name="MIT",
        country="USA",
        official_domain="mit.edu",
    ),
    UniversityCandidate(
        canonical_name="Columbia University",
        short_name="Columbia",
        country="USA",
        official_domain="columbia.edu",
    ),
    UniversityCandidate(
        canonical_name="University of Pennsylvania",
        short_name="UPenn",
        country="USA",
        official_domain="upenn.edu",
    ),
    UniversityCandidate(
        canonical_name="ETH Zurich",
        short_name="ETH",
        country="Switzerland",
        official_domain="ethz.ch",
    ),
    UniversityCandidate(
        canonical_name="University of Toronto",
        short_name="UofT",
        country="Canada",
        official_domain="utoronto.ca",
    ),
    UniversityCandidate(
        canonical_name="University of Melbourne",
        short_name="Melbourne",
        country="Australia",
        official_domain="unimelb.edu.au",
    ),
    UniversityCandidate(
        canonical_name="National University of Singapore",
        short_name="NUS",
        country="Singapore",
        official_domain="nus.edu.sg",
    ),
    UniversityCandidate(
        canonical_name="Maharshi Dayanand University",
        short_name="MDU",
        country="India",
        official_domain="mdu.ac.in",
    ),
    UniversityCandidate(
        canonical_name="University of Delhi",
        short_name="DU",
        country="India",
        official_domain="du.ac.in",
    ),
    UniversityCandidate(
        canonical_name="Ashoka University",
        short_name="Ashoka",
        country="India",
        official_domain="ashoka.edu.in",
    ),
]


GENERIC_WORDS = {
    "college",
    "university",
    "unversity",
    "univeristy",
    "institute",
    "school",
    "of",
    "the",
    "at",
    "and",
    "in",
    "for",
}


def _strip_generic(text: str) -> str:
    words = [w for w in text.lower().split() if w not in GENERIC_WORDS]
    return " ".join(words)


def resolve_university_candidates(
    query: str,
    country_hint: str = "",
) -> list[UniversityCandidate]:
    """
    Return matching candidate universities for user confirmation.
    Supports typos / fuzzy spelling and never auto-selects ambiguous short names.
    """
    q = query.strip().lower()
    if not q:
        return []
    q_clean = _strip_generic(q)

    scored: list[tuple[float, UniversityCandidate]] = []
    for uni in KNOWN_UNIVERSITIES:
        name_l = uni.canonical_name.lower()
        short_l = uni.short_name.lower()
        dom_l = uni.official_domain.lower()

        if q == short_l or q in name_l or q in dom_l:
            scored.append((1.0, uni))
            continue

        # Fuzzy / typo tolerance on meaningful tokens only (ignore generic words like 'university of')
        if not q_clean:
            continue
        name_clean = _strip_generic(name_l)
        ratio_clean = SequenceMatcher(None, q_clean, name_clean).ratio() if name_clean else 0.0
        ratio_short = SequenceMatcher(None, q, short_l).ratio()
        meaningful_words = [w for w in name_clean.split() if len(w) >= 3]
        q_words = [w for w in q_clean.split() if len(w) >= 3]
        word_ratios = [
            SequenceMatcher(None, qw, w).ratio()
            for qw in q_words
            for w in meaningful_words
        ]
        best = max(ratio_clean, ratio_short, max(word_ratios, default=0.0))
        if best >= 0.78:
            scored.append((best, uni))

    if country_hint:
        hint = country_hint.strip().lower()
        scored.sort(
            key=lambda item: (
                0 if hint in item[1].country.lower() else 1,
                -item[0],
            )
        )
    else:
        scored.sort(key=lambda item: -item[0])

    return [item[1] for item in scored]


def is_exact_university_match(query: str, candidates: list[UniversityCandidate]) -> bool:
    """Return True ONLY if there is 1 candidate and query is an exact name or known alias."""
    if len(candidates) != 1:
        return False
    q = query.strip().lower()
    c = candidates[0]
    return q in (c.canonical_name.lower(), c.short_name.lower(), c.official_domain.lower())
