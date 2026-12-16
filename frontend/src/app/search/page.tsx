"use client";

import { useEffect, useState } from "react";
import {
  AlertCircle,
  Check,
  Columns,
  Download,
  ExternalLink,
  Plus,
  RefreshCw,
  RotateCcw,
  Search,
  Sparkles,
} from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { CycleDates } from "@/components/CycleDates";
import { StatusBadge } from "@/components/StatusBadge";
import { aiApi, ApiError } from "@/lib/api";
import type {
  AddToTrackerResponse,
  ProgramCheckResponse,
  SearchSectionName,
  SearchSectionResponse,
  UniversityCandidate,
} from "@/lib/types";
import { useActiveStudent } from "@/lib/useActiveStudent";

const SECTIONS: { key: SearchSectionName; title: string }[] = [
  { key: "overview", title: "Overview" },
  { key: "eligibility", title: "Eligibility" },
  { key: "requirements", title: "Requirements" },
  { key: "deadlines", title: "Deadlines" },
  { key: "cost", title: "Cost (Original & INR)" },
  { key: "scholarships", title: "Scholarships" },
  { key: "financial_aid", title: "Financial Aid" },
  { key: "how_to_apply", title: "How to Apply" },
];

type SectionState = {
  status: "idle" | "loading" | "done" | "partial" | "not_published" | "error";
  data?: SearchSectionResponse;
  error?: string;
};

function mapSectionStatus(secData?: SearchSectionResponse): SectionState {
  if (!secData) return { status: "error", error: "Section missing in response" };
  if (secData.section_status === "ERROR") {
    return { status: "error", data: secData, error: secData.error_reason || "Section search failed" };
  }
  if (secData.section_status === "NOT_PUBLISHED" || secData.items.length === 0) {
    return { status: "not_published", data: secData };
  }
  if (secData.section_status === "PARTIAL") {
    return { status: "partial", data: secData };
  }
  return { status: "done", data: secData };
}

interface SavedComparison {
  university: UniversityCandidate;
  course: string;
  sections: Partial<Record<SearchSectionName, SearchSectionResponse>>;
}

function getCookie(name: string): string | null {
  if (typeof document === "undefined") return null;
  const match = document.cookie.match(new RegExp(`(^| )${name}=([^;]+)`));
  return match ? decodeURIComponent(match[2]) : null;
}

function formatDueRelative(dueDateStr: string | null): string | null {
  if (!dueDateStr) return null;
  const parsed = new Date(`${dueDateStr.replace(/\u2011/g, "-")}T00:00:00`);
  if (Number.isNaN(parsed.getTime())) return null;
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const diffDays = Math.round((parsed.getTime() - today.getTime()) / (1000 * 60 * 60 * 24));
  if (diffDays < 0) return `Passed ${Math.abs(diffDays)}d ago`;
  if (diffDays === 0) return "Due today";
  return `In ${diffDays}d`;
}

export default function UniversitySearchPage() {
  const {
    user,
    students,
    activeStudent,
    selectStudent,
    colleges,
    activeCollegeId,
    selectCollege,
    reloadColleges,
    loading,
  } = useActiveStudent(true);

  const [uniQuery, setUniQuery] = useState("");
  const [course, setCourse] = useState("");
  const [degreeLevel, setDegreeLevel] = useState("Undergraduate");
  const [intake, setIntake] = useState("Fall 2027");
  const [citizenship, setCitizenship] = useState("");
  const [curriculum, setCurriculum] = useState("A-Levels");
  const [gradesSummary, setGradesSummary] = useState("");

  const [candidates, setCandidates] = useState<UniversityCandidate[]>([]);
  const [selectedUni, setSelectedUni] = useState<UniversityCandidate | null>(null);
  const [resolving, setResolving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [sectionStates, setSectionStates] = useState<Record<SearchSectionName, SectionState>>({
    overview: { status: "idle" },
    eligibility: { status: "idle" },
    requirements: { status: "idle" },
    deadlines: { status: "idle" },
    cost: { status: "idle" },
    scholarships: { status: "idle" },
    financial_aid: { status: "idle" },
    how_to_apply: { status: "idle" },
  });

  const [preview, setPreview] = useState<AddToTrackerResponse | null>(null);
  const [addingTracker, setAddingTracker] = useState(false);
  const [internalLeadDays, setInternalLeadDays] = useState(14);
  const [confirmEstimated, setConfirmEstimated] = useState(true);
  const [autoCreateTracker, setAutoCreateTracker] = useState(true);
  const [programCheck, setProgramCheck] = useState<ProgramCheckResponse | null>(null);
  const [confirmUrlInput, setConfirmUrlInput] = useState("");
  const [programConfirmedUrl, setProgramConfirmedUrl] = useState("");
  const [comparisons, setComparisons] = useState<SavedComparison[]>([]);
  const [showCompare, setShowCompare] = useState(false);
  const [verifiedOverrides, setVerifiedOverrides] = useState<Record<string, "Verified" | "Not verified">>({});
  const [manualEntries, setManualEntries] = useState<Record<string, string>>({});

  useEffect(() => {
    try {
      const raw = localStorage.getItem("unitracker_verified_overrides");
      if (raw) setVerifiedOverrides(JSON.parse(raw));
    } catch {
      // ignore
    }
  }, []);

  function toggleVerified(key: string, current: "Verified" | "Not verified") {
    const nextVal: "Verified" | "Not verified" = current === "Verified" ? "Not verified" : "Verified";
    setVerifiedOverrides((prev) => {
      const updated = { ...prev, [key]: nextVal };
      try {
        localStorage.setItem("unitracker_verified_overrides", JSON.stringify(updated));
      } catch {
        // ignore
      }
      return updated;
    });
  }

  function applyManualValue(secKey: SearchSectionName, idx: number, newVal: string) {
    if (!newVal.trim()) return;
    setSectionStates((prev) => {
      const st = prev[secKey];
      if (st.status !== "done" || !st.data) return prev;
      const updatedItems = st.data.items.map((it, i) =>
        i === idx ? { ...it, value: newVal.trim(), status: "Unofficial" as const } : it
      );
      return { ...prev, [secKey]: { ...st, data: { ...st.data, items: updatedItems } } };
    });
  }

  useEffect(() => {
    if (!activeStudent) return;
    setCourse(activeStudent.target_course || "Film Production");
    setDegreeLevel(activeStudent.degree_level || "Undergraduate");
    setIntake(activeStudent.intake || "Fall 2027");
    setCitizenship(activeStudent.citizenship || "");
    setCurriculum(activeStudent.curriculum || "A-Levels");
    setGradesSummary(activeStudent.grades_summary || "");
  }, [activeStudent]);

  async function handleResolve(e: React.FormEvent) {
    e.preventDefault();
    if (!activeStudent || !uniQuery.trim()) return;
    setResolving(true);
    setError(null);
    setSelectedUni(null);
    setCandidates([]);
    setPreview(null);
    try {
      const res = await aiApi.resolveUniversity(
        activeStudent.id,
        uniQuery.trim(),
        "" // Worldwide search without restricting to profile country
      );
      if (res.candidates.length === 1 && res.exact_match) {
        setSelectedUni(res.candidates[0]);
      } else if (res.candidates.length >= 1) {
        setCandidates(res.candidates);
      } else {
        setError("No matching university found. Try the full official name.");
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to resolve university.");
    } finally {
      setResolving(false);
    }
  }

  async function runSingleSection(
    uni: UniversityCandidate,
    sec: SearchSectionName,
    refresh = false
  ): Promise<SearchSectionResponse | null> {
    if (!activeStudent) return null;
    setSectionStates((prev) => ({ ...prev, [sec]: { status: "loading" } }));
    try {
      const res = await aiApi.searchSection(activeStudent.id, {
        canonical_name: uni.canonical_name,
        short_name: uni.short_name,
        country: uni.country,
        official_domain: uni.official_domain,
        course: course.trim() || activeStudent.target_course || "General",
        degree_level: degreeLevel,
        intake,
        citizenship,
        curriculum,
        grades_summary: gradesSummary,
        section: sec,
        refresh,
      });
      setSectionStates((prev) => ({ ...prev, [sec]: mapSectionStatus(res) }));
      return res;
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : "Section failed";
      setSectionStates((prev) => ({ ...prev, [sec]: { status: "error", error: msg } }));
      return null;
    }
  }

  async function handleGetFullDetails(refresh = false, skipProgramCheck = false) {
    if (!selectedUni || !activeStudent) return;
    setError(null);
    setPreview(null);
    setProgramCheck(null);
    const targetCourse = course.trim() || activeStudent.target_course || "General";

    let programIsVerified = true;
    setConfirmUrlInput("");
    setProgramConfirmedUrl("");
    if (!skipProgramCheck) {
      try {
        const chk = await aiApi.checkProgram(activeStudent.id, {
          canonical_name: selectedUni.canonical_name,
          short_name: selectedUni.short_name,
          country: selectedUni.country,
          official_domain: selectedUni.official_domain,
          course: targetCourse,
          degree_level: degreeLevel,
          intake,
        });
        setProgramCheck(chk);
        if (chk.status === "not_offered") {
          return;
        }
        if (chk.status === "could_not_verify") {
          programIsVerified = false;
        }
      } catch {
        programIsVerified = false;
        setProgramCheck({
          status: "could_not_verify",
          canonical_program: "",
          closest_programs: [],
          source_url: "",
          evidence: "",
          reason: "Could not verify program availability automatically; please confirm with an official course URL before adding to tracker.",
        });
      }
    }

    const loadingStates = {} as Record<SearchSectionName, SectionState>;
    for (const s of SECTIONS) {
      loadingStates[s.key] = { status: "loading" };
    }
    setSectionStates(loadingStates);

    try {
      const res = await aiApi.searchAll(activeStudent.id, {
        canonical_name: selectedUni.canonical_name,
        short_name: selectedUni.short_name,
        country: selectedUni.country,
        official_domain: selectedUni.official_domain,
        course: targetCourse,
        degree_level: degreeLevel,
        intake,
        citizenship,
        curriculum,
        grades_summary: gradesSummary,
        refresh,
      });

      const doneStates = {} as Record<SearchSectionName, SectionState>;
      for (const s of SECTIONS) {
        doneStates[s.key] = mapSectionStatus(res.sections[s.key]);
      }
      setSectionStates(doneStates);

      if (autoCreateTracker && programIsVerified && Object.keys(res.sections).length > 0) {
        await submitToTracker(false, res.sections);
      }
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : "Full report failed";
      setError(msg);
      const errorStates = {} as Record<SearchSectionName, SectionState>;
      for (const s of SECTIONS) {
        errorStates[s.key] = { status: "error", error: msg };
      }
      setSectionStates(errorStates);
    }
  }

  function extractYearOneCost(): number | null {
    const costItems = sectionStates.cost.data?.items || [];
    for (const item of costItems) {
      if (
        item.amount_original !== null &&
        (item.label.toLowerCase().includes("total") ||
          item.label.toLowerCase().includes("year") ||
          item.label.toLowerCase().includes("tuition"))
      ) {
        return item.amount_original;
      }
    }
    return null;
  }

  async function submitToTracker(
    previewOnly: boolean,
    overrideSections?: Partial<Record<SearchSectionName, SearchSectionResponse>>
  ) {
    if (!activeStudent || !selectedUni) return;
    setAddingTracker(true);
    setError(null);
    try {
      const reqSec = overrideSections?.requirements ?? sectionStates.requirements.data;
      const howSec = overrideSections?.how_to_apply ?? sectionStates.how_to_apply.data;
      const schSec = overrideSections?.scholarships ?? sectionStates.scholarships.data;
      const aidSec = overrideSections?.financial_aid ?? sectionStates.financial_aid.data;

      const sectionStatuses: Record<string, string> = {};
      for (const s of SECTIONS) {
        const sec = overrideSections?.[s.key] ?? sectionStates[s.key].data;
        if (sec?.section_status) sectionStatuses[s.key] = sec.section_status;
        else if (sectionStates[s.key].error) sectionStatuses[s.key] = "ERROR";
      }

      const allSectionItems = SECTIONS.flatMap((s) => {
        const sec = overrideSections?.[s.key] ?? sectionStates[s.key].data;
        return (sec?.items || []).map((it) => ({ ...it, _section: s.key }));
      });
      const allDeadlines = allSectionItems
        .filter(
          (d) =>
            Boolean(d.due_date || d.official_date || d.expected_date || d.registration_deadline) &&
            d.region_applicable !== false
        )
        .map((d) => ({
          section: d._section,
          label: d.label,
          value: d.value,
          evidence: d.evidence,
          date_type: d.date_type,
          due_date: d.due_date || d.official_date || d.expected_date,
          official_date: d.official_date,
          expected_date: d.expected_date,
          sitting_start: d.sitting_start,
          sitting_end: d.sitting_end,
          registration_deadline: d.registration_deadline,
          registration_time: d.registration_time,
          registration_timezone: d.registration_timezone,
          registration_source_url: d.registration_source_url,
          registration_verified: d.registration_verified,
          registration_lookup_error: d.registration_lookup_error,
          results_date: d.results_date,
          scores_auto_sent: d.scores_auto_sent,
          scores_required_before_submission: d.scores_required_before_submission,
          region_applicable: d.region_applicable,
          source_tag: d.source_tag,
          source_url: d.source_url,
          source_title: d.source_title,
          due_time: d.due_time,
          source_timezone: d.source_timezone,
          verification_status: d.verification_status,
          is_estimated: d.is_estimated,
          estimate_basis: d.estimate_basis,
          cycle_group: d.cycle_group,
        }));

      const res = await aiApi.addToTracker(activeStudent.id, {
        canonical_name: selectedUni.canonical_name,
        short_name: selectedUni.short_name,
        country: selectedUni.country,
        official_domain: selectedUni.official_domain,
        program: course,
        cost_year_one: extractYearOneCost(),
        cost_currency:
          (sectionStates.cost.data?.items || []).find((i) => i.currency)?.currency || undefined,
        deadlines: allDeadlines,
        tasks: [],
        requirements_items: (reqSec?.items || []) as unknown as Record<string, unknown>[],
        how_to_apply_items: (howSec?.items || []) as unknown as Record<string, unknown>[],
        scholarships_items: (schSec?.items || []) as unknown as Record<string, unknown>[],
        financial_aid_items: (aidSec?.items || []) as unknown as Record<string, unknown>[],
        section_statuses: sectionStatuses,
        internal_lead_days: internalLeadDays,
        confirm_estimated: confirmEstimated,
        generate_full_milestones: true,
        owner_code: user?.role === "Parent" ? "F" : user?.role === "Counselor" ? "C" : "S",
        preview_only: previewOnly,
      });
      setPreview(res);
      if (!previewOnly && res.college_id) {
        await reloadColleges();
        selectCollege(res.college_id);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to add to tracker.");
    } finally {
      setAddingTracker(false);
    }
  }

  async function handleAddToTracker(previewOnly: boolean) {
    await submitToTracker(previewOnly);
  }

  function handleSaveCompare() {
    if (!selectedUni) return;
    const sections: Partial<Record<SearchSectionName, SearchSectionResponse>> = {};
    for (const s of SECTIONS) {
      if (sectionStates[s.key].data) sections[s.key] = sectionStates[s.key].data;
    }
    setComparisons((prev) => {
      const filtered = prev.filter(
        (c) => c.university.canonical_name !== selectedUni.canonical_name
      );
      return [...filtered, { university: selectedUni, course, sections }].slice(0, 4);
    });
    setShowCompare(true);
  }

  async function handleDownloadPdf() {
    if (!activeStudent || !selectedUni) return;
    const sections: Record<string, SearchSectionResponse> = {};
    for (const s of SECTIONS) {
      if (sectionStates[s.key].data) sections[s.key] = sectionStates[s.key].data!;
    }
    const csrf = getCookie("csrf_token");
    const res = await fetch(
      `/api/students/${activeStudent.id}/ai/search-report/pdf`,
      {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...(csrf ? { "X-CSRF-Token": csrf } : {}),
        },
        credentials: "include",
        body: JSON.stringify({
          canonical_name: selectedUni.canonical_name,
          course,
          sections,
        }),
      }
    );
    if (!res.ok) return;
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${selectedUni.canonical_name.replace(/\s+/g, "_").toLowerCase()}_report.pdf`;
    a.click();
    URL.revokeObjectURL(url);
  }

  if (loading || !user) {
    return (
      <div className="min-h-screen bg-[#FFFFFF] text-[#000000] flex items-center justify-center p-6">
        <div className="border-2 border-[#000000] p-6 font-bold">Loading University Search…</div>
      </div>
    );
  }

  const anyDone = SECTIONS.some((s) =>
    ["done", "partial", "not_published"].includes(sectionStates[s.key].status)
  );
  const estCost = extractYearOneCost();
  const target = activeStudent?.year_one_net_price_target ?? null;

  return (
    <AppShell
      user={user}
      students={students}
      activeStudent={activeStudent}
      onSelectStudent={selectStudent}
      colleges={colleges}
      activeCollegeId={activeCollegeId}
      onSelectCollege={selectCollege}
    >
      <div className="space-y-6">
        <div className="border-b-2 border-[#000000] pb-3 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2">
          <div>
            <h1 className="text-2xl font-bold">University Search & Full AI Report</h1>
            <p className="text-xs mt-0.5">
              Search any university worldwide (short names and rough spellings/typos work) for an official-source report.
            </p>
          </div>
          {comparisons.length > 0 && (
            <button
              type="button"
              onClick={() => setShowCompare((v) => !v)}
              className="inline-flex items-center gap-1.5 border-2 border-[#000000] bg-[#C9A227] px-3 py-1.5 text-xs font-bold cursor-pointer"
            >
              <Columns className="w-4 h-4" /> Compare ({comparisons.length}/4)
            </button>
          )}
        </div>

        {error && (
          <div role="alert" className="border-2 border-[#000000] bg-[#C9A227] p-3 flex items-center gap-2 text-sm font-bold">
            <AlertCircle className="w-4 h-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        {/* Step 1: Search & Editable Profile Context */}
        <form onSubmit={handleResolve} className="border-2 border-[#000000] p-4 bg-[#FFFFFF] space-y-4">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label htmlFor="uniQuery" className="block text-xs font-bold mb-1">
                University name (or short name)
              </label>
              <input
                id="uniQuery"
                type="text"
                required
                placeholder="Any university worldwide (e.g., USC, Oxfrod, Standford, ETH Zurich)"
                value={uniQuery}
                onChange={(e) => setUniQuery(e.target.value)}
                className="w-full border-2 border-[#000000] px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label htmlFor="courseInput" className="block text-xs font-bold mb-1">
                Course / Program
              </label>
              <input
                id="courseInput"
                type="text"
                required
                placeholder="e.g., Film Production"
                value={course}
                onChange={(e) => setCourse(e.target.value)}
                className="w-full border-2 border-[#000000] px-3 py-2 text-sm"
              />
            </div>
          </div>

          <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
            <div>
              <label htmlFor="degreeInput" className="block text-xs font-bold mb-1">Degree</label>
              <input
                id="degreeInput"
                type="text"
                value={degreeLevel}
                onChange={(e) => setDegreeLevel(e.target.value)}
                className="w-full border border-[#000000] px-2 py-1 text-xs"
              />
            </div>
            <div>
              <label htmlFor="intakeInput" className="block text-xs font-bold mb-1">Intake</label>
              <input
                id="intakeInput"
                type="text"
                value={intake}
                onChange={(e) => setIntake(e.target.value)}
                className="w-full border border-[#000000] px-2 py-1 text-xs"
              />
            </div>
            <div>
              <label htmlFor="citizenInput" className="block text-xs font-bold mb-1">Citizenship</label>
              <input
                id="citizenInput"
                type="text"
                value={citizenship}
                onChange={(e) => setCitizenship(e.target.value)}
                className="w-full border border-[#000000] px-2 py-1 text-xs"
              />
            </div>
            <div>
              <label htmlFor="currInput" className="block text-xs font-bold mb-1">Curriculum</label>
              <input
                id="currInput"
                type="text"
                value={curriculum}
                onChange={(e) => setCurriculum(e.target.value)}
                className="w-full border border-[#000000] px-2 py-1 text-xs"
              />
            </div>
            <div>
              <label htmlFor="gradesInput" className="block text-xs font-bold mb-1">Grades</label>
              <input
                id="gradesInput"
                type="text"
                value={gradesSummary}
                onChange={(e) => setGradesSummary(e.target.value)}
                className="w-full border border-[#000000] px-2 py-1 text-xs"
              />
            </div>
          </div>

          <button
            type="submit"
            disabled={resolving}
            className="inline-flex items-center gap-2 border-2 border-[#000000] bg-[#C9A227] hover:bg-[#000000] hover:text-[#FFFFFF] font-bold text-sm px-4 py-2 cursor-pointer"
          >
            <Search className="w-4 h-4" />
            {resolving ? "Finding university…" : "Find University"}
          </button>
        </form>

        {/* Candidate Confirmation (ambiguous OR typo match) */}
        {candidates.length >= 1 && (
          <div className="border-2 border-[#000000] p-4 bg-[#FFFFFF] space-y-2">
            <div className="font-bold text-sm">
              {candidates.length > 1
                ? "Multiple matches found — select one to confirm:"
                : "Please confirm this university match (spelling differed from exact name/alias):"}
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
              {candidates.map((c) => (
                <button
                  key={`${c.canonical_name}-${c.official_domain}`}
                  type="button"
                  onClick={() => {
                    setSelectedUni(c);
                    setCandidates([]);
                  }}
                  className="text-left border-2 border-[#000000] p-3 bg-[#FFFFFF] hover:bg-[#C9A227] cursor-pointer"
                >
                  <div className="font-bold text-sm">{c.canonical_name}</div>
                  <div className="text-xs">
                    {c.short_name} · {c.country} · <strong>{c.official_domain}</strong>
                  </div>
                </button>
              ))}
            </div>
          </div>
        )}

        {/* Confirmed University + Action Bar */}
        {selectedUni && (
          <div className="border-2 border-[#000000] p-4 bg-[#C9A227] flex flex-col md:flex-row md:items-center md:justify-between gap-3">
            <div>
              <div className="text-xs font-bold">CONFIRMED UNIVERSITY</div>
              <div className="text-xl font-bold">{selectedUni.canonical_name}</div>
              <div className="text-xs font-semibold">
                {selectedUni.country} · {selectedUni.official_domain} · {course} ({degreeLevel}, {intake})
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <label className="inline-flex items-center gap-1.5 border border-[#000000] bg-[#FFFFFF] px-2.5 py-2 text-xs font-bold cursor-pointer">
                <input
                  type="checkbox"
                  checked={autoCreateTracker}
                  onChange={(e) => setAutoCreateTracker(e.target.checked)}
                  className="w-3.5 h-3.5 accent-[#000000]"
                />
                <span>Auto-prepare tracker</span>
              </label>
              <button
                type="button"
                onClick={() => handleGetFullDetails(false)}
                className="inline-flex items-center gap-1.5 border-2 border-[#000000] bg-[#FFFFFF] hover:bg-[#000000] hover:text-[#FFFFFF] font-bold text-sm px-4 py-2 cursor-pointer"
              >
                <Sparkles className="w-4 h-4" /> Get Full Details
              </button>
              {anyDone && (
                <>
                  <button
                    type="button"
                    onClick={() => handleGetFullDetails(true)}
                    className="inline-flex items-center gap-1 border-2 border-[#000000] bg-[#FFFFFF] font-bold text-xs px-3 py-2 cursor-pointer"
                  >
                    <RefreshCw className="w-3.5 h-3.5" /> Refresh
                  </button>
                  <button
                    type="button"
                    disabled={
                      addingTracker ||
                      (programCheck?.status === "could_not_verify" && !programConfirmedUrl)
                    }
                    title={
                      programCheck?.status === "could_not_verify" && !programConfirmedUrl
                        ? "Confirm an official course URL first"
                        : "Add to my tracker"
                    }
                    onClick={() => handleAddToTracker(true)}
                    className="inline-flex items-center gap-1 border-2 border-[#000000] bg-[#FFFFFF] font-bold text-xs px-3 py-2 cursor-pointer disabled:opacity-50"
                  >
                    <Plus className="w-3.5 h-3.5" /> Add to my tracker
                  </button>
                  <button
                    type="button"
                    onClick={handleSaveCompare}
                    className="inline-flex items-center gap-1 border-2 border-[#000000] bg-[#FFFFFF] font-bold text-xs px-3 py-2 cursor-pointer"
                  >
                    <Columns className="w-3.5 h-3.5" /> Compare
                  </button>
                  <button
                    type="button"
                    onClick={handleDownloadPdf}
                    className="inline-flex items-center gap-1 border-2 border-[#000000] bg-[#FFFFFF] font-bold text-xs px-3 py-2 cursor-pointer"
                  >
                    <Download className="w-3.5 h-3.5" /> Download PDF
                  </button>
                </>
              )}
            </div>
          </div>
        )}

        {/* Add to Tracker Preview */}
        {preview && (
          <div className="border-2 border-[#000000] p-4 bg-[#FFFFFF] space-y-3">
            <div className="font-bold text-base">
              {preview.preview_only
                ? "Add to Tracker — Preview (Duplicates will be skipped)"
                : `Added to Tracker: ${preview.created_college ? "1 college, " : ""}${preview.created_milestones} milestones, ${preview.created_deadlines} deadlines, ${preview.created_tasks} tasks, ${preview.created_reminders} reminders (${preview.skipped_duplicates} duplicates skipped${preview.needs_recheck_count ? `, ${preview.needs_recheck_count} marked Needs recheck` : ""})`}
            </div>
            <div className="space-y-1 text-xs">
              {preview.items.map((it, idx) => (
                <div key={idx} className="border border-[#000000] px-2.5 py-1.5 flex justify-between">
                  <span>
                    <strong>[{it.kind.toUpperCase()}]</strong> {it.title} — {it.detail}
                  </span>
                  <span className="font-bold">{it.is_duplicate ? "Duplicate (skip)" : "New"}</span>
                </div>
              ))}
            </div>
            {preview.preview_only && (
              <div className="space-y-3 pt-2 border-t border-[#000000]">
                <div className="flex flex-wrap items-center gap-4 text-xs font-bold">
                  <label className="flex items-center gap-2">
                    <span>Internal target lead (days before official):</span>
                    <input
                      type="number"
                      min={0}
                      max={90}
                      value={internalLeadDays}
                      onChange={(e) => setInternalLeadDays(Number(e.target.value))}
                      className="w-16 border border-[#000000] px-1.5 py-0.5 text-xs"
                    />
                  </label>
                  <label className="flex items-center gap-1.5">
                    <input
                      type="checkbox"
                      checked={confirmEstimated}
                      onChange={(e) => setConfirmEstimated(e.target.checked)}
                      className="w-4 h-4 accent-[#000000]"
                    />
                    <span>Confirm & include estimated dates for reminders/milestones/tasks</span>
                  </label>
                </div>
                <div className="flex gap-2">
                  <button
                    type="button"
                    disabled={addingTracker}
                    onClick={() => handleAddToTracker(true)}
                    className="border-2 border-[#000000] bg-[#FFFFFF] font-bold text-xs px-3 py-2 cursor-pointer"
                  >
                    Refresh Preview
                  </button>
                  <button
                    type="button"
                    disabled={addingTracker}
                    onClick={() => handleAddToTracker(false)}
                    className="inline-flex items-center gap-1.5 border-2 border-[#000000] bg-[#C9A227] font-bold text-sm px-4 py-2 cursor-pointer"
                  >
                    <Check className="w-4 h-4" /> Confirm & Add to Tracker
                  </button>
                </div>
              </div>
            )}
          </div>
        )}

        {/* Report Summary Card + Application Rounds Timeline */}
        {anyDone && (() => {
          const dlItems = sectionStates.deadlines.data?.items || [];
          const eligItems = sectionStates.eligibility.data?.items || [];
          const reqItems = sectionStates.requirements.data?.items || [];
          const costItems = sectionStates.cost.data?.items || [];
          const schItems = sectionStates.scholarships.data?.items || [];
          const todayMs = new Date().setHours(0, 0, 0, 0);

          const futureDls = dlItems
            .filter((d) => d.due_date && new Date(d.due_date).getTime() >= todayMs)
            .sort((a, b) => (a.due_date || "").localeCompare(b.due_date || ""));
          const nextDl = futureDls[0];
          const daysLeft = nextDl?.due_date
            ? Math.ceil((new Date(nextDl.due_date).getTime() - todayMs) / 86400000)
            : null;
          const applyBy = nextDl?.due_date
            ? new Date(new Date(nextDl.due_date).getTime() - 3 * 86400000).toISOString().slice(0, 10)
            : null;
          const tuitionIt = costItems.find((c) => c.label.toLowerCase().includes("tuition") && c.value !== "Not found");
          const testsIt = eligItems.find((e) => /sat|act|tmua|esat|test/i.test(e.label) && e.value !== "Not found")
            || reqItems.find((r) => /test|tmua|esat|sat|act/i.test(r.label) && r.value !== "Not found");
          const langIt = eligItems.find((e) => /english|ielts|toefl|language|hsk/i.test(e.label) && e.value !== "Not found");
          const docsIt = reqItems.filter((r) => /transcript|document|lor|recommendation|essay|sop/i.test(r.label) && r.value !== "Not found");
          const schCount = schItems.filter((s) => s.value !== "Not found").length;

          return (
            <div className="border-2 border-[#000000] p-4 bg-[#FFFFFF] space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b-2 border-[#000000] pb-2">
                <h2 className="font-bold text-base">Quick Summary — {selectedUni?.canonical_name}</h2>
                {nextDl && (
                  <span className="border border-[#000000] bg-[#C9A227] px-2.5 py-0.5 text-xs font-bold">
                    Next: {nextDl.due_date} ({daysLeft}d left)
                  </span>
                )}
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
                <div className="border border-[#000000] p-2.5">
                  <div className="font-bold uppercase">Next Deadline &amp; Apply By</div>
                  <div className="font-bold text-sm mt-0.5">{nextDl?.due_date || "Not announced"}</div>
                  <div>{applyBy ? `Apply by: ${applyBy} (3d early)` : "Check official site"}</div>
                </div>
                <div className="border border-[#000000] p-2.5">
                  <div className="font-bold uppercase">Tuition (Original + INR)</div>
                  <div className="font-bold text-sm mt-0.5">{tuitionIt ? tuitionIt.value : "Not announced"}</div>
                  <div>{tuitionIt?.amount_inr ? `~INR ${tuitionIt.amount_inr.toLocaleString()}` : "See Cost section"}</div>
                </div>
                <div className="border border-[#000000] p-2.5">
                  <div className="font-bold uppercase">Tests &amp; Language</div>
                  <div className="mt-0.5"><strong>Tests:</strong> {testsIt?.value || "See Eligibility"}</div>
                  <div><strong>Language:</strong> {langIt?.value || "See Eligibility"}</div>
                </div>
                <div className="border border-[#000000] p-2.5">
                  <div className="font-bold uppercase">Documents &amp; Scholarships</div>
                  <div className="mt-0.5"><strong>Docs:</strong> {docsIt.length > 0 ? `${docsIt.length} items found` : "See Requirements"}</div>
                  <div><strong>Scholarships:</strong> {schCount} found</div>
                </div>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
                <div className="border border-[#000000] p-2.5">
                  <div className="font-bold uppercase mb-1">Your Next 3 Steps</div>
                  <ol className="list-decimal list-inside space-y-0.5">
                    <li>Check {langIt ? "language" : "eligibility"} &amp; {testsIt ? "test" : "document"} requirements</li>
                    <li>Click <strong>Add to my tracker</strong> to generate milestones &amp; reminders</li>
                    <li>Aim to submit by <strong>{applyBy || "3 days before official deadline"}</strong></li>
                  </ol>
                </div>
                <div className="border border-[#000000] p-2.5">
                  <div className="font-bold uppercase mb-1">Application Rounds Timeline</div>
                  {dlItems.filter((d) => d.due_date).length === 0 ? (
                    <div>No dated rounds found yet.</div>
                  ) : (
                    <div className="flex flex-wrap gap-2">
                      {dlItems
                        .filter((d) => d.due_date)
                        .map((d, i) => {
                          const ms = new Date(d.due_date!).getTime();
                          const state =
                            ms < todayMs
                              ? "Closed"
                              : d.sitting_start && new Date(d.sitting_start).getTime() <= todayMs
                                ? "Open now"
                                : "Upcoming";
                          return (
                            <span key={i} className="border border-[#000000] px-2 py-1 bg-[#FFFFFF]">
                              <strong>{state}:</strong> {d.label} ({d.due_date})
                            </span>
                          );
                        })}
                    </div>
                  )}
                </div>
              </div>
            </div>
          );
        })()}

        {/* Estimated Net Price vs Target */}
        {anyDone && (
          <div className="border-2 border-[#000000] p-4 bg-[#FFFFFF]">
            <div className="text-xs font-bold mb-1">
              ESTIMATE ONLY — Unawarded scholarships are NOT counted as confirmed
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-sm">
              <div className="border border-[#000000] p-3">
                <div className="text-xs font-bold">Estimated Year-1 Cost</div>
                <div className="text-lg font-bold">
                  {estCost !== null ? estCost.toLocaleString() : "Not found"}
                </div>
              </div>
              <div className="border border-[#000000] p-3">
                <div className="text-xs font-bold">Your Year-One Net Price Target</div>
                <div className="text-lg font-bold">
                  {target !== null ? `${activeStudent?.budget_currency} ${target.toLocaleString()}` : "Not set"}
                </div>
              </div>
              <div className="border border-[#000000] p-3 bg-[#C9A227]">
                <div className="text-xs font-bold">Gap vs Target (Before Aid)</div>
                <div className="text-lg font-bold">
                  {estCost !== null && target !== null
                    ? estCost <= target
                      ? "Within target"
                      : `+${(estCost - target).toLocaleString()} above target`
                    : "Awaiting figures"}
                </div>
              </div>
            </div>
            {(() => {
              const costLabels = (sectionStates.cost.data?.items || []).map((i) => i.label.toLowerCase());
              const expectedComponents = ["tuition", "fees", "housing", "food", "insurance", "books", "travel"];
              const missingComps = expectedComponents.filter(
                (comp) => !costLabels.some((lbl) => lbl.includes(comp))
              );
              return missingComps.length > 0 ? (
                <div className="text-xs mt-2 pt-2 border-t border-[#000000]">
                  Missing cost components: <strong>{missingComps.join(", ")}</strong>
                </div>
              ) : null;
            })()}
          </div>
        )}

        {/* Missing Information Checklist */}
        {selectedUni && anyDone && (() => {
          const missingList: { secKey: SearchSectionName; secTitle: string; idx: number; label: string; checkUrl: string }[] = [];
          for (const s of SECTIONS) {
            const st = sectionStates[s.key];
            if (["done", "partial"].includes(st.status) && st.data) {
              st.data.items.forEach((it, idx) => {
                if (it.value.trim().toLowerCase() === "not found" || it.status === "Not found") {
                  missingList.push({
                    secKey: s.key,
                    secTitle: s.title,
                    idx,
                    label: it.label,
                    checkUrl: it.official_page_to_check || it.source_url,
                  });
                }
              });
            }
          }
          if (missingList.length === 0) return null;
          return (
            <div className="border-2 border-[#000000] p-4 bg-[#FFFFFF] space-y-2">
              <div className="flex items-center justify-between">
                <h2 className="font-bold text-sm">Missing Information Checklist ({missingList.length})</h2>
              </div>
              <div className="space-y-2 text-xs">
                {missingList.map((m) => {
                  const mKey = `${m.secKey}:${m.idx}`;
                  return (
                    <div key={mKey} className="border border-[#000000] p-2 flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                      <div>
                        <strong>[{m.secTitle}] {m.label}</strong>
                        {m.checkUrl && (
                          <a href={m.checkUrl} target="_blank" rel="noreferrer" className="ml-2 underline">
                            Check official page
                          </a>
                        )}
                      </div>
                      <div className="flex items-center gap-1.5">
                        <input
                          type="text"
                          placeholder="Enter manually…"
                          value={manualEntries[mKey] || ""}
                          onChange={(e) => setManualEntries((p) => ({ ...p, [mKey]: e.target.value }))}
                          className="border border-[#000000] px-2 py-1 text-xs"
                        />
                        <button
                          type="button"
                          onClick={() => applyManualValue(m.secKey, m.idx, manualEntries[mKey] || "")}
                          className="border border-[#000000] bg-[#C9A227] px-2 py-1 font-bold cursor-pointer"
                        >
                          Save
                        </button>
                        <button
                          type="button"
                          onClick={() => runSingleSection(selectedUni, m.secKey, true)}
                          className="border border-[#000000] bg-[#FFFFFF] px-2 py-1 font-bold cursor-pointer"
                        >
                          Find via AI
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          );
        })()}

        {programCheck && programCheck.status === "not_offered" && selectedUni && (
          <div className="border-2 border-[#000000] bg-[#C9A227] p-4 space-y-2 text-sm">
            <div className="font-bold">
              Program not offered: {selectedUni.canonical_name} does not appear to offer &ldquo;{course}&rdquo; ({degreeLevel}).
            </div>
            {programCheck.reason && <p className="text-xs">{programCheck.reason}</p>}
            {programCheck.closest_programs.length > 0 && (
              <div className="space-y-1">
                <div className="text-xs font-bold">Closest real programs found (click to select):</div>
                <div className="flex flex-wrap gap-2">
                  {programCheck.closest_programs.map((prog) => (
                    <button
                      key={prog}
                      type="button"
                      onClick={() => {
                        setCourse(prog);
                        setProgramCheck(null);
                      }}
                      className="border-2 border-[#000000] bg-[#FFFFFF] hover:bg-[#000000] hover:text-[#FFFFFF] px-2.5 py-1 text-xs font-bold cursor-pointer"
                    >
                      {prog}
                    </button>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}

        {programCheck && programCheck.status === "could_not_verify" && (
          <div className="border-2 border-[#000000] bg-[#FFFFFF] p-4 text-xs space-y-2">
            <div className="font-bold">
              Could not verify program availability automatically ({programCheck.reason || "unverified"}).
            </div>
            {programConfirmedUrl ? (
              <div className="font-semibold">
                Confirmed with official course URL: <span className="underline">{programConfirmedUrl}</span> (Add to tracker unlocked).
              </div>
            ) : (
              <div className="flex flex-wrap items-center gap-2">
                <input
                  type="url"
                  placeholder="https://official-university-domain/course-page"
                  value={confirmUrlInput}
                  onChange={(e) => setConfirmUrlInput(e.target.value)}
                  className="flex-1 min-w-[240px] border-2 border-[#000000] bg-[#FFFFFF] px-2.5 py-1 text-xs"
                />
                <button
                  type="button"
                  onClick={() => {
                    if (confirmUrlInput.trim().startsWith("http")) {
                      setProgramConfirmedUrl(confirmUrlInput.trim());
                    }
                  }}
                  className="border-2 border-[#000000] bg-[#C9A227] px-3 py-1 font-bold text-xs cursor-pointer"
                >
                  Confirm Official Course URL
                </button>
              </div>
            )}
          </div>
        )}

        {/* Live Progress & 8 Report Sections */}
        {selectedUni && (
          <div className="space-y-4">
            <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-8 gap-2 text-xs">
              {SECTIONS.map((s) => {
                const st = sectionStates[s.key];
                return (
                  <div
                    key={s.key}
                    className={`border-2 border-[#000000] p-2 font-bold ${
                      st.status === "done" || st.status === "partial"
                        ? "bg-[#C9A227]"
                        : st.status === "error"
                        ? "bg-[#000000] text-[#FFFFFF]"
                        : "bg-[#FFFFFF]"
                    }`}
                  >
                    <div>{s.title}</div>
                    <div className="text-[11px] uppercase mt-0.5">{st.status}</div>
                  </div>
                );
              })}
            </div>

            {SECTIONS.map((s) => {
              const st = sectionStates[s.key];
              if (st.status === "idle") return null;
              return (
                <div key={s.key} className="border-2 border-[#000000] bg-[#FFFFFF]">
                  <div className="border-b-2 border-[#000000] px-4 py-2.5 bg-[#C9A227] flex items-center justify-between">
                    <h2 className="font-bold text-base">{s.title}</h2>
                    {(st.status === "error" ||
                      st.status === "done" ||
                      st.status === "partial" ||
                      st.status === "not_published") && (
                      <button
                        type="button"
                        onClick={() => runSingleSection(selectedUni, s.key, true)}
                        className="inline-flex items-center gap-1 border border-[#000000] bg-[#FFFFFF] px-2.5 py-1 text-xs font-bold cursor-pointer"
                      >
                        <RotateCcw className="w-3.5 h-3.5" /> Retry Section
                      </button>
                    )}
                  </div>
                  <div className="p-4">
                    {st.status === "loading" && <p className="text-sm font-bold">Searching official sources…</p>}
                    {st.status === "error" && (
                      <p className="text-sm font-bold">
                        {st.error || "Section search failed. Click Retry Section to try again."}
                      </p>
                    )}
                    {(st.status === "done" || st.status === "partial" || st.status === "not_published") && st.data && (
                      <div className="space-y-2">
                        {st.data.summary_note && (
                          <p className="text-xs font-semibold pb-1">{st.data.summary_note}</p>
                        )}
                        {st.data.items.length === 0 ? (
                          <p className="text-xs font-semibold">
                            No details returned for {s.title}. Click <strong>Retry Section</strong> above to search this section directly.
                          </p>
                        ) : null}
                        {st.data.items.map((item, idx) => (
                          <div key={idx} className="border border-[#000000] p-3 text-sm space-y-1">
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <span className="font-bold">{item.label}</span>
                              <div className="flex items-center gap-2 flex-wrap">
                                {item.source_tag && (
                                  <span className="border border-[#000000] bg-[#C9A227] px-1.5 py-0.5 text-xs font-bold">
                                    {item.source_tag}
                                  </span>
                                )}
                                {item.academic_year && (
                                  <span className="border border-[#000000] px-1.5 py-0.5 text-xs font-semibold">
                                    {item.academic_year}
                                  </span>
                                )}
                                <button
                                  type="button"
                                  onClick={() => {
                                    const vKey = `${selectedUni.canonical_name}:${s.key}:${item.label}`;
                                    const cur = verifiedOverrides[vKey] || item.verification_status;
                                    toggleVerified(vKey, cur);
                                  }}
                                  className="cursor-pointer"
                                  title="Click to toggle Verified status"
                                >
                                  <StatusBadge
                                    status={
                                      verifiedOverrides[`${selectedUni.canonical_name}:${s.key}:${item.label}`] ||
                                      item.verification_status
                                    }
                                  />
                                </button>
                              </div>
                            </div>
                            <div className="font-semibold">{item.value}</div>
                            {item.evidence && (
                              <div className="text-xs">
                                <strong>Evidence:</strong> {item.evidence}
                              </div>
                            )}
                            {(item.sitting_start || item.registration_deadline || item.region_scope) && (
                              <div className="text-xs space-x-2">
                                {item.sitting_start && (
                                  <span>
                                    <strong>Sitting:</strong> {item.sitting_start}
                                    {item.sitting_end ? ` to ${item.sitting_end}` : ""}
                                  </span>
                                )}
                                {item.registration_deadline && (
                                  <span>
                                    <strong>Reg deadline:</strong> {item.registration_deadline}
                                  </span>
                                )}
                                {item.region_scope && (
                                  <span>
                                    <strong>Region:</strong> {item.region_scope}
                                  </span>
                                )}
                                {item.region_applicable === false && (
                                  <span className="border border-[#000000] px-1.5 py-0.5 font-bold">
                                    Not applicable for your region
                                  </span>
                                )}
                                {item.region_applicable === null && (
                                  <span className="border border-[#000000] bg-[#C9A227] px-1.5 py-0.5 font-bold">
                                    Verify region eligibility
                                  </span>
                                )}
                              </div>
                            )}
                            {(Boolean(item.date_type) || s.key === "deadlines" || s.key === "scholarships") &&
                              (item.cycle_dates || item.official_date || item.expected_date || item.due_date) && (
                                <CycleDates cycleDates={item.cycle_dates} intake={intake} />
                              )}
                            {item.is_estimated && (
                              <div className="border border-[#000000] bg-[#C9A227] px-2 py-1 text-xs font-bold">
                                Estimated, not official
                                {item.estimate_basis ? ` — ${item.estimate_basis}` : ""}
                              </div>
                            )}
                            {s.key === "deadlines" && (
                              <div className="text-xs font-semibold">
                                Cycle group:{" "}
                                <strong>
                                  {item.cycle_group === "passed"
                                    ? "Passed"
                                    : item.cycle_group === "next_cycle"
                                    ? "Next cycle (Estimated, not official)"
                                    : "Current cycle"}
                                </strong>
                              </div>
                            )}
                            {(Boolean(item.date_type) || s.key === "deadlines" || s.key === "scholarships") &&
                              formatDueRelative(item.due_date) && (
                                <div className="text-xs font-bold">
                                  Timing: {formatDueRelative(item.due_date)}
                                </div>
                              )}
                            {item.ist_datetime && (
                              <div className="text-xs font-bold">IST: {item.ist_datetime}</div>
                            )}
                            {item.amount_inr !== null && (
                              <div className="text-xs font-bold">
                                INR {item.amount_inr.toLocaleString()}{" "}
                                {item.exchange_rate_info ? `(${item.exchange_rate_info})` : ""}
                              </div>
                            )}
                            {item.international_allowed && (
                              <div className="text-xs">International allowed: {item.international_allowed}</div>
                            )}
                            <div className="text-xs flex flex-wrap gap-3 pt-1">
                              {item.source_url && (
                                <a
                                  href={item.source_url}
                                  target="_blank"
                                  rel="noreferrer"
                                  className="inline-flex items-center gap-1 underline font-semibold"
                                >
                                  Source <ExternalLink className="w-3 h-3" />
                                </a>
                              )}
                              {item.official_page_to_check && item.value.toLowerCase() === "not found" && (
                                <a
                                  href={item.official_page_to_check}
                                  target="_blank"
                                  rel="noreferrer"
                                  className="inline-flex items-center gap-1 underline font-semibold"
                                >
                                  Official page to check <ExternalLink className="w-3 h-3" />
                                </a>
                              )}
                              <span>Checked: {new Date(item.last_checked_at).toLocaleDateString()}</span>
                            </div>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        )}

        {/* Compare Drawer (up to 4) */}
        {showCompare && comparisons.length > 0 && (
          <div className="border-2 border-[#000000] bg-[#FFFFFF] overflow-x-auto">
            <div className="border-b-2 border-[#000000] px-4 py-2.5 bg-[#C9A227] font-bold">
              Side-by-Side Comparison ({comparisons.length}/4)
            </div>
            <table className="w-full text-left border-collapse text-xs">
              <thead>
                <tr className="border-b-2 border-[#000000]">
                  <th className="p-2 font-bold">Metric</th>
                  {comparisons.map((c) => (
                    <th key={c.university.canonical_name} className="p-2 font-bold">
                      {c.university.canonical_name}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                <tr className="border-b border-[#000000]">
                  <td className="p-2 font-bold">Course</td>
                  {comparisons.map((c) => (
                    <td key={c.university.canonical_name} className="p-2">{c.course}</td>
                  ))}
                </tr>
                <tr className="border-b border-[#000000]">
                  <td className="p-2 font-bold">Deadlines</td>
                  {comparisons.map((c) => (
                    <td key={c.university.canonical_name} className="p-2 space-y-2 min-w-[260px]">
                      {(c.sections.deadlines?.items || []).length === 0
                        ? "Not found"
                        : (c.sections.deadlines?.items || []).map((i, idx) => (
                            <div key={idx} className="space-y-1">
                              <div className="font-bold">{i.label}: {i.value}</div>
                              <CycleDates cycleDates={i.cycle_dates} intake={intake} compact />
                            </div>
                          ))}
                    </td>
                  ))}
                </tr>
                <tr className="border-b border-[#000000]">
                  <td className="p-2 font-bold">Costs</td>
                  {comparisons.map((c) => (
                    <td key={c.university.canonical_name} className="p-2">
                      {(c.sections.cost?.items || []).slice(0, 2).map((i) => `${i.label}: ${i.value}`).join("; ") || "—"}
                    </td>
                  ))}
                </tr>
              </tbody>
            </table>
          </div>
        )}
      </div>
    </AppShell>
  );
}
