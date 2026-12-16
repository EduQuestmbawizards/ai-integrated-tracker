"use client";

import { useCallback, useEffect, useState } from "react";
import { AlertCircle, Check, ExternalLink, Plus, RefreshCw, Search, Sparkles, Trash2, X } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { CycleDates } from "@/components/CycleDates";
import { StatusBadge } from "@/components/StatusBadge";
import { aiApi, ApiError, trackerApi } from "@/lib/api";
import type {
  AIResearchRun,
  CollegeCategory,
  CollegeItem,
  UniversityCandidate,
} from "@/lib/types";
import { useActiveStudent } from "@/lib/useActiveStudent";

const CATEGORIES: CollegeCategory[] = ["Reach", "Target-Reach", "Target", "Likely"];

export default function CollegesPage() {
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
  const [items, setItems] = useState<CollegeItem[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Resolver state
  const [resolveQuery, setResolveQuery] = useState("");
  const [resolving, setResolving] = useState(false);
  const [candidates, setCandidates] = useState<UniversityCandidate[]>([]);

  // Add college form
  const [name, setName] = useState("");
  const [shortName, setShortName] = useState("");
  const [country, setCountry] = useState("USA");
  const [officialDomain, setOfficialDomain] = useState("");
  const [program, setProgram] = useState("Film Production");
  const [category, setCategory] = useState<CollegeCategory>("Target");
  const [round, setRound] = useState("RD");
  const [cost, setCost] = useState("");
  const [merit, setMerit] = useState("");
  const [needGrant, setNeedGrant] = useState("");
  const [requiresFafsa, setRequiresFafsa] = useState(false);
  const [requiresCss, setRequiresCss] = useState(false);

  // AI Research state
  const [activeRun, setActiveRun] = useState<AIResearchRun | null>(null);
  const [researchingId, setResearchingId] = useState<string | null>(null);
  const [selectedFacts, setSelectedFacts] = useState<Record<string, "approve" | "reject">>({});

  const load = useCallback(async () => {
    if (loading || !activeStudent) return;
    setBusy(true);
    setError(null);
    try {
      setItems(await trackerApi.listColleges(activeStudent.id, activeCollegeId || undefined));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load colleges.");
    } finally {
      setBusy(false);
    }
  }, [loading, activeStudent, activeCollegeId]);

  useEffect(() => {
    load();
  }, [load]);

  async function handleResolve(e: React.FormEvent) {
    e.preventDefault();
    if (!activeStudent || !resolveQuery.trim()) return;
    setResolving(true);
    setError(null);
    try {
      const res = await aiApi.resolveUniversity(
        activeStudent.id,
        resolveQuery.trim(),
        activeStudent.target_country
      );
      setCandidates(res.candidates);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to resolve university.");
    } finally {
      setResolving(false);
    }
  }

  function handleConfirmCandidate(c: UniversityCandidate) {
    setName(c.canonical_name);
    setShortName(c.short_name);
    setCountry(c.country);
    setOfficialDomain(c.official_domain);
    setCandidates([]);
    setResolveQuery("");
  }

  async function handleAdd(e: React.FormEvent) {
    e.preventDefault();
    if (!activeStudent) return;
    setError(null);
    try {
      await trackerApi.createCollege(activeStudent.id, {
        canonical_name: name,
        short_name: shortName,
        country,
        official_domain: officialDomain,
        program,
        category,
        round,
        cost: cost ? Number(cost) : null,
        merit: merit ? Number(merit) : null,
        need_grant: needGrant ? Number(needGrant) : null,
        requires_fafsa: requiresFafsa,
        requires_css: requiresCss,
      });
      setName("");
      setShortName("");
      setOfficialDomain("");
      setCost("");
      setMerit("");
      setNeedGrant("");
      await load();
      await reloadColleges();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to add college.");
    }
  }

  async function handleResearch(collegeId: string, refresh = false) {
    if (!activeStudent) return;
    setResearchingId(collegeId);
    setError(null);
    try {
      const run = await aiApi.researchCollege(activeStudent.id, {
        college_id: collegeId,
        degree_level: activeStudent.degree_level,
        intake: activeStudent.intake,
        applicant_type:
          activeStudent.citizenship.toLowerCase() === "usa" ? "Domestic" : "International",
        refresh,
      });
      setActiveRun(run);
      const initSel: Record<string, "approve" | "reject"> = {};
      for (const f of run.facts) {
        initSel[f.id] = f.verification_status === "Verified" ? "approve" : "reject";
      }
      setSelectedFacts(initSel);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "AI research failed.");
    } finally {
      setResearchingId(null);
    }
  }

  async function handleApplyApproval() {
    if (!activeStudent || !activeRun) return;
    const approved = Object.entries(selectedFacts)
      .filter(([, v]) => v === "approve")
      .map(([k]) => k);
    const rejected = Object.entries(selectedFacts)
      .filter(([, v]) => v === "reject")
      .map(([k]) => k);
    try {
      const updated = await aiApi.approveRun(activeStudent.id, activeRun.id, approved, rejected);
      setActiveRun(updated);
      await load();
      await reloadColleges();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to apply research.");
    }
  }

  async function handleDecisionChange(id: string, decision: string) {
    if (!activeStudent) return;
    try {
      await trackerApi.updateCollege(activeStudent.id, id, { decision });
      await load();
      await reloadColleges();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to update decision.");
    }
  }

  async function handleDelete(id: string) {
    if (!activeStudent) return;
    try {
      await trackerApi.deleteCollege(activeStudent.id, id);
      await load();
      await reloadColleges();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to delete college.");
    }
  }

  if (loading || !user) {
    return (
      <div className="min-h-screen bg-[#FFFFFF] text-[#000000] flex items-center justify-center p-6">
        <div className="border-2 border-[#000000] p-6 font-bold">Loading colleges…</div>
      </div>
    );
  }

  const anyFafsa = items.some((c) => c.show_fafsa);
  const anyCss = items.some((c) => c.show_css);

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
        <div className="flex items-center justify-between border-b-2 border-[#000000] pb-3">
          <div>
            <h1 className="text-2xl font-bold">Colleges, Net Price & AI Research</h1>
            <p className="text-xs mt-0.5">
              Net price = Cost − Merit − Need Grant. Shows &quot;Awaiting offer&quot; unless Merit &gt; 0 or Need Grant &gt; 0.
            </p>
          </div>
          <span className="text-sm font-bold border border-[#000000] px-2.5 py-1 bg-[#C9A227]">
            {items.length} colleges
          </span>
        </div>

        {error && (
          <div role="alert" className="border-2 border-[#000000] bg-[#C9A227] p-3 flex items-center gap-2 text-sm font-bold">
            <AlertCircle className="w-4 h-4 shrink-0" aria-hidden="true" />
            <span>{error}</span>
          </div>
        )}

        {/* University Resolver */}
        <div className="border-2 border-[#000000] p-4 bg-[#FFFFFF] space-y-3">
          <div className="font-bold text-sm">Step 1: Resolve University Short Name (Confirm Before Adding)</div>
          <form onSubmit={handleResolve} className="flex flex-col sm:flex-row gap-2">
            <input
              type="text"
              placeholder="Enter short name or name (e.g. USC, NYU, LMU, SCAD)"
              value={resolveQuery}
              onChange={(e) => setResolveQuery(e.target.value)}
              className="flex-1 border-2 border-[#000000] px-3 py-1.5 text-sm"
            />
            <button
              type="submit"
              disabled={resolving}
              className="inline-flex items-center justify-center gap-1.5 border-2 border-[#000000] bg-[#C9A227] hover:bg-[#000000] hover:text-[#FFFFFF] font-bold text-sm px-4 py-1.5 cursor-pointer"
            >
              <Search className="w-4 h-4" aria-hidden="true" />
              {resolving ? "Resolving…" : "Resolve"}
            </button>
          </form>

          {candidates.length > 0 && (
            <div className="space-y-2 pt-2">
              <div className="text-xs font-bold">Select the exact university to confirm:</div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                {candidates.map((c) => (
                  <button
                    key={`${c.canonical_name}-${c.official_domain}`}
                    type="button"
                    onClick={() => handleConfirmCandidate(c)}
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
        </div>

        {/* Add College Form */}
        <form onSubmit={handleAdd} className="border-2 border-[#000000] p-4 grid grid-cols-1 sm:grid-cols-6 gap-3 bg-[#FFFFFF]">
          <input
            type="text"
            required
            placeholder="University name"
            value={name}
            onChange={(e) => setName(e.target.value)}
            className="sm:col-span-2 border-2 border-[#000000] px-2.5 py-1.5 text-sm"
          />
          <input
            type="text"
            placeholder="Short (USC)"
            value={shortName}
            onChange={(e) => setShortName(e.target.value)}
            className="border-2 border-[#000000] px-2.5 py-1.5 text-sm"
          />
          <input
            type="text"
            placeholder="Official domain (usc.edu)"
            value={officialDomain}
            onChange={(e) => setOfficialDomain(e.target.value)}
            className="border-2 border-[#000000] px-2.5 py-1.5 text-sm"
          />
          <input
            type="text"
            placeholder="Country"
            value={country}
            onChange={(e) => setCountry(e.target.value)}
            className="border-2 border-[#000000] px-2.5 py-1.5 text-sm"
          />
          <input
            type="text"
            placeholder="Program"
            value={program}
            onChange={(e) => setProgram(e.target.value)}
            className="border-2 border-[#000000] px-2.5 py-1.5 text-sm"
          />
          <select
            aria-label="Category"
            value={category}
            onChange={(e) => setCategory(e.target.value as CollegeCategory)}
            className="border-2 border-[#000000] bg-[#FFFFFF] px-2.5 py-1.5 text-sm font-semibold"
          >
            {CATEGORIES.map((c) => (
              <option key={c} value={c}>{c}</option>
            ))}
          </select>
          <input
            type="text"
            placeholder="Round (EA/ED/RD)"
            value={round}
            onChange={(e) => setRound(e.target.value)}
            className="border-2 border-[#000000] px-2.5 py-1.5 text-sm"
          />
          <input
            type="number"
            min="0"
            placeholder="Year 1 Cost"
            value={cost}
            onChange={(e) => setCost(e.target.value)}
            className="border-2 border-[#000000] px-2.5 py-1.5 text-sm"
          />
          <input
            type="number"
            min="0"
            placeholder="Merit"
            value={merit}
            onChange={(e) => setMerit(e.target.value)}
            className="border-2 border-[#000000] px-2.5 py-1.5 text-sm"
          />
          <input
            type="number"
            min="0"
            placeholder="Need Grant"
            value={needGrant}
            onChange={(e) => setNeedGrant(e.target.value)}
            className="border-2 border-[#000000] px-2.5 py-1.5 text-sm"
          />
          <div className="flex items-center gap-3">
            <label className="flex items-center gap-1 text-xs font-bold">
              <input
                type="checkbox"
                checked={requiresFafsa}
                onChange={(e) => setRequiresFafsa(e.target.checked)}
                className="w-4 h-4 accent-[#000000]"
              />
              FAFSA
            </label>
            <label className="flex items-center gap-1 text-xs font-bold">
              <input
                type="checkbox"
                checked={requiresCss}
                onChange={(e) => setRequiresCss(e.target.checked)}
                className="w-4 h-4 accent-[#000000]"
              />
              CSS
            </label>
          </div>
          <button
            type="submit"
            className="sm:col-span-6 inline-flex items-center justify-center gap-1 border-2 border-[#000000] bg-[#C9A227] hover:bg-[#000000] hover:text-[#FFFFFF] font-bold text-sm px-3 py-2 cursor-pointer"
          >
            <Plus className="w-4 h-4" aria-hidden="true" /> Add College
          </button>
        </form>

        {/* AI Research Approval Panel */}
        {activeRun && (
          <div className="border-2 border-[#000000] bg-[#FFFFFF] p-4 space-y-4">
            <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2 border-b-2 border-[#000000] pb-3">
              <div>
                <h2 className="font-bold text-lg">
                  AI Research Review ({activeRun.provider} · {activeRun.model})
                </h2>
                <p className="text-xs">
                  Status: <strong>{activeRun.status}</strong> ·{" "}
                  {activeRun.cached ? "Loaded from cache" : "Fresh search"} · Facts never overwrite saved data without approval.
                </p>
              </div>
              <div className="flex items-center gap-2">
                {activeRun.college_id && (
                  <button
                    type="button"
                    onClick={() => handleResearch(activeRun.college_id!, true)}
                    className="inline-flex items-center gap-1 border-2 border-[#000000] bg-[#FFFFFF] hover:bg-[#C9A227] px-3 py-1 text-xs font-bold cursor-pointer"
                  >
                    <RefreshCw className="w-3.5 h-3.5" /> Refresh
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => setActiveRun(null)}
                  className="border-2 border-[#000000] p-1 cursor-pointer"
                  aria-label="Close AI research panel"
                >
                  <X className="w-4 h-4" />
                </button>
              </div>
            </div>

            {activeRun.facts.length === 0 ? (
              <p className="text-sm">No structured facts returned.</p>
            ) : (
              <div className="space-y-2">
                {activeRun.facts.map((f) => (
                  <div key={f.id} className="border border-[#000000] p-3 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                    <div className="space-y-1">
                      <div className="flex items-center gap-2 flex-wrap">
                        <span className="bg-[#C9A227] border border-[#000000] px-2 py-0.5 text-xs font-bold">
                          {f.category}
                        </span>
                        <span className="text-xs font-bold">{f.field_key}</span>
                        <StatusBadge status={f.verification_status} />
                      </div>
                      <div className="text-sm font-semibold">{f.proposed_value}</div>
                      {f.source_url && (
                        <a
                          href={f.source_url}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-flex items-center gap-1 text-xs underline font-semibold"
                        >
                          {f.source_url} <ExternalLink className="w-3 h-3" />
                        </a>
                      )}
                    </div>
                    <div className="flex items-center gap-2 shrink-0">
                      <button
                        type="button"
                        onClick={() => setSelectedFacts((p) => ({ ...p, [f.id]: "approve" }))}
                        className={`inline-flex items-center gap-1 border-2 border-[#000000] px-2.5 py-1 text-xs font-bold cursor-pointer ${
                          selectedFacts[f.id] === "approve" ? "bg-[#C9A227]" : "bg-[#FFFFFF]"
                        }`}
                      >
                        <Check className="w-3.5 h-3.5" /> Approve
                      </button>
                      <button
                        type="button"
                        onClick={() => setSelectedFacts((p) => ({ ...p, [f.id]: "reject" }))}
                        className={`inline-flex items-center gap-1 border-2 border-[#000000] px-2.5 py-1 text-xs font-bold cursor-pointer ${
                          selectedFacts[f.id] === "reject"
                            ? "bg-[#000000] text-[#FFFFFF]"
                            : "bg-[#FFFFFF]"
                        }`}
                      >
                        <X className="w-3.5 h-3.5" /> Reject
                      </button>
                    </div>
                  </div>
                ))}

                {activeRun.status === "PendingApproval" && (
                  <button
                    type="button"
                    onClick={handleApplyApproval}
                    className="border-2 border-[#000000] bg-[#C9A227] hover:bg-[#000000] hover:text-[#FFFFFF] font-bold text-sm px-4 py-2 cursor-pointer"
                  >
                    Apply Approved Facts
                  </button>
                )}
              </div>
            )}
          </div>
        )}

        {/* Selected University Summary Card */}
        {(() => {
          const visible = activeCollegeId === "general"
            ? []
            : activeCollegeId
              ? items.filter((c) => c.id === activeCollegeId)
              : items;
          if (visible.length !== 1) return null;
          const sc = visible[0];
          const nextDl = sc.cycle_dates?.upcoming_date || sc.deadline_date || "Not announced";
          const dlLeft = sc.cycle_dates?.days_left;
          const cur = sc.cost_currency || "USD";
          return (
            <div className="border-2 border-[#000000] bg-[#FFFFFF] p-4 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#000000] pb-2">
                <div>
                  <h2 className="font-bold text-lg">{sc.canonical_name}</h2>
                  <p className="text-xs font-semibold">
                    {sc.program || "Program"} · {sc.country} · {sc.round}
                  </p>
                </div>
                <span className="border border-[#000000] bg-[#C9A227] px-2.5 py-1 text-xs font-bold">
                  {sc.application_status}
                </span>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs">
                <div className="border border-[#000000] p-2.5">
                  <div className="font-bold uppercase">Next Deadline</div>
                  <div className="font-bold text-sm mt-0.5">{nextDl}</div>
                  <div>{dlLeft !== null && dlLeft !== undefined ? `${dlLeft} days left` : "Check official site"}</div>
                </div>
                <div className="border border-[#000000] p-2.5">
                  <div className="font-bold uppercase">Tuition / Year-1 Cost</div>
                  <div className="font-bold text-sm mt-0.5">
                    {sc.cost !== null ? `${cur} ${sc.cost.toLocaleString()}` : "Not announced"}
                  </div>
                  <div>
                    {sc.cost_inr !== null && sc.cost_inr !== undefined
                      ? `~INR ${sc.cost_inr.toLocaleString()}`
                      : sc.net_price_display}
                  </div>
                </div>
                <div className="border border-[#000000] p-2.5">
                  <div className="font-bold uppercase">Your Next 3 Steps</div>
                  <ol className="list-decimal list-inside mt-0.5 space-y-0.5">
                    <li>Verify deadlines & requirements</li>
                    <li>Request references & prepare documents</li>
                    <li>Submit 3 days before official deadline</li>
                  </ol>
                </div>
              </div>
            </div>
          );
        })()}

        {/* Colleges Table */}
        <div className="border-2 border-[#000000] overflow-x-auto bg-[#FFFFFF]">
          <table className="w-full text-left border-collapse text-sm">
            <thead>
              <tr className="border-b-2 border-[#000000] bg-[#C9A227]">
                <th className="p-3 font-bold">College</th>
                <th className="p-3 font-bold">Program</th>
                <th className="p-3 font-bold">Category</th>
                <th className="p-3 font-bold">Round</th>
                <th className="p-3 font-bold">Deadline</th>
                <th className="p-3 font-bold">App</th>
                {anyFafsa && <th className="p-3 font-bold">FAFSA</th>}
                {anyCss && <th className="p-3 font-bold">CSS</th>}
                <th className="p-3 font-bold">Decision</th>
                <th className="p-3 font-bold">Cost</th>
                <th className="p-3 font-bold">Net Price</th>
                <th className="p-3 font-bold">Within Target</th>
                <th className="p-3 font-bold">AI / Delete</th>
              </tr>
            </thead>
            <tbody>
              {(() => {
                const visibleItems = activeCollegeId === "general"
                  ? []
                  : activeCollegeId
                    ? items.filter((c) => c.id === activeCollegeId)
                    : items;
                if (busy && visibleItems.length === 0) {
                  return (
                    <tr>
                      <td colSpan={12} className="p-4 text-center font-bold">Loading…</td>
                    </tr>
                  );
                }
                if (visibleItems.length === 0) {
                  return (
                    <tr>
                      <td colSpan={12} className="p-6 text-center">No colleges yet. Resolve and add one above.</td>
                    </tr>
                  );
                }
                return visibleItems.map((c) => (
                  <tr key={c.id} className="border-b border-[#000000]">
                    <td className="p-3 font-bold">
                      {c.canonical_name}
                      {c.short_name ? ` (${c.short_name})` : ""}
                    </td>
                    <td className="p-3">{c.program || "—"}</td>
                    <td className="p-3 font-semibold">{c.category}</td>
                    <td className="p-3">{c.round}</td>
                    <td className="p-3 min-w-[260px]">
                      <CycleDates cycleDates={c.cycle_dates} intake={activeStudent?.intake} compact />
                    </td>
                    <td className="p-3"><StatusBadge status={c.application_status} /></td>
                    {anyFafsa && <td className="p-3">{c.show_fafsa ? c.fafsa_status : "N/A"}</td>}
                    {anyCss && <td className="p-3">{c.show_css ? c.css_status : "N/A"}</td>}
                    <td className="p-3">
                      <select
                        aria-label={`Decision for ${c.canonical_name}`}
                        value={c.decision}
                        onChange={(e) => handleDecisionChange(c.id, e.target.value)}
                        className="border border-[#000000] bg-[#FFFFFF] text-xs px-1.5 py-1 font-semibold"
                      >
                        <option value="Pending">Pending</option>
                        <option value="Accepted">Accepted</option>
                        <option value="Waitlisted">Waitlisted</option>
                        <option value="Deferred">Deferred</option>
                        <option value="Rejected">Rejected</option>
                      </select>
                    </td>
                    <td className="p-3 whitespace-nowrap">
                      {c.cost !== null ? (
                        <div>
                          <div className="font-bold">
                            {c.cost_currency || "USD"} {c.cost.toLocaleString()}
                          </div>
                          {c.cost_inr !== null && c.cost_inr !== undefined && (
                            <div className="text-[11px]">~INR {c.cost_inr.toLocaleString()}</div>
                          )}
                        </div>
                      ) : (
                        "—"
                      )}
                    </td>
                    <td className="p-3 font-bold whitespace-nowrap">{c.net_price_display}</td>
                    <td className="p-3 font-bold">
                      {c.within_target === null ? "—" : c.within_target ? "Yes" : "No"}
                    </td>
                    <td className="p-3">
                      <div className="flex items-center gap-1.5">
                        <button
                          type="button"
                          disabled={researchingId === c.id}
                          onClick={() => handleResearch(c.id, false)}
                          className="inline-flex items-center gap-1 border border-[#000000] bg-[#C9A227] px-2 py-1 text-xs font-bold cursor-pointer"
                        >
                          <Sparkles className="w-3.5 h-3.5" />
                          {researchingId === c.id ? "…" : "Research"}
                        </button>
                        <button
                          type="button"
                          aria-label={`Delete ${c.canonical_name}`}
                          onClick={() => handleDelete(c.id)}
                          className="border border-[#000000] p-1 hover:bg-[#000000] hover:text-[#FFFFFF] cursor-pointer"
                        >
                          <Trash2 className="w-4 h-4" />
                        </button>
                      </div>
                    </td>
                  </tr>
                ));
              })()}
            </tbody>
          </table>
        </div>
      </div>
    </AppShell>
  );
}
