"use client";

import { useCallback, useEffect, useState } from "react";
import { AlertCircle, Bell, Plus, Trash2 } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { StatusBadge } from "@/components/StatusBadge";
import { ApiError, trackerApi } from "@/lib/api";
import type { DeadlineItem, DeadlineType, SubmissionStatus } from "@/lib/types";
import { useActiveStudent } from "@/lib/useActiveStudent";

const SUB_STATUSES: SubmissionStatus[] = ["Not yet", "Submitted", "Confirmed", "N/A"];

export default function DeadlinesPage() {
  const { user, students, activeStudent, selectStudent, loading } = useActiveStudent(true);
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
      setItems(await trackerApi.listDeadlines(activeStudent.id));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load deadlines.");
    } finally {
      setBusy(false);
    }
  }, [activeStudent]);

  useEffect(() => {
    load();
  }, [load]);

  async function handleAdd(e: React.FormEvent) {
    e.preventDefault();
    if (!activeStudent) return;
    setError(null);
    try {
      await trackerApi.createDeadline(activeStudent.id, {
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

        <div className="border-2 border-[#000000] overflow-x-auto bg-[#FFFFFF]">
          <table className="w-full text-left border-collapse text-sm">
            <thead>
              <tr className="border-b-2 border-[#000000] bg-[#C9A227]">
                <th className="p-3 font-bold">School</th>
                <th className="p-3 font-bold">Item</th>
                <th className="p-3 font-bold">Source Date / TZ</th>
                <th className="p-3 font-bold">IST</th>
                <th className="p-3 font-bold">Days Left</th>
                <th className="p-3 font-bold">Type / Check</th>
                <th className="p-3 font-bold">Reminders</th>
                <th className="p-3 font-bold">Status</th>
                <th className="p-3 font-bold">Actions</th>
              </tr>
            </thead>
            <tbody>
              {busy && items.length === 0 ? (
                <tr>
                  <td colSpan={9} className="p-4 text-center font-bold">Loading…</td>
                </tr>
              ) : items.length === 0 ? (
                <tr>
                  <td colSpan={9} className="p-6 text-center">No deadlines yet. Add one above.</td>
                </tr>
              ) : (
                items.map((d) => (
                  <tr key={d.id} className="border-b border-[#000000]">
                    <td className="p-3 font-bold">{d.school_name}</td>
                    <td className="p-3 font-semibold">{d.item}</td>
                    <td className="p-3 whitespace-nowrap">
                      {d.due_date}
                      {d.due_time ? ` ${d.due_time}` : ""}
                      {d.source_timezone ? ` (${d.source_timezone})` : ""}
                    </td>
                    <td className="p-3 whitespace-nowrap font-semibold">
                      {d.ist_datetime || "Time/TZ not set"}
                    </td>
                    <td className="p-3 font-bold">
                      {d.days_left < 0 ? (
                        <div className="flex flex-col gap-1">
                          <StatusBadge status="Overdue" />
                          <span className="text-xs">Passed {Math.abs(d.days_left)}d ago</span>
                        </div>
                      ) : d.days_left === 0 ? (
                        "Today"
                      ) : (
                        `${d.days_left}d left`
                      )}
                    </td>
                    <td className="p-3">
                      <div className="flex flex-col gap-1">
                        <span className="text-xs font-bold">
                          {d.is_estimated ? "Estimated, not official" : d.deadline_type} ({d.cycle_group})
                        </span>
                        {d.is_estimated && d.estimate_basis && (
                          <span className="text-[11px]">{d.estimate_basis}</span>
                        )}
                        <StatusBadge status={d.is_verified ? "Verified" : "Not verified"} />
                      </div>
                    </td>
                    <td className="p-3">
                      {d.active_reminder_days.length > 0 ? (
                        <span className="inline-flex items-center gap-1 border border-[#000000] bg-[#C9A227] px-2 py-0.5 text-xs font-bold">
                          <Bell className="w-3 h-3" aria-hidden="true" />
                          {d.active_reminder_days.join(", ")}d
                        </span>
                      ) : (
                        "—"
                      )}
                    </td>
                    <td className="p-3">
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
                    </td>
                    <td className="p-3">
                      <button
                        type="button"
                        aria-label={`Delete ${d.item}`}
                        onClick={() => handleDelete(d.id)}
                        className="border border-[#000000] p-1 hover:bg-[#000000] hover:text-[#FFFFFF] cursor-pointer"
                      >
                        <Trash2 className="w-4 h-4" />
                      </button>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </AppShell>
  );
}
