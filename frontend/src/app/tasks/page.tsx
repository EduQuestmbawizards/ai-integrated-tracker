"use client";

import { useCallback, useEffect, useState } from "react";
import { AlertCircle, Plus, Trash2 } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { StatusBadge } from "@/components/StatusBadge";
import { ApiError, trackerApi } from "@/lib/api";
import { groupItemsByCollege } from "@/lib/groupByCollege";
import type { TaskItem, TrackerStatus } from "@/lib/types";
import { useActiveStudent } from "@/lib/useActiveStudent";

const STATUSES: TrackerStatus[] = [
  "Not started",
  "In progress",
  "Blocked",
  "Done",
  "Dropped",
  "Closed for this cycle",
];

export default function TasksPage() {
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
  const [items, setItems] = useState<TaskItem[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [number, setNumber] = useState("");
  const [title, setTitle] = useState("");
  const [ownerCode, setOwnerCode] = useState("S");
  const [dueDate, setDueDate] = useState("");
  const [effortHours, setEffortHours] = useState("");
  const [dependencies, setDependencies] = useState("");
  const [showArchived, setShowArchived] = useState(false);

  useEffect(() => {
    if (!user) return;
    setOwnerCode(user.role === "Parent" ? "F" : user.role === "Counselor" ? "C" : "S");
  }, [user]);

  const load = useCallback(async () => {
    if (loading || !activeStudent) return;
    setBusy(true);
    setError(null);
    try {
      setItems(await trackerApi.listTasks(activeStudent.id, activeCollegeId || undefined));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load tasks.");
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
      await trackerApi.createTask(activeStudent.id, {
        college_id: activeCollegeId && activeCollegeId !== "general" ? activeCollegeId : null,
        number,
        title,
        owner_code: ownerCode,
        due_date: dueDate || null,
        effort_hours: effortHours ? Number(effortHours) : null,
        dependencies,
        status: "Not started",
        percent_complete: 0,
      });
      setNumber("");
      setTitle("");
      setDependencies("");
      setEffortHours("");
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to create task.");
    }
  }

  async function handleUpdate(id: string, patch: Partial<TaskItem>) {
    if (!activeStudent) return;
    try {
      await trackerApi.updateTask(activeStudent.id, id, patch);
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to update task.");
    }
  }

  async function handleDelete(id: string) {
    if (!activeStudent) return;
    try {
      await trackerApi.deleteTask(activeStudent.id, id);
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to delete task.");
    }
  }

  if (loading || !user) {
    return (
      <div className="min-h-screen bg-[#FFFFFF] text-[#000000] flex items-center justify-center p-6">
        <div className="border-2 border-[#000000] p-6 font-bold">Loading tasks…</div>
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
          <h1 className="text-2xl font-bold">Tasks (WBS)</h1>
          <div className="flex items-center gap-2">
            <label className="inline-flex items-center gap-1.5 text-xs font-bold border border-[#000000] px-2.5 py-1 bg-[#FFFFFF] cursor-pointer">
              <input
                type="checkbox"
                checked={showArchived}
                onChange={(e) => setShowArchived(e.target.checked)}
                className="w-3.5 h-3.5 accent-[#000000]"
              />
              Show archived
            </label>
            <span className="text-sm font-bold border border-[#000000] px-2.5 py-1 bg-[#C9A227]">
              {items.filter((t) => showArchived || (!t.is_archived && t.cycle !== "previous" && t.status !== "Closed for this cycle")).length} tasks
            </span>
          </div>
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
            placeholder="WBS # (e.g. 1.1)"
            value={number}
            onChange={(e) => setNumber(e.target.value)}
            className="border-2 border-[#000000] px-2.5 py-1.5 text-sm"
          />
          <input
            type="text"
            required
            placeholder="Task title"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            className="sm:col-span-2 border-2 border-[#000000] px-2.5 py-1.5 text-sm"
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
            type="date"
            value={dueDate}
            onChange={(e) => setDueDate(e.target.value)}
            className="border-2 border-[#000000] px-2.5 py-1.5 text-sm"
          />
          <input
            type="number"
            min="0"
            step="0.5"
            placeholder="Hours"
            value={effortHours}
            onChange={(e) => setEffortHours(e.target.value)}
            className="border-2 border-[#000000] px-2.5 py-1.5 text-sm"
          />
          <input
            type="text"
            placeholder="Dependencies (e.g. 1.0)"
            value={dependencies}
            onChange={(e) => setDependencies(e.target.value)}
            className="sm:col-span-5 border-2 border-[#000000] px-2.5 py-1.5 text-sm"
          />
          <button
            type="submit"
            className="inline-flex items-center justify-center gap-1 border-2 border-[#000000] bg-[#C9A227] hover:bg-[#000000] hover:text-[#FFFFFF] font-bold text-sm px-3 py-1.5 cursor-pointer"
          >
            <Plus className="w-4 h-4" aria-hidden="true" /> Add Task
          </button>
        </form>

        {(() => {
          const visibleTasks = items.filter(
            (t) => showArchived || (!t.is_archived && t.cycle !== "previous" && t.status !== "Closed for this cycle")
          );
          if (busy && items.length === 0) {
            return <div className="border-2 border-[#000000] p-4 text-center font-bold bg-[#FFFFFF]">Loading…</div>;
          }
          if (visibleTasks.length === 0) {
            return <div className="border-2 border-[#000000] p-6 text-center bg-[#FFFFFF]">No tasks yet. Add one above.</div>;
          }
          return groupItemsByCollege(visibleTasks, colleges, activeCollegeId).map((grp) => (
            <div key={grp.key} className="border-2 border-[#000000] overflow-x-auto bg-[#FFFFFF]">
              <div className="border-b-2 border-[#000000] bg-[#FFFFFF] px-4 py-2 font-bold text-sm flex items-center justify-between">
                <span>{grp.label}</span>
                <span>{grp.items.length} tasks</span>
              </div>
              <table className="w-full text-left border-collapse text-sm">
                <thead>
                  <tr className="border-b-2 border-[#000000] bg-[#C9A227]">
                    <th className="p-3 font-bold">#</th>
                    <th className="p-3 font-bold">Task</th>
                    <th className="p-3 font-bold">Owner</th>
                    <th className="p-3 font-bold">Apply By / Official</th>
                    <th className="p-3 font-bold">Deps</th>
                    <th className="p-3 font-bold">Hours</th>
                    <th className="p-3 font-bold">%</th>
                    <th className="p-3 font-bold">Status</th>
                    <th className="p-3 font-bold">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {grp.items.map((t) => (
                    <tr key={t.id} className="border-b border-[#000000]">
                      <td className="p-3 font-bold">{t.number}</td>
                      <td className="p-3 font-semibold">{t.title}</td>
                      <td className="p-3 font-bold">{t.owner_code}</td>
                      <td className="p-3 whitespace-nowrap">
                        <div className="text-[11px] font-bold flex items-center gap-1.5">
                          <span>{t.target_label || "Apply by"}</span>
                          {t.days_left !== null && (
                            <span className="border border-[#000000] px-1 bg-[#C9A227]">
                              {t.days_left}d left
                            </span>
                          )}
                        </div>
                        <input
                          type="date"
                          aria-label={`Due date for ${t.title}`}
                          value={t.due_date || ""}
                          onChange={(e) =>
                            handleUpdate(t.id, { due_date: e.target.value || null })
                          }
                          className="border border-[#000000] px-1 py-0.5 text-xs mt-0.5"
                        />
                        {t.official_deadline && (
                          <div className="text-[11px] mt-0.5">Official: {t.official_deadline}</div>
                        )}
                        {t.cycle_dates && (t.cycle_dates.previous_date || t.cycle_dates.source_url) && (
                          <details className="text-[11px] mt-1">
                            <summary className="cursor-pointer underline font-semibold">Details</summary>
                            <div className="mt-1 space-y-0.5">
                              {t.cycle_dates.previous_date && (
                                <div>Prev cycle: {t.cycle_dates.previous_date}</div>
                              )}
                              {t.cycle_dates.source_url && (
                                <a
                                  href={t.cycle_dates.source_url}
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
                      <td className="p-3">{t.dependencies || "—"}</td>
                      <td className="p-3">{t.effort_hours ?? "—"}</td>
                      <td className="p-3">
                        <input
                          type="number"
                          min={0}
                          max={100}
                          aria-label={`Percent complete for ${t.title}`}
                          value={t.percent_complete}
                          onChange={(e) =>
                            handleUpdate(t.id, { percent_complete: Number(e.target.value) })
                          }
                          className="w-16 border border-[#000000] px-1.5 py-0.5 text-sm"
                        />
                      </td>
                      <td className="p-3">
                        <div className="flex flex-col gap-1">
                          <StatusBadge status={t.status} />
                          <select
                            aria-label={`Status for ${t.title}`}
                            value={t.status}
                            onChange={(e) =>
                              handleUpdate(t.id, { status: e.target.value as TrackerStatus })
                            }
                            className="border border-[#000000] bg-[#FFFFFF] text-xs px-1 py-0.5"
                          >
                            {STATUSES.map((s) => (
                              <option key={s} value={s}>{s}</option>
                            ))}
                          </select>
                        </div>
                      </td>
                      <td className="p-3">
                        <button
                          type="button"
                          aria-label={`Delete ${t.title}`}
                          onClick={() => handleDelete(t.id)}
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
          ));
        })()}
      </div>
    </AppShell>
  );
}
