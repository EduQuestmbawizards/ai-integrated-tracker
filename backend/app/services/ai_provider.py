from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Protocol, cast

from google import genai
from google.genai import types
from openai import OpenAI
from openai.types.chat import ChatCompletionToolUnionParam
from openai.types.responses import WebSearchToolParam

from app.core.config import get_settings
from app.schemas.ai import AIResearchStructuredOutput, UniversityCandidate

SCHEMA_VERSION = "v2"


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


def _repair_truncated_json(cleaned: str) -> dict | None:
    """Best-effort recovery when a model truncates JSON mid-array/object."""
    start = cleaned.find("{")
    if start == -1:
        return None
    s = cleaned[start:]

    stack: list[str] = []
    in_str = False
    esc = False
    last_good_positions: list[tuple[int, list[str]]] = []

    for i, ch in enumerate(s):
        if esc:
            esc = False
            continue
        if in_str:
            if ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch in "{[":
            stack.append(ch)
        elif ch == "}" and stack and stack[-1] == "{":
            stack.pop()
            last_good_positions.append((i + 1, list(stack)))
        elif ch == "]" and stack and stack[-1] == "[":
            stack.pop()
            last_good_positions.append((i + 1, list(stack)))

    # Try cutting at progressively earlier complete object/array boundaries
    for pos, rem_stack in reversed(last_good_positions):
        snippet = re.sub(r",\s*$", "", s[:pos].rstrip())
        # If the next closing bracket expects an object key/value or array element, remove dangling comma
        closing = "".join("}" if c == "{" else "]" for c in reversed(rem_stack))
        candidate = re.sub(r",\s*([}\]])", r"\1", snippet + closing)
        try:
            parsed = json.loads(candidate, strict=False)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            continue
    return None


def _extract_json_object(text: str) -> dict:
    cleaned = text.strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*\})\s*```", cleaned, flags=re.DOTALL)
    if fence_match:
        cleaned = fence_match.group(1)
    else:
        # Handle opening fence without closing fence (truncated output)
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
        brace_match = re.search(r"(\{.*\})", cleaned, flags=re.DOTALL)
        if brace_match:
            cleaned = brace_match.group(1)
    # Remove trailing commas before } or ]
    cleaned = re.sub(r",\s*([}\]])", r"\1", cleaned)
    try:
        return json.loads(cleaned, strict=False)
    except json.JSONDecodeError:
        repaired = _repair_truncated_json(cleaned)
        if repaired is not None:
            return repaired
        # Fallback: extract individual item objects only for single-section payloads
        if '"sections"' not in cleaned:
            items: list[dict] = []
            for m in re.finditer(r"\{[^{}]*\"label\"[^{}]*\}", cleaned, flags=re.DOTALL):
                try:
                    items.append(json.loads(re.sub(r",\s*\}", "}", m.group(0)), strict=False))
                except json.JSONDecodeError:
                    continue
            if items:
                return {"summary_note": "", "items": items}
        raise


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
            f"Find up to 6 real universities anywhere in the world matching '{query}' "
            f"(optional country hint: '{country_hint or 'worldwide'}'). "
            "If the query matches a multi-campus university system (like 'University of Colorado', "
            "'University of California', 'University of Texas'), list each major campus separately "
            "(e.g. Boulder, Denver, Colorado Springs, Anschutz). "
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
            f"Find up to 6 real universities anywhere in the world matching '{query}' "
            f"(optional country hint: '{country_hint or 'worldwide'}'). "
            "If the query matches a multi-campus university system (like 'University of Colorado', "
            "'University of California', 'University of Texas'), list each major campus separately "
            "(e.g. Boulder, Denver, Colorado Springs, Anschutz). "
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


def _extract_groq_citations(message: object) -> list[str]:
    citations: list[str] = []
    for tool_ev in getattr(message, "executed_tools", None) or []:
        sr = (
            tool_ev.get("search_results")
            if isinstance(tool_ev, dict)
            else getattr(tool_ev, "search_results", None)
        )
        if not sr:
            continue
        results = (
            sr.get("results") if isinstance(sr, dict) else getattr(sr, "results", None)
        ) or []
        for item in results:
            u = item.get("url") if isinstance(item, dict) else getattr(item, "url", None)
            if u:
                citations.append(str(u))
    return citations


class GroqResearchAdapter:
    def __init__(self, api_key: str, model: str) -> None:
        self.client = OpenAI(api_key=api_key, base_url="https://api.groq.com/openai/v1")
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
        groq_tools = cast(list[ChatCompletionToolUnionParam], [{"type": "browser_search"}])
        response = self.client.chat.completions.create(
            model=self.model,
            messages=[{"role": "user", "content": prompt}],
            tools=groq_tools,
        )
        msg = response.choices[0].message
        citations = _extract_groq_citations(msg)
        raw_text = msg.content or "{}"
        parsed = _extract_json_object(raw_text)
        structured = AIResearchStructuredOutput.model_validate(parsed)
        return ProviderResearchResult(
            provider="groq",
            model=self.model,
            structured=structured,
            citations=citations,
            raw_text=raw_text,
        )

    def resolve_unknown_university(
        self, query: str, country_hint: str
    ) -> list[UniversityCandidate]:
        prompt = (
            f"Find up to 6 real universities anywhere in the world matching '{query}' "
            f"(optional country hint: '{country_hint or 'worldwide'}'). "
            "If the query matches a multi-campus university system (like 'University of Colorado', "
            "'University of California', 'University of Texas'), list each major campus separately "
            "(e.g. Boulder, Denver, Colorado Springs, Anschutz). "
            "Do NOT require exact spelling: handle typos, misspellings, phonetic variants, "
            "and short names/abbreviations (e.g., 'standford' -> Stanford, 'oxfrod' -> Oxford). "
            'Return ONLY JSON: {"candidates": [{"canonical_name": "...", '
            '"short_name": "...", "country": "...", "official_domain": "..."}]}'
        )
        # Step 1: Fast lookup via qwen (no browser_search) for well-known universities
        try:
            response = self.client.chat.completions.create(
                model="qwen/qwen3.8-27b",
                messages=[{"role": "user", "content": prompt}],
                max_completion_tokens=400,
            )
            raw_text = response.choices[0].message.content or "{}"
            data = _extract_json_object(raw_text)
            cands = [UniversityCandidate.model_validate(c) for c in data.get("candidates", [])]
            if cands:
                return cands
        except Exception:
            pass

        # Step 2: Live browser_search for regional / less-known universities & colleges
        alt = "openai/gpt-oss-120b" if self.model == "openai/gpt-oss-20b" else "openai/gpt-oss-20b"
        groq_tools = cast(list[ChatCompletionToolUnionParam], [{"type": "browser_search"}])
        last_exc: Exception | None = None
        for m in (self.model, alt):
            try:
                response = self.client.chat.completions.create(
                    model=m,
                    messages=[{"role": "user", "content": prompt}],
                    tools=groq_tools,
                    max_completion_tokens=600,
                )
                raw_text = response.choices[0].message.content or "{}"
                data = _extract_json_object(raw_text)
                cands = [UniversityCandidate.model_validate(c) for c in data.get("candidates", [])]
                if cands:
                    return cands
            except Exception as exc:
                last_exc = exc
                if "429" in str(exc) or "rate_limit" in str(exc).lower():
                    continue
                raise
        if last_exc:
            raise last_exc
        return []


def get_ai_adapter() -> tuple[AIProviderAdapter, str, str]:
    settings = get_settings()
    provider = settings.ai_provider.strip().lower()
    if provider == "groq":
        if not settings.groq_api_key:
            raise ValueError("GROQ_API_KEY is not configured on the backend")
        return (
            GroqResearchAdapter(settings.groq_api_key, settings.groq_model),
            "groq",
            settings.groq_model,
        )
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
