"use client";

import { useCallback, useEffect, useState } from "react";
import { AlertCircle, Plus, Trash2 } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { CycleDates, deriveCycleLabelsClient } from "@/components/CycleDates";
import { StatusBadge } from "@/components/StatusBadge";
import { ApiError, trackerApi } from "@/lib/api";
import { groupItemsByCollege } from "@/lib/groupByCollege";
import type { DeadlineItem, DeadlineType, SubmissionStatus } from "@/lib/types";
import { useActiveStudent } from "@/lib/useActiveStudent";

const SUB_STATUSES: SubmissionStatus[] = ["Not yet", "Submitted", "Confirmed", "N/A"];

export default function DeadlinesPage() {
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
  const [items, setItems] = useState<DeadlineItem[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [schoolName, setSchoolName] = useState("");
  const [item, setItem] = useState("");
  const [dueDate, setDueDate] = useState("");
  const [dueTime, setDueTime] = useState("");
  const [sourceTimezone, setSourceTimezone] = useState("");
  const [deadlineType, setDeadlineType] = useState<DeadlineType>("Official");
  const [isVerified, setIsVerified] = useState(false);

  const load = useCallback(async () => {
    if (!activeStudent) return;
    setBusy(true);
    setError(null);
    try {
      setItems(await trackerApi.listDeadlines(activeStudent.id, activeCollegeId || undefined));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load deadlines.");
    } finally {
      setBusy(false);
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
      await trackerApi.createDeadline(activeStudent.id, {
        college_id: activeCollegeId && activeCollegeId !== "general" ? activeCollegeId : null,
        school_name: schoolName,
        item,
        due_date: dueDate,
        due_time: dueTime.trim() || null,
        source_timezone: sourceTimezone.trim() || null,
        deadline_type: deadlineType,
        is_verified: isVerified,
        submission_status: "Not yet",
      });
      setSchoolName("");
      setItem("");
      setDueTime("");
      setSourceTimezone("");
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to create deadline.");
    }
  }

  async function handleStatusChange(id: string, submission_status: SubmissionStatus) {
    if (!activeStudent) return;
    try {
      await trackerApi.updateDeadline(activeStudent.id, id, { submission_status });
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to update deadline.");
    }
  }

  async function handleDelete(id: string) {
    if (!activeStudent) return;
    try {
      await trackerApi.deleteDeadline(activeStudent.id, id);
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to delete deadline.");
    }
  }

  if (loading || !user) {
    return (
      <div className="min-h-screen bg-[#FFFFFF] text-[#000000] flex items-center justify-center p-6">
        <div className="border-2 border-[#000000] p-6 font-bold">Loading deadlines…</div>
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
          <h1 className="text-2xl font-bold">Deadlines & Time Zones</h1>
          <span className="text-sm font-bold border border-[#000000] px-2.5 py-1 bg-[#C9A227]">
            {items.length} deadlines
          </span>
        </div>

        {error && (
          <div role="alert" className="border-2 border-[#000000] bg-[#C9A227] p-3 flex items-center gap-2 text-sm font-bold">
            <AlertCircle className="w-4 h-4 shrink-0" aria-hidden="true" />
            <span>{error}</span>
          </div>
        )}

        <form onSubmit={handleAdd} className="border-2 border-[#000000] p-4 grid grid-cols-1 sm:grid-cols-6 gap-3 bg-[#FFFFFF]">
          <input
            type="text"
            required
            placeholder="School (e.g. USC)"
            value={schoolName}
            onChange={(e) => setSchoolName(e.target.value)}
            className="border-2 border-[#000000] px-2.5 py-1.5 text-sm"
          />
          <input
            type="text"
            required
            placeholder="Item (e.g. SlideRoom Portfolio)"
            value={item}
            onChange={(e) => setItem(e.target.value)}
            className="sm:col-span-2 border-2 border-[#000000] px-2.5 py-1.5 text-sm"
          />
          <input
            type="date"
            required
            value={dueDate}
            onChange={(e) => setDueDate(e.target.value)}
            className="border-2 border-[#000000] px-2.5 py-1.5 text-sm"
          />
          <input
            type="time"
            aria-label="Optional due time"
            value={dueTime}
            onChange={(e) => setDueTime(e.target.value)}
            className="border-2 border-[#000000] px-2.5 py-1.5 text-sm"
          />
          <input
            type="text"
            placeholder="IANA TZ (e.g. America/Los_Angeles)"
            value={sourceTimezone}
            onChange={(e) => setSourceTimezone(e.target.value)}
            className="border-2 border-[#000000] px-2.5 py-1.5 text-sm"
          />
          <select
            aria-label="Deadline type"
            value={deadlineType}
            onChange={(e) => setDeadlineType(e.target.value as DeadlineType)}
            className="border-2 border-[#000000] bg-[#FFFFFF] px-2.5 py-1.5 text-sm font-semibold"
          >
            <option value="Official">Official</option>
            <option value="Internal target">Internal target</option>
          </select>
          <label className="flex items-center gap-2 text-sm font-bold">
            <input
              type="checkbox"
              checked={isVerified}
              onChange={(e) => setIsVerified(e.target.checked)}
              className="w-4 h-4 accent-[#000000]"
            />
            Verified [V]
          </label>
          <button
            type="submit"
            className="sm:col-span-4 inline-flex items-center justify-center gap-1 border-2 border-[#000000] bg-[#C9A227] hover:bg-[#000000] hover:text-[#FFFFFF] font-bold text-sm px-3 py-1.5 cursor-pointer"
          >
            <Plus className="w-4 h-4" aria-hidden="true" /> Add Deadline
          </button>
        </form>

        {(() => {
          const labels = deriveCycleLabelsClient(activeStudent?.intake);
          if (busy && items.length === 0) {
            return <div className="border-2 border-[#000000] p-4 text-center font-bold bg-[#FFFFFF]">Loading…</div>;
          }
          if (items.length === 0) {
            return <div className="border-2 border-[#000000] p-6 text-center bg-[#FFFFFF]">No deadlines yet. Add one above.</div>;
          }
          return groupItemsByCollege(items, colleges, activeCollegeId).map((grp) => {
            const prevItems = grp.items.filter((d) => d.cycle === "previous" || d.cycle_group === "passed");
            const upItems = grp.items.filter((d) => d.cycle !== "previous" && d.cycle_group !== "passed");
            return (
              <div key={grp.key} className="border-2 border-[#000000] bg-[#FFFFFF] p-4 space-y-4">
                <div className="flex items-center justify-between border-b-2 border-[#000000] pb-2">
                  <h2 className="font-bold text-base">{grp.label}</h2>
                  <span className="border border-[#000000] bg-[#C9A227] px-2 py-0.5 text-xs font-bold">
                    {grp.items.length} deadlines
                  </span>
                </div>
                <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
                  {/* LEFT: Previous Cycle */}
                  <div className="border-2 border-dashed border-[#000000] bg-[#FFFFFF] p-3 space-y-2">
                    <div className="flex items-center justify-between border-b border-[#000000] pb-1.5 text-xs font-bold">
                      <span>{labels.prev}</span>
                      <span>{prevItems.length} passed</span>
                    </div>
                    {prevItems.length === 0 ? (
                      <div className="text-xs">Not found</div>
                    ) : (
                      prevItems.map((d) => (
                        <div key={d.id} className="border border-dashed border-[#000000] p-2.5 text-xs space-y-1.5">
                          <div className="flex items-center justify-between gap-2">
                            <span className="font-bold">{d.item}</span>
                            <span className="border border-[#000000] px-1.5 py-0.5 font-bold">Passed</span>
                          </div>
                          <CycleDates cycleDates={d.cycle_dates} intake={activeStudent?.intake} compact />
                          <div className="flex justify-end">
                            <button
                              type="button"
                              aria-label={`Delete ${d.item}`}
                              onClick={() => handleDelete(d.id)}
                              className="border border-[#000000] p-1 hover:bg-[#000000] hover:text-[#FFFFFF] cursor-pointer"
                            >
                              <Trash2 className="w-3.5 h-3.5" />
                            </button>
                          </div>
                        </div>
                      ))
                    )}
                  </div>

                  {/* RIGHT: Upcoming Cycle */}
                  <div className="border-2 border-[#000000] bg-[#FFFFFF] p-3 space-y-2">
                    <div className="flex items-center justify-between border-b border-[#000000] pb-1.5 text-xs font-bold">
                      <span>{labels.up}</span>
                      <span>{upItems.length} active</span>
                    </div>
                    {upItems.length === 0 ? (
                      <div className="text-xs">Not found</div>
                    ) : (
                      upItems.map((d) => (
                        <div key={d.id} className="border-2 border-[#000000] p-2.5 text-xs space-y-2">
                          <div className="flex items-center justify-between gap-2 flex-wrap">
                            <span className="font-bold text-sm">{d.item}</span>
                            <div className="flex items-center gap-1">
                              <StatusBadge status={d.is_verified ? "Verified" : "Not verified"} />
                            </div>
                          </div>
                          <CycleDates cycleDates={d.cycle_dates} intake={activeStudent?.intake} />
                          <div className="flex items-center justify-between gap-2 pt-1">
                            <select
                              aria-label={`Submission status for ${d.item}`}
                              value={d.submission_status}
                              onChange={(e) =>
                                handleStatusChange(d.id, e.target.value as SubmissionStatus)
                              }
                              className="border border-[#000000] bg-[#FFFFFF] text-xs px-1.5 py-1 font-semibold"
                            >
                              {SUB_STATUSES.map((s) => (
                                <option key={s} value={s}>{s}</option>
                              ))}
                            </select>
                            <button
                              type="button"
                              aria-label={`Delete ${d.item}`}
                              onClick={() => handleDelete(d.id)}
                              className="border border-[#000000] p-1 hover:bg-[#000000] hover:text-[#FFFFFF] cursor-pointer"
                            >
                              <Trash2 className="w-3.5 h-3.5" />
                            </button>
                          </div>
                        </div>
                      ))
                    )}
                  </div>
                </div>
              </div>
            );
          });
        })()}
      </div>
    </AppShell>
  );
}
