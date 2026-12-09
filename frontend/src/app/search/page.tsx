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
import { StatusBadge } from "@/components/StatusBadge";
import { aiApi, ApiError } from "@/lib/api";
import type {
  AddToTrackerResponse,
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
  status: "idle" | "loading" | "done" | "error";
  data?: SearchSectionResponse;
  error?: string;
};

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
  const { user, students, activeStudent, selectStudent, loading } = useActiveStudent(true);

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
  const [confirmEstimated, setConfirmEstimated] = useState(false);
  const [comparisons, setComparisons] = useState<SavedComparison[]>([]);
  const [showCompare, setShowCompare] = useState(false);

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
  ) {
    if (!activeStudent) return;
    setSectionStates((prev) => ({ ...prev, [sec]: { status: "loading" } }));
    try {
      const data = await aiApi.searchSection(activeStudent.id, {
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
      setSectionStates((prev) => ({ ...prev, [sec]: { status: "done", data } }));
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : "Section failed";
      setSectionStates((prev) => ({ ...prev, [sec]: { status: "error", error: msg } }));
    }
  }

  async function handleGetFullDetails(refresh = false) {
    if (!selectedUni) return;
    setError(null);
    setPreview(null);
    // Run 2 sections at a time to stay well within free-tier TPM/TPD limits
    for (let i = 0; i < SECTIONS.length; i += 2) {
      const batch = SECTIONS.slice(i, i + 2);
      await Promise.allSettled(
        batch.map((s) => runSingleSection(selectedUni, s.key, refresh))
      );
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

  async function handleAddToTracker(previewOnly: boolean) {
    if (!activeStudent || !selectedUni) return;
    setAddingTracker(true);
    setError(null);
    try {
      const allDeadlines = [
        ...(sectionStates.deadlines.data?.items || []),
        ...(sectionStates.scholarships.data?.items || []),
      ]
        .filter((d) => Boolean(d.due_date))
        .map((d) => ({
          label: d.label,
          due_date: d.due_date,
          due_time: d.due_time,
          source_timezone: d.source_timezone,
          verification_status: d.verification_status,
          is_estimated: d.is_estimated,
          estimate_basis: d.estimate_basis,
          cycle_group: d.cycle_group,
        }));
      const tasks = (sectionStates.how_to_apply.data?.items || [])
        .slice(0, 8)
        .map((t) => ({
          title: `${selectedUni.short_name || selectedUni.canonical_name}: ${t.label}`,
          detail: t.value,
          due_date: t.due_date,
        }));

      const res = await aiApi.addToTracker(activeStudent.id, {
        canonical_name: selectedUni.canonical_name,
        short_name: selectedUni.short_name,
        country: selectedUni.country,
        official_domain: selectedUni.official_domain,
        program: course,
        cost_year_one: extractYearOneCost(),
        deadlines: allDeadlines,
        tasks,
        internal_lead_days: internalLeadDays,
        confirm_estimated: confirmEstimated,
        preview_only: previewOnly,
      });
      setPreview(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to add to tracker.");
    } finally {
      setAddingTracker(false);
    }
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

  const anyDone = SECTIONS.some((s) => sectionStates[s.key].status === "done");
  const estCost = extractYearOneCost();
  const target = activeStudent?.year_one_net_price_target ?? null;

  return (
    <AppShell
      user={user}
      students={students}
      activeStudent={activeStudent}
      onSelectStudent={selectStudent}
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
                    disabled={addingTracker}
                    onClick={() => handleAddToTracker(true)}
                    className="inline-flex items-center gap-1 border-2 border-[#000000] bg-[#FFFFFF] font-bold text-xs px-3 py-2 cursor-pointer"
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
                : `Added to Tracker: ${preview.created_college ? "1 college, " : ""}${preview.created_milestones} milestones, ${preview.created_deadlines} deadlines, ${preview.created_tasks} tasks (${preview.skipped_duplicates} duplicates skipped)`}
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
                      st.status === "done"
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
                    {st.status === "error" && (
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
                    {st.status === "error" && <p className="text-sm font-bold">{st.error}</p>}
                    {st.status === "done" && st.data && (
                      <div className="space-y-2">
                        {st.data.summary_note && (
                          <p className="text-xs font-semibold pb-1">{st.data.summary_note}</p>
                        )}
                        {st.data.items.map((item, idx) => (
                          <div key={idx} className="border border-[#000000] p-3 text-sm space-y-1">
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <span className="font-bold">{item.label}</span>
                              <div className="flex items-center gap-2">
                                {item.academic_year && (
                                  <span className="border border-[#000000] px-1.5 py-0.5 text-xs font-semibold">
                                    {item.academic_year}
                                  </span>
                                )}
                                <StatusBadge status={item.verification_status} />
                              </div>
                            </div>
                            <div className="font-semibold">{item.value}</div>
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
                            {formatDueRelative(item.due_date) && (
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
                    <td key={c.university.canonical_name} className="p-2">
                      {(c.sections.deadlines?.items || []).map((i) => `${i.label}: ${i.value}`).join("; ") || "—"}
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
