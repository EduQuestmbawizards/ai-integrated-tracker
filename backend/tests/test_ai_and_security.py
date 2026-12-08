import pytest
from fastapi.testclient import TestClient

from app.core.security import ai_rate_limiter
from app.schemas.ai import AIExtractedFact, AIResearchStructuredOutput
from app.services.ai_provider import ProviderResearchResult, build_research_cache_key
from app.services.url_verifier import UnsafeURLError, validate_safe_url, verify_fact_source


def test_ssrf_blocks_private_and_metadata_urls():
    for bad in (
        "http://127.0.0.1:8000/admin",
        "http://localhost/secret",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.5/internal",
        "http://192.168.1.1/",
        "file:///etc/passwd",
    ):
        with pytest.raises(UnsafeURLError):
            validate_safe_url(bad)


def test_strict_verification_rules():
    citations = ["https://cinema.usc.edu/admissions/deadlines.cfm"]
    def good_fetcher(_url: str) -> str:
        return "<html><body>BFA Film Production deadline is December 1, 2026.</body></html>"

    def bad_fetcher(_url: str) -> str:
        return "<html><body>Welcome to our general homepage.</body></html>"

    # In citations + official domain + page supports value -> Verified
    assert (
        verify_fact_source(
            "https://cinema.usc.edu/admissions/deadlines.cfm",
            "December 1, 2026",
            "usc.edu",
            citations,
            fetcher=good_fetcher,
        )
        == "Verified"
    )

    # Not in citations -> Not verified
    assert (
        verify_fact_source(
            "https://cinema.usc.edu/other",
            "December 1, 2026",
            "usc.edu",
            citations,
            fetcher=good_fetcher,
        )
        == "Not verified"
    )

    # Wrong domain -> Not verified
    assert (
        verify_fact_source(
            "https://unofficial-blog.com/usc",
            "December 1, 2026",
            "usc.edu",
            ["https://unofficial-blog.com/usc"],
            fetcher=good_fetcher,
        )
        == "Not verified"
    )

    # Page does not support value -> Not verified
    assert (
        verify_fact_source(
            "https://cinema.usc.edu/admissions/deadlines.cfm",
            "December 1, 2026",
            "usc.edu",
            citations,
            fetcher=bad_fetcher,
        )
        == "Not verified"
    )


def test_cache_key_includes_all_dimensions():
    k1 = build_research_cache_key("openai", "gpt-4o", "USC", "Film", "Undergraduate", "Fall 2027", "International")
    k2 = build_research_cache_key("openai", "gpt-4o", "USC", "Film", "Undergraduate", "Fall 2028", "International")
    k3 = build_research_cache_key(
        "gemini", "gemini-2.5-flash", "USC", "Film", "Undergraduate", "Fall 2027", "International"
    )
    assert k1 != k2
    assert k1 != k3


def test_resolver_and_mocked_ai_research_approval_flow(client: TestClient, monkeypatch):
    ai_rate_limiter.clear_all()
    r = client.post(
        "/api/auth/register",
        json={
            "email": "aiuser@example.com",
            "password": "Password123!",
            "full_name": "AI User",
            "role": "Student",
        },
    )
    h = {"X-CSRF-Token": r.json()["csrf_token"]}
    sid = client.post("/api/students", json={"full_name": "AI User"}, headers=h).json()["id"]

    # Resolver returns multiple candidates for USC and requires confirmation
    res = client.post(
        f"/api/students/{sid}/ai/resolve-university",
        json={"query": "USC"},
        headers=h,
    )
    assert res.status_code == 200
    body = res.json()
    assert body["requires_confirmation"] is True
    assert len(body["candidates"]) >= 2
    domains = {c["official_domain"] for c in body["candidates"]}
    assert "usc.edu" in domains
    assert "sc.edu" in domains

    # Add confirmed college
    col = client.post(
        f"/api/students/{sid}/colleges",
        json={
            "canonical_name": "University of Southern California",
            "short_name": "USC",
            "official_domain": "usc.edu",
            "program": "Film Production",
        },
        headers=h,
    ).json()

    # Mock AI adapter + URL verifier
    class FakeAdapter:
        def __init__(self):
            self.calls = 0

        def research_college(self, **_kwargs):
            self.calls += 1
            return ProviderResearchResult(
                provider="openai",
                model="gpt-4o",
                structured=AIResearchStructuredOutput(
                    facts=[
                        AIExtractedFact(
                            category="credit_policy",
                            field_key="a_level_credit",
                            proposed_value="Up to 32 units for A-Levels",
                            source_url="https://admission.usc.edu/credit",
                        ),
                        AIExtractedFact(
                            category="portfolio",
                            field_key="film_portfolio",
                            proposed_value="Visual sample and writing supplement",
                            source_url="https://random.example.com/blog",
                        ),
                    ]
                ),
                citations=["https://admission.usc.edu/credit"],
                raw_text="{}",
            )

    fake = FakeAdapter()
    monkeypatch.setattr("app.api.routes.ai.get_ai_adapter", lambda: (fake, "openai", "gpt-4o"))
    monkeypatch.setattr(
        "app.api.routes.ai.verify_fact_source",
        lambda source_url, **_kw: "Verified" if "usc.edu" in source_url else "Not verified",
    )

    run1 = client.post(
        f"/api/students/{sid}/ai/research",
        json={"college_id": col["id"]},
        headers=h,
    )
    assert run1.status_code == 201
    run1_data = run1.json()
    assert fake.calls == 1
    assert run1_data["cached"] is False
    assert run1_data["facts"][0]["verification_status"] == "Verified"
    assert run1_data["facts"][1]["verification_status"] == "Not verified"

    # Saved college credit_policy is NOT overwritten yet
    col_before = client.get(f"/api/students/{sid}/colleges", headers=h).json()[0]
    assert col_before["credit_policy"] == ""

    # Second call uses cache (fake.calls stays 1)
    run2 = client.post(
        f"/api/students/{sid}/ai/research",
        json={"college_id": col["id"], "refresh": False},
        headers=h,
    )
    assert run2.status_code == 201
    assert run2.json()["cached"] is True
    assert fake.calls == 1

    # Manual refresh=True bypasses cache
    run3 = client.post(
        f"/api/students/{sid}/ai/research",
        json={"college_id": col["id"], "refresh": True},
        headers=h,
    )
    assert run3.status_code == 201
    assert run3.json()["cached"] is False
    assert fake.calls == 2

    # Approve only the first fact
    f1_id = run1_data["facts"][0]["id"]
    f2_id = run1_data["facts"][1]["id"]
    app_res = client.post(
        f"/api/students/{sid}/ai/runs/{run1_data['id']}/approve",
        json={"approved_fact_ids": [f1_id], "rejected_fact_ids": [f2_id]},
        headers=h,
    )
    assert app_res.status_code == 200
    assert app_res.json()["status"] == "Partial"

    # Now college credit_policy is updated with approved fact
    col_after = client.get(f"/api/students/{sid}/colleges", headers=h).json()[0]
    assert col_after["credit_policy"] == "Up to 32 units for A-Levels"
    ai_rate_limiter.clear_all()
