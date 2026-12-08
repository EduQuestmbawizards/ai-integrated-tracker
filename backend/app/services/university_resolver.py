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
]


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

    scored: list[tuple[float, UniversityCandidate]] = []
    for uni in KNOWN_UNIVERSITIES:
        name_l = uni.canonical_name.lower()
        short_l = uni.short_name.lower()
        dom_l = uni.official_domain.lower()

        if q == short_l or q in name_l or q in dom_l:
            scored.append((1.0, uni))
            continue

        # Fuzzy / typo tolerance (no strict spelling required)
        ratio_name = SequenceMatcher(None, q, name_l).ratio()
        ratio_short = SequenceMatcher(None, q, short_l).ratio()
        word_ratios = [SequenceMatcher(None, q, w).ratio() for w in name_l.split()]
        best = max(ratio_name, ratio_short, max(word_ratios, default=0.0))
        if best >= 0.72:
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
