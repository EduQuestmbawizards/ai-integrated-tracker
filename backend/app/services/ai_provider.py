from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Protocol

from google import genai
from google.genai import types
from openai import OpenAI
from openai.types.responses import WebSearchToolParam

from app.core.config import get_settings
from app.schemas.ai import AIResearchStructuredOutput, UniversityCandidate

SCHEMA_VERSION = "v1"


@dataclass
class ProviderResearchResult:
    provider: str
    model: str
    structured: AIResearchStructuredOutput
    citations: list[str]
    raw_text: str


class AIProviderAdapter(Protocol):
    def research_college(
        self,
        college_name: str,
        official_domain: str,
        program: str,
        degree_level: str,
        intake: str,
        applicant_type: str,
    ) -> ProviderResearchResult: ...

    def resolve_unknown_university(
        self, query: str, country_hint: str
    ) -> list[UniversityCandidate]: ...


def build_research_cache_key(
    provider: str,
    model: str,
    college_name: str,
    program: str,
    degree_level: str,
    intake: str,
    applicant_type: str,
) -> str:
    raw = "|".join(
        [
            SCHEMA_VERSION,
            provider.strip().lower(),
            model.strip().lower(),
            college_name.strip().lower(),
            program.strip().lower(),
            degree_level.strip().lower(),
            intake.strip().lower(),
            applicant_type.strip().lower(),
        ]
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _build_research_prompt(
    college_name: str,
    official_domain: str,
    program: str,
    degree_level: str,
    intake: str,
    applicant_type: str,
) -> str:
    domain_hint = f" (official domain: {official_domain})" if official_domain else ""
    return (
        f"Research official admissions information for {college_name}{domain_hint}.\n"
        f"Program: {program or 'General'}\n"
        f"Degree level: {degree_level}\n"
        f"Intake: {intake}\n"
        f"Applicant type: {applicant_type}\n\n"
        "Cover: deadlines, eligibility, standardized tests, essays, portfolio, recommendations, "
        "tuition/fees, scholarships, and credit policy.\n"
        "STRICT ANTI-HALLUCINATION: You MUST use web_search first. Never guess or invent dates/URLs from memory. "
        "Only include facts directly observed on official university pages returned by web_search.\n"
        "Return ONLY valid JSON matching this schema:\n"
        '{"facts": [{"category": "deadline|eligibility|tests|essays|'
        'portfolio|recommendations|fees|scholarships|credit_policy", '
        '"field_key": "short_identifier", "proposed_value": "exact fact", "source_url": "https://..."}]}'
    )


def _extract_json_object(text: str) -> dict:
    cleaned = text.strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*\})\s*```", cleaned, flags=re.DOTALL)
    if fence_match:
        cleaned = fence_match.group(1)
    else:
        brace_match = re.search(r"(\{.*\})", cleaned, flags=re.DOTALL)
        if brace_match:
            cleaned = brace_match.group(1)
    return json.loads(cleaned)


class OpenAIResearchAdapter:
    def __init__(self, api_key: str, model: str) -> None:
        self.client = OpenAI(api_key=api_key)
        self.model = model

    def research_college(
        self,
        college_name: str,
        official_domain: str,
        program: str,
        degree_level: str,
        intake: str,
        applicant_type: str,
    ) -> ProviderResearchResult:
        prompt = _build_research_prompt(
            college_name, official_domain, program, degree_level, intake, applicant_type
        )
        tool_cfg: WebSearchToolParam = {"type": "web_search"}
        if official_domain:
            tool_cfg["filters"] = {"allowed_domains": [official_domain]}

        response = self.client.responses.create(
            model=self.model,
            input=prompt,
            tools=[tool_cfg],
            include=["web_search_call.action.sources"],
        )

        citations: list[str] = []
        for item in getattr(response, "output", []) or []:
            if getattr(item, "type", None) == "web_search_call":
                action = getattr(item, "action", None)
                for src in getattr(action, "sources", []) or []:
                    url = src if isinstance(src, str) else getattr(src, "url", "")
                    if url:
                        citations.append(str(url))

        raw_text = getattr(response, "output_text", "") or "{}"
        parsed = _extract_json_object(raw_text)
        structured = AIResearchStructuredOutput.model_validate(parsed)
        return ProviderResearchResult(
            provider="openai",
            model=self.model,
            structured=structured,
            citations=citations,
            raw_text=raw_text,
        )

    def resolve_unknown_university(
        self, query: str, country_hint: str
    ) -> list[UniversityCandidate]:
        prompt = (
            f"Find up to 5 real universities anywhere in the world matching '{query}' "
            f"(optional country hint: '{country_hint or 'worldwide'}'). "
            "Do NOT require exact spelling: handle typos, misspellings, phonetic variants, "
            "and short names/abbreviations (e.g., 'standford' -> Stanford, 'oxfrod' -> Oxford). "
            'Return ONLY JSON: {"candidates": [{"canonical_name": "...", '
            '"short_name": "...", "country": "...", "official_domain": "..."}]}'
        )
        response = self.client.responses.create(
            model=self.model,
            input=prompt,
            tools=[{"type": "web_search"}],
        )
        raw_text = getattr(response, "output_text", "") or "{}"
        data = _extract_json_object(raw_text)
        return [UniversityCandidate.model_validate(c) for c in data.get("candidates", [])]


class GeminiResearchAdapter:
    def __init__(self, api_key: str, model: str) -> None:
        self.client = genai.Client(api_key=api_key)
        self.model = model

    def research_college(
        self,
        college_name: str,
        official_domain: str,
        program: str,
        degree_level: str,
        intake: str,
        applicant_type: str,
    ) -> ProviderResearchResult:
        prompt = _build_research_prompt(
            college_name, official_domain, program, degree_level, intake, applicant_type
        )
        config = types.GenerateContentConfig(
            tools=[types.Tool(google_search=types.GoogleSearch())],
        )
        response = self.client.models.generate_content(
            model=self.model,
            contents=prompt,
            config=config,
        )

        citations: list[str] = []
        candidates = getattr(response, "candidates", None) or []
        if candidates:
            g_meta = getattr(candidates[0], "grounding_metadata", None)
            if g_meta and getattr(g_meta, "grounding_chunks", None):
                for chunk in g_meta.grounding_chunks:
                    web = getattr(chunk, "web", None)
                    if web and web.uri:
                        citations.append(web.uri)

        raw_text = getattr(response, "text", "") or "{}"
        parsed = _extract_json_object(raw_text)
        structured = AIResearchStructuredOutput.model_validate(parsed)
        return ProviderResearchResult(
            provider="gemini",
            model=self.model,
            structured=structured,
            citations=citations,
            raw_text=raw_text,
        )

    def resolve_unknown_university(
        self, query: str, country_hint: str
    ) -> list[UniversityCandidate]:
        prompt = (
            f"Find up to 5 real universities anywhere in the world matching '{query}' "
            f"(optional country hint: '{country_hint or 'worldwide'}'). "
            "Do NOT require exact spelling: handle typos, misspellings, phonetic variants, "
            "and short names/abbreviations (e.g., 'standford' -> Stanford, 'oxfrod' -> Oxford). "
            'Return ONLY JSON: {"candidates": [{"canonical_name": "...", '
            '"short_name": "...", "country": "...", "official_domain": "..."}]}'
        )
        config = types.GenerateContentConfig(
            tools=[types.Tool(google_search=types.GoogleSearch())],
        )
        response = self.client.models.generate_content(
            model=self.model,
            contents=prompt,
            config=config,
        )
        raw_text = getattr(response, "text", "") or "{}"
        data = _extract_json_object(raw_text)
        return [UniversityCandidate.model_validate(c) for c in data.get("candidates", [])]


def get_ai_adapter() -> tuple[AIProviderAdapter, str, str]:
    settings = get_settings()
    provider = settings.ai_provider.strip().lower()
    if provider == "gemini":
        if not settings.gemini_api_key:
            raise ValueError("GEMINI_API_KEY is not configured on the backend")
        return (
            GeminiResearchAdapter(settings.gemini_api_key, settings.gemini_model),
            "gemini",
            settings.gemini_model,
        )
    if not settings.openai_api_key:
        raise ValueError("OPENAI_API_KEY is not configured on the backend")
    return OpenAIResearchAdapter(settings.openai_api_key, settings.openai_model), "openai", settings.openai_model
