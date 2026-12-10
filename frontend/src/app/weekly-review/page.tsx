"use client";

import { useCallback, useEffect, useState } from "react";
import { AlertCircle, Plus, Trash2 } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { CycleDates } from "@/components/CycleDates";
import { ApiError, trackerApi } from "@/lib/api";
import { groupItemsByCollege } from "@/lib/groupByCollege";
import type { WeeklyReviewItem } from "@/lib/types";
import { useActiveStudent } from "@/lib/useActiveStudent";

export default function WeeklyReviewPage() {
  const {
    user,
    students,
    activeStudent,
    selectStudent,
    colleges,
    activeCollegeId,
    selectCollege,
    loading,
  } = useActiveStudent(true);
  const [items, setItems] = useState<WeeklyReviewItem[]>([]);
  const [error, setError] = useState<string | null>(null);

  const [weekLabel, setWeekLabel] = useState("");
  const [weekStartDate, setWeekStartDate] = useState("");
  const [deadlinesChecked, setDeadlinesChecked] = useState("");
  const [portfolioVsGate, setPortfolioVsGate] = useState("");
  const [essays, setEssays] = useState("");
  const [schoolReportRecs, setSchoolReportRecs] = useState("");
  const [aidDocuments, setAidDocuments] = useState("");
  const [portals, setPortals] = useState("");
  const [studiesWellbeing, setStudiesWellbeing] = useState("");
  const [decision, setDecision] = useState("");
  const [nextActionOwner, setNextActionOwner] = useState("S");

  const load = useCallback(async () => {
    if (!activeStudent) return;
    setError(null);
    try {
      setItems(await trackerApi.listWeeklyReviews(activeStudent.id, activeCollegeId || undefined));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load weekly reviews.");
    }
  }, [activeStudent, activeCollegeId]);

  useEffect(() => {
    load();
  }, [load]);

  async function handleAdd(e: React.FormEvent) {
    e.preventDefault();
    if (!activeStudent) return;
    setError(null);
    try {
      await trackerApi.createWeeklyReview(activeStudent.id, {
        college_id: activeCollegeId && activeCollegeId !== "general" ? activeCollegeId : null,
        week_label: weekLabel,
        week_start_date: weekStartDate,
        deadlines_checked: deadlinesChecked,
        portfolio_vs_gate: portfolioVsGate,
        essays,
        school_report_recs: schoolReportRecs,
        aid_documents: aidDocuments,
        portals,
        studies_wellbeing: studiesWellbeing,
        decision,
        next_action_owner: nextActionOwner,
      });
      setWeekLabel("");
      setDeadlinesChecked("");
      setPortfolioVsGate("");
      setEssays("");
      setDecision("");
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to save weekly review.");
    }
  }

  async function handleDelete(id: string) {
    if (!activeStudent) return;
    try {
      await trackerApi.deleteWeeklyReview(activeStudent.id, id);
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to delete weekly review.");
    }
  }

  if (loading || !user) {
    return (
      <div className="min-h-screen bg-[#FFFFFF] text-[#000000] flex items-center justify-center p-6">
        <div className="border-2 border-[#000000] p-6 font-bold">Loading weekly reviews…</div>
      </div>
    );
  }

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
          <h1 className="text-2xl font-bold">Weekly Review</h1>
          <span className="text-sm font-bold border border-[#000000] px-2.5 py-1 bg-[#C9A227]">
            {items.length} reviews
          </span>
        </div>

        {error && (
          <div role="alert" className="border-2 border-[#000000] bg-[#C9A227] p-3 flex items-center gap-2 text-sm font-bold">
            <AlertCircle className="w-4 h-4 shrink-0" aria-hidden="true" />
            <span>{error}</span>
          </div>
        )}

        <form onSubmit={handleAdd} className="border-2 border-[#000000] p-4 grid grid-cols-1 sm:grid-cols-3 gap-3 bg-[#FFFFFF]">
          <input
            type="text"
            required
            placeholder="Week label (e.g. Week 1)"
            value={weekLabel}
            onChange={(e) => setWeekLabel(e.target.value)}
            className="border-2 border-[#000000] px-2.5 py-1.5 text-sm"
          />
          <input
            type="date"
            required
            value={weekStartDate}
            onChange={(e) => setWeekStartDate(e.target.value)}
            className="border-2 border-[#000000] px-2.5 py-1.5 text-sm"
          />
          <input
            type="text"
            placeholder="Next action owner (S/F/M/C)"
            value={nextActionOwner}
            onChange={(e) => setNextActionOwner(e.target.value)}
            className="border-2 border-[#000000] px-2.5 py-1.5 text-sm"
          />
          <input
            type="text"
            placeholder="Deadlines checked"
            value={deadlinesChecked}
            onChange={(e) => setDeadlinesChecked(e.target.value)}
            className="border-2 border-[#000000] px-2.5 py-1.5 text-sm"
          />
          <input
            type="text"
            placeholder="Portfolio vs gate"
            value={portfolioVsGate}
            onChange={(e) => setPortfolioVsGate(e.target.value)}
            className="border-2 border-[#000000] px-2.5 py-1.5 text-sm"
          />
          <input
            type="text"
            placeholder="Essays"
            value={essays}
            onChange={(e) => setEssays(e.target.value)}
            className="border-2 border-[#000000] px-2.5 py-1.5 text-sm"
          />
          <input
            type="text"
            placeholder="School report / recs"
            value={schoolReportRecs}
            onChange={(e) => setSchoolReportRecs(e.target.value)}
            className="border-2 border-[#000000] px-2.5 py-1.5 text-sm"
          />
          <input
            type="text"
            placeholder="Aid / documents"
            value={aidDocuments}
            onChange={(e) => setAidDocuments(e.target.value)}
            className="border-2 border-[#000000] px-2.5 py-1.5 text-sm"
          />
          <input
            type="text"
            placeholder="Portals"
            value={portals}
            onChange={(e) => setPortals(e.target.value)}
            className="border-2 border-[#000000] px-2.5 py-1.5 text-sm"
          />
          <input
            type="text"
            placeholder="Studies & wellbeing"
            value={studiesWellbeing}
            onChange={(e) => setStudiesWellbeing(e.target.value)}
            className="border-2 border-[#000000] px-2.5 py-1.5 text-sm"
          />
          <input
            type="text"
            placeholder="Decision"
            value={decision}
            onChange={(e) => setDecision(e.target.value)}
            className="border-2 border-[#000000] px-2.5 py-1.5 text-sm"
          />
          <button
            type="submit"
            className="inline-flex items-center justify-center gap-1 border-2 border-[#000000] bg-[#C9A227] hover:bg-[#000000] hover:text-[#FFFFFF] font-bold text-sm px-3 py-1.5 cursor-pointer"
          >
            <Plus className="w-4 h-4" aria-hidden="true" /> Log Week
          </button>
        </form>

        <div className="space-y-4">
          {items.length === 0 ? (
            <div className="border-2 border-[#000000] p-6 text-center text-sm">
              No weekly reviews logged yet.
            </div>
          ) : (
            groupItemsByCollege(items, colleges, activeCollegeId).map((grp) => (
              <div key={grp.key} className="space-y-2">
                <div className="border-2 border-[#000000] bg-[#C9A227] px-3 py-1.5 font-bold text-sm flex justify-between">
                  <span>{grp.label}</span>
                  <span>{grp.items.length} reviews</span>
                </div>
                {grp.items.map((w) => (
                  <div key={w.id} className="border-2 border-[#000000] p-4 bg-[#FFFFFF] space-y-3">
                    <div className="flex items-center justify-between border-b border-[#000000] pb-2">
                      <div>
                        <span className="font-bold text-base">{w.week_label}</span>
                        <span className="text-xs ml-3 font-semibold">{w.week_start_date}</span>
                      </div>
                      <div className="flex items-center gap-3">
                        <span className="bg-[#C9A227] border border-[#000000] px-2 py-0.5 text-xs font-bold">
                          Next: {w.next_action_owner}
                        </span>
                        <button
                          type="button"
                          aria-label={`Delete ${w.week_label}`}
                          onClick={() => handleDelete(w.id)}
                          className="border border-[#000000] p-1 hover:bg-[#000000] hover:text-[#FFFFFF] cursor-pointer"
                        >
                          <Trash2 className="w-4 h-4" />
                        </button>
                      </div>
                    </div>
                    <CycleDates cycleDates={w.cycle_dates} intake={activeStudent?.intake} compact />
                    <div className="grid grid-cols-1 sm:grid-cols-3 gap-2 text-xs">
                      <div><strong>Deadlines:</strong> {w.deadlines_checked || "—"}</div>
                      <div><strong>Portfolio vs Gate:</strong> {w.portfolio_vs_gate || "—"}</div>
                      <div><strong>Essays:</strong> {w.essays || "—"}</div>
                      <div><strong>Report/Recs:</strong> {w.school_report_recs || "—"}</div>
                      <div><strong>Aid/Docs:</strong> {w.aid_documents || "—"}</div>
                      <div><strong>Portals:</strong> {w.portals || "—"}</div>
                      <div><strong>Wellbeing:</strong> {w.studies_wellbeing || "—"}</div>
                      <div className="sm:col-span-2"><strong>Decision:</strong> {w.decision || "—"}</div>
                    </div>
                  </div>
                ))}
              </div>
            ))
          )}
        </div>
      </div>
    </AppShell>
  );
}
