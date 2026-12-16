"use client";

import { useCallback, useEffect, useState } from "react";
import { AlertCircle, Plus, Trash2 } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { StatusBadge } from "@/components/StatusBadge";
import { ApiError, trackerApi } from "@/lib/api";
import { groupItemsByCollege } from "@/lib/groupByCollege";
import type { Milestone, TrackerStatus } from "@/lib/types";
import { useActiveStudent } from "@/lib/useActiveStudent";

const STATUSES: TrackerStatus[] = ["Not started", "In progress", "Blocked", "Done", "Dropped"];

export default function MilestonesPage() {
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
  const [items, setItems] = useState<Milestone[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [phase, setPhase] = useState("Research");
  const [isGate, setIsGate] = useState(false);
  const [targetDate, setTargetDate] = useState("");
  const [passCriteria, setPassCriteria] = useState("");
  const [ownerCode, setOwnerCode] = useState("S");

  useEffect(() => {
    if (!user) return;
    setOwnerCode(user.role === "Parent" ? "F" : user.role === "Counselor" ? "C" : "S");
  }, [user]);

  const load = useCallback(async () => {
    if (loading || !activeStudent) return;
    setBusy(true);
    setError(null);
    try {
      setItems(await trackerApi.listMilestones(activeStudent.id, activeCollegeId || undefined));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load milestones.");
    } finally {
      setBusy(false);
    }
  }, [loading, activeStudent, activeCollegeId]);

  useEffect(() => {
    load();
  }, [load]);

  async function handleAdd(e: React.FormEvent) {
    e.preventDefault();
    if (!activeStudent) return;
    setError(null);
    try {
      await trackerApi.createMilestone(activeStudent.id, {
        college_id: activeCollegeId && activeCollegeId !== "general" ? activeCollegeId : null,
        code,
        name,
        phase,
        is_gate: isGate,
        target_date: targetDate || null,
        pass_criteria: passCriteria,
        owner_code: ownerCode,
        status: "Not started",
      });
      setCode("");
      setName("");
      setPassCriteria("");
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to create milestone.");
    }
  }

  async function handleStatusChange(id: string, status: TrackerStatus) {
    if (!activeStudent) return;
    try {
      await trackerApi.updateMilestone(activeStudent.id, id, { status });
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to update status.");
    }
  }

  async function handleDelete(id: string) {
    if (!activeStudent) return;
    try {
      await trackerApi.deleteMilestone(activeStudent.id, id);
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to delete milestone.");
    }
  }

  if (loading || !user) {
    return (
      <div className="min-h-screen bg-[#FFFFFF] text-[#000000] flex items-center justify-center p-6">
        <div className="border-2 border-[#000000] p-6 font-bold">Loading milestones…</div>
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
          <h1 className="text-2xl font-bold">Milestones & Gates</h1>
          <span className="text-sm font-bold border border-[#000000] px-2.5 py-1 bg-[#C9A227]">
            {items.length} total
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
            placeholder="ID (e.g. M1)"
            value={code}
            onChange={(e) => setCode(e.target.value)}
            className="border-2 border-[#000000] px-2.5 py-1.5 text-sm"
          />
          <input
            type="text"
            required
            placeholder="Milestone name"
            value={name}
            onChange={(e) => setName(e.target.value)}
            className="sm:col-span-2 border-2 border-[#000000] px-2.5 py-1.5 text-sm"
          />
          <input
            type="text"
            placeholder="Phase"
            value={phase}
            onChange={(e) => setPhase(e.target.value)}
            className="border-2 border-[#000000] px-2.5 py-1.5 text-sm"
          />
          <input
            type="date"
            value={targetDate}
            onChange={(e) => setTargetDate(e.target.value)}
            className="border-2 border-[#000000] px-2.5 py-1.5 text-sm"
          />
          <select
            aria-label="Owner"
            value={ownerCode}
            onChange={(e) => setOwnerCode(e.target.value)}
            className="border-2 border-[#000000] bg-[#FFFFFF] px-2.5 py-1.5 text-sm font-semibold"
          >
            <option value="S">Student (S) · {user.full_name}</option>
            <option value="F">Parent - Father (F)</option>
            <option value="M">Parent - Mother (M)</option>
            <option value="C">Counselor (C)</option>
          </select>
          <input
            type="text"
            placeholder="Pass criteria"
            value={passCriteria}
            onChange={(e) => setPassCriteria(e.target.value)}
            className="sm:col-span-4 border-2 border-[#000000] px-2.5 py-1.5 text-sm"
          />
          <label className="flex items-center gap-2 text-sm font-bold">
            <input
              type="checkbox"
              checked={isGate}
              onChange={(e) => setIsGate(e.target.checked)}
              className="w-4 h-4 accent-[#000000]"
            />
            Gate
          </label>
          <button
            type="submit"
            className="inline-flex items-center justify-center gap-1 border-2 border-[#000000] bg-[#C9A227] hover:bg-[#000000] hover:text-[#FFFFFF] font-bold text-sm px-3 py-1.5 cursor-pointer"
          >
            <Plus className="w-4 h-4" aria-hidden="true" /> Add
          </button>
        </form>

        {busy && items.length === 0 ? (
          <div className="border-2 border-[#000000] p-4 text-center font-bold bg-[#FFFFFF]">Loading…</div>
        ) : items.length === 0 ? (
          <div className="border-2 border-[#000000] p-6 text-center bg-[#FFFFFF]">No milestones yet. Add one above.</div>
        ) : (
          groupItemsByCollege(items, colleges, activeCollegeId).map((grp) => (
            <div key={grp.key} className="border-2 border-[#000000] overflow-x-auto bg-[#FFFFFF]">
              <div className="border-b-2 border-[#000000] bg-[#FFFFFF] px-4 py-2 font-bold text-sm flex items-center justify-between">
                <span>{grp.label}</span>
                <span>{grp.items.length} milestones</span>
              </div>
              <table className="w-full text-left border-collapse text-sm">
                <thead>
                  <tr className="border-b-2 border-[#000000] bg-[#C9A227]">
                    <th className="p-3 font-bold">ID</th>
                    <th className="p-3 font-bold">Name</th>
                    <th className="p-3 font-bold">Phase</th>
                    <th className="p-3 font-bold">Gate</th>
                    <th className="p-3 font-bold">Date / Status</th>
                    <th className="p-3 font-bold">Owner</th>
                    <th className="p-3 font-bold">Status</th>
                    <th className="p-3 font-bold">Pass Criteria</th>
                    <th className="p-3 font-bold">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {grp.items.map((m) => (
                    <tr key={m.id} className="border-b border-[#000000]">
                      <td className="p-3 font-bold">{m.code}</td>
                      <td className="p-3 font-semibold">{m.name}</td>
                      <td className="p-3">{m.phase}</td>
                      <td className="p-3 font-bold">{m.is_gate ? "Yes" : "No"}</td>
                      <td className="p-3 whitespace-nowrap">
                        <div className="font-bold">{m.target_date || "Waiting for deadline"}</div>
                        <div className="text-[11px] flex items-center gap-1.5 mt-0.5">
                          <span>{m.days_left !== null ? `${m.days_left}d left` : "—"}</span>
                          {m.cycle_dates?.upcoming_status && m.cycle_dates.upcoming_status !== "Not found" && (
                            <span className="border border-[#000000] px-1 bg-[#C9A227] font-bold">
                              {m.cycle_dates.upcoming_status}
                            </span>
                          )}
                        </div>
                        {m.cycle_dates && (m.cycle_dates.previous_date || m.cycle_dates.source_url) && (
                          <details className="text-[11px] mt-1">
                            <summary className="cursor-pointer underline font-semibold">Details</summary>
                            <div className="mt-1 space-y-0.5">
                              {m.cycle_dates.previous_date && (
                                <div>Prev cycle: {m.cycle_dates.previous_date}</div>
                              )}
                              {m.cycle_dates.source_url && (
                                <a
                                  href={m.cycle_dates.source_url}
                                  target="_blank"
                                  rel="noreferrer"
                                  className="underline break-all"
                                >
                                  Source
                                </a>
                              )}
                            </div>
                          </details>
                        )}
                      </td>
                      <td className="p-3 font-bold">{m.owner_code}</td>
                      <td className="p-3">
                        <div className="flex flex-col gap-1">
                          <StatusBadge status={m.status} />
                          <select
                            aria-label={`Status for ${m.name}`}
                            value={m.status}
                            onChange={(e) => handleStatusChange(m.id, e.target.value as TrackerStatus)}
                            className="border border-[#000000] bg-[#FFFFFF] text-xs px-1 py-0.5"
                          >
                            {STATUSES.map((s) => (
                              <option key={s} value={s}>{s}</option>
                            ))}
                          </select>
                        </div>
                      </td>
                      <td className="p-3 max-w-xs">{m.pass_criteria || "—"}</td>
                      <td className="p-3">
                        <button
                          type="button"
                          aria-label={`Delete ${m.name}`}
                          onClick={() => handleDelete(m.id)}
                          className="border border-[#000000] p-1 hover:bg-[#000000] hover:text-[#FFFFFF] cursor-pointer"
                        >
                          <Trash2 className="w-4 h-4" />
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ))
        )}
      </div>
    </AppShell>
  );
}
