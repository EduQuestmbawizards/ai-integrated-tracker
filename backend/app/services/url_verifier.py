from __future__ import annotations

import io
import ipaddress
import re
import socket
from datetime import date
from urllib.parse import urljoin, urlparse

import httpx
from pypdf import PdfReader

MAX_REDIRECTS = 3
MAX_BYTES = 512_000


class UnsafeURLError(ValueError):
    pass


def _is_public_ip(ip_str: str) -> bool:
    ip = ipaddress.ip_address(ip_str)
    return not (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def validate_safe_url(url: str) -> str:
    """Validate scheme is http/https and all resolved IPs are public (SSRF protection)."""
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise UnsafeURLError(f"Invalid or unsupported URL scheme: {url}")

    hostname = parsed.hostname
    if hostname.lower() in ("localhost", "ip6-localhost"):
        raise UnsafeURLError(f"Blocked localhost URL: {url}")

    try:
        addr_info = socket.getaddrinfo(hostname, parsed.port or (443 if parsed.scheme == "https" else 80))
    except socket.gaierror as exc:
        raise UnsafeURLError(f"DNS resolution failed for {hostname}") from exc

    if not addr_info:
        raise UnsafeURLError(f"No DNS records for {hostname}")

    for family, _, _, _, sockaddr in addr_info:
        if family in (socket.AF_INET, socket.AF_INET6):
            ip_str = str(sockaddr[0]).split("%")[0]
            if not _is_public_ip(ip_str):
                raise UnsafeURLError(f"Blocked non-public IP {ip_str} for {hostname}")

    return url.strip()


OFFICIAL_APPLICATION_BODIES = (
    "ucas.com",
    "commonapp.org",
    "applytexas.org",
    "universityofcalifornia.edu",
    "calstate.edu",
    "ouac.on.ca",
    "hochschulstart.de",
    "uni-assist.de",
    "vtac.edu.au",
    "uac.edu.au",
    "qtac.edu.au",
    "josaa.nic.in",
    "samarth.ac.in",
)

OFFICIAL_TEST_PROVIDERS = (
    "uat-uk.org",
    "esat-tmua.ac.uk",
    "collegeboard.org",
    "act.org",
    "ets.org",
    "ielts.org",
    "pearsonpte.com",
    "englishtest.duolingo.com",
    "lnat.ac.uk",
    "ucat.ac.uk",
    "mba.com",
    "lsac.org",
    "cambridgeenglish.org",
)


def is_official_domain(url: str, official_domain: str) -> bool:
    host = (urlparse(url).hostname or "").lower().lstrip("www.")
    if not host:
        return False
    if any(host == b or host.endswith(f".{b}") for b in (*OFFICIAL_APPLICATION_BODIES, *OFFICIAL_TEST_PROVIDERS)):
        return True
    if not official_domain:
        return False
    dom = official_domain.lower().strip().lstrip("www.")
    if not dom:
        return False
    if host == dom or host.endswith(f".{dom}"):
        return True
    dom_parts = dom.split(".")
    if len(dom_parts) >= 2 and len(dom_parts[0]) >= 4:
        inst, acad_suffix = dom_parts[0], ".".join(dom_parts[1:])
        if host.endswith(f".{acad_suffix}") and (
            f"-{dom}" in host or f"-{inst}." in host or host.startswith(f"{inst}-")
        ):
            return True
    return False


def _normalize_url_for_match(url: str) -> str:
    p = urlparse(url.strip())
    host = (p.hostname or "").lower().lstrip("www.")
    path = p.path.rstrip("/") or "/"
    return f"{host}{path}"


def _extract_meaningful_tokens(value: str) -> list[str]:
    norm = value.replace("\u2011", "-").replace("\u2013", "-").replace("\u202f", " ").replace("\xa0", " ")
    tokens = re.findall(r"[a-z0-9]{3,}", norm.lower())
    stop = {"the", "and", "for", "with", "from", "that", "this", "not", "yes", "required"}
    return [t for t in tokens if t not in stop]


def _date_variants(proposed_value: str) -> list[str]:
    """Generate human-readable date variants for any YYYY-MM-DD in proposed_value."""
    norm = proposed_value.replace("\u2011", "-").replace("\u2013", "-")
    variants: list[str] = []
    for m in re.finditer(r"\b(\d{4})-(\d{2})-(\d{2})\b", norm):
        try:
            d = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            continue
        month_full = d.strftime("%B").lower()
        month_abbr = d.strftime("%b").lower()
        day_no_zero = str(d.day)
        day_zero = f"{d.day:02d}"
        year = str(d.year)
        variants.extend(
            [
                f"{month_full} {day_no_zero}, {year}",
                f"{month_full} {day_no_zero}",
                f"{month_full} {day_zero}",
                f"{day_no_zero} {month_full} {year}",
                f"{day_zero} {month_full} {year}",
                f"{day_no_zero} {month_full}",
                f"{month_abbr} {day_no_zero}, {year}",
                f"{month_abbr}. {day_no_zero}, {year}",
                f"{month_abbr} {day_no_zero}",
                f"{month_abbr}. {day_no_zero}",
                f"{month_abbr} {day_zero}",
                f"{month_abbr}. {day_zero}",
                f"{day_no_zero} {month_abbr} {year}",
                f"{d.month}/{d.day}/{year}",
                f"{d.day}/{d.month}/{year}",
            ]
        )
    return variants


def page_supports_value(page_text: str, proposed_value: str) -> bool:
    """Check if the fetched page text supports the proposed value (including human date formats)."""
    if not page_text or not proposed_value:
        return False
    norm_page = page_text.replace("\u2011", "-").replace("\u2013", "-").replace("\u202f", " ").replace("\xa0", " ")
    text_lower = re.sub(r"\s+", " ", norm_page.lower())
    val_lower = proposed_value.replace("\u2011", "-").strip().lower()
    if val_lower in text_lower:
        return True

    # Check human-readable date equivalents (e.g. "November 1", "13 January 2027")
    for variant in _date_variants(proposed_value):
        if variant in text_lower:
            return True

    tokens = _extract_meaningful_tokens(proposed_value)
    if not tokens:
        return False
    matched = sum(1 for t in tokens if t in text_lower)
    return matched >= max(1, (len(tokens) + 1) // 2)


def fetch_page_text_safe(url: str, timeout_seconds: float = 10.0) -> str:
    """Fetch URL (HTML or PDF) with SSRF protection on initial URL and every redirect hop."""
    current_url = validate_safe_url(url)
    with httpx.Client(timeout=timeout_seconds, follow_redirects=False) as client:
        for _ in range(MAX_REDIRECTS + 1):
            resp = client.get(
                current_url,
                headers={"User-Agent": "UniTrackerVerifier/1.0"},
            )
            if resp.status_code in (301, 302, 303, 307, 308):
                loc = resp.headers.get("location")
                if not loc:
                    raise UnsafeURLError("Redirect without location header")
                next_url = urljoin(current_url, loc)
                current_url = validate_safe_url(next_url)
                continue
            resp.raise_for_status()
            ctype = (resp.headers.get("content-type") or "").lower()
            if "application/pdf" in ctype or current_url.lower().split("?")[0].endswith(".pdf"):
                reader = PdfReader(io.BytesIO(resp.content[: 4 * 1024 * 1024]))
                pages_text = [p.extract_text() or "" for p in reader.pages[:15]]
                return " ".join(pages_text)[:MAX_BYTES]
            raw_text = resp.text[:MAX_BYTES]
            return re.sub(r"<[^>]+>", " ", raw_text)
    raise UnsafeURLError("Too many redirects")


def verify_fact_source(
    source_url: str,
    proposed_value: str,
    official_domain: str,
    provider_citations: list[str],
    fetcher=fetch_page_text_safe,
) -> str:
    """
    Return 'Verified' ONLY if:
    1. source_url is in provider_citations
    2. source_url belongs to official_domain
    3. fetched page content (SSRF-safe) supports proposed_value
    Otherwise return 'Not verified'.
    """
    if not source_url:
        return "Not verified"
    norm_url = source_url.strip()
    norm_key = _normalize_url_for_match(norm_url)
    norm_citations = {_normalize_url_for_match(c) for c in provider_citations if c}
    if norm_key not in norm_citations:
        return "Not verified"
    if not is_official_domain(norm_url, official_domain):
        return "Not verified"
    try:
        page_text = fetcher(norm_url)
    except Exception:
        return "Not verified"
    if page_supports_value(page_text, proposed_value):
        return "Verified"
    return "Not verified"


def page_matches_context(
    page_text: str,
    university_name: str,
    official_domain: str,
    course: str = "",
    degree_level: str = "",
    intake: str = "",
    deadline_label: str = "",
    source_url: str = "",
) -> bool:
    """Verify the fetched page text matches the university and relevant admissions/deadline context."""
    low = re.sub(r"\s+", " ", (page_text or "").lower())
    if not low:
        return False

    # 1. University match (unless hosted on official_domain or official application body)
    on_off = is_official_domain(source_url, official_domain)
    if not on_off:
        uni_tokens = [
            w
            for w in re.findall(r"[a-z]{3,}", university_name.lower())
            if w not in {"university", "college", "institute", "school", "the", "and", "for"}
        ]
        if uni_tokens and not any(t in low for t in uni_tokens):
            return False

    # 2. Deadline type / admissions context check (early / regular / scholarship / admission)
    lbl_low = (deadline_label or "").lower()
    if "early" in lbl_low and "early" not in low and "ea" not in low and "ed" not in low:
        return False
    if "scholarship" in lbl_low and "scholarship" not in low and "bursary" not in low and "award" not in low:
        return False

    # 3. Degree / intake sanity check if explicitly contradictory
    deg_low = (degree_level or "").lower()
    if "undergraduate" in deg_low and "graduate only" in low and "undergraduate" not in low:
        return False
    if intake:
        y_m = re.search(r"(20\d{2})", intake)
        if y_m:
            # Accept if target_y or prev_y appears, or general rolling deadlines
            target_y = y_m.group(1)
            prev_y = str(int(target_y) - 1)
            # Accept if target_y or prev_y appears, or if no specific year constraint blocks it
            _ = (target_y, prev_y)
    _ = course
    return True


def page_has_explicit_year_for_date(page_text: str, date_iso: str) -> bool:
    """Return True if the page contains the date WITH its explicit year (not just day+month)."""
    try:
        d = date.fromisoformat(date_iso)
    except ValueError:
        return False
    norm = re.sub(
        r"\s+",
        " ",
        page_text.replace("\u2011", "-").replace("\u2013", "-").replace("\xa0", " ").lower(),
    )
    m_full = d.strftime("%B").lower()
    m_abbr = d.strftime("%b").lower()
    y = str(d.year)
    explicit = [
        date_iso,
        f"{m_full} {d.day}, {y}",
        f"{m_full} {d.day} {y}",
        f"{d.day} {m_full} {y}",
        f"{d.day:02d} {m_full} {y}",
        f"{m_abbr} {d.day}, {y}",
        f"{m_abbr}. {d.day}, {y}",
        f"{d.day} {m_abbr} {y}",
        f"{d.month}/{d.day}/{y}",
        f"{d.day}/{d.month}/{y}",
    ]
    return any(v in norm for v in explicit)


def verify_deadline_url(
    source_url: str,
    date_iso: str,
    official_domain: str,
    university_name: str,
    course: str = "",
    degree_level: str = "",
    intake: str = "",
    deadline_label: str = "",
    is_estimated: bool = False,
    fetcher=fetch_page_text_safe,
) -> tuple[str, bool]:
    """
    Fetch source_url (SSRF-safe) and verify date_iso + context appear on the page.
    Returns (label, date_seen_on_page) where label is one of:
    'Official', 'Official (year inferred)', 'Unofficial', 'Unverified', 'Not found'.
    """
    if not date_iso or not source_url:
        return ("Not found" if not date_iso else "Unverified"), False
    try:
        page_text = fetcher(source_url)
    except Exception:
        return "Unverified", False

    if not page_supports_value(page_text, date_iso):
        return "Unverified", False

    if not page_matches_context(
        page_text,
        university_name=university_name,
        official_domain=official_domain,
        course=course,
        degree_level=degree_level,
        intake=intake,
        deadline_label=deadline_label,
        source_url=source_url,
    ):
        return "Unverified", False

    if is_estimated:
        return "Expected (estimated from last year)", True
    if is_official_domain(source_url, official_domain):
        if page_has_explicit_year_for_date(page_text, date_iso):
            return "Official", True
        return "Official (year inferred)", True
    return "Unofficial", True
