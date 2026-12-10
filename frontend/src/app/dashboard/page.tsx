"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { AlertCircle, ArrowRight, Bell, Check } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { CycleDates } from "@/components/CycleDates";
import { ApiError, remindersApi, trackerApi } from "@/lib/api";
import type { DashboardData, Milestone, ReminderItem } from "@/lib/types";
import { useActiveStudent } from "@/lib/useActiveStudent";

const TRACKER_ROUTES: Record<string, string> = {
  Milestones: "/milestones",
  Tasks: "/tasks",
  Deadlines: "/deadlines",
  Colleges: "/colleges",
};

export default function DashboardPage() {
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
  const [data, setData] = useState<DashboardData | null>(null);
  const [milestones, setMilestones] = useState<Milestone[]>([]);
  const [reminders, setReminders] = useState<ReminderItem[]>([]);
  const [dashLoading, setDashLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!activeStudent) return;
    let cancelled = false;
    setDashLoading(true);
    setError(null);
    Promise.all([
      trackerApi.dashboard(activeStudent.id, activeCollegeId || undefined),
      remindersApi.list(activeStudent.id, activeCollegeId || undefined),
      trackerApi.listMilestones(activeStudent.id, activeCollegeId || undefined),
    ])
      .then(([dashRes, remRes, msRes]) => {
        if (!cancelled) {
          setData(dashRes);
          setReminders(remRes.filter((r) => !r.is_read));
          setMilestones(msRes.filter((m) => m.status !== "Done" && m.status !== "Dropped").slice(0, 5));
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setError(err instanceof ApiError ? err.message : "Failed to load dashboard.");
        }
      })
      .finally(() => {
        if (!cancelled) setDashLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [activeStudent, activeCollegeId]);

  async function handleDismissReminder(id: string) {
    if (!activeStudent) return;
    try {
      await remindersApi.markRead(activeStudent.id, id);
      setReminders((prev) => prev.filter((r) => r.id !== id));
    } catch {
      // ignore
    }
  }

  if (loading || !user) {
    return (
      <div className="min-h-screen bg-[#FFFFFF] text-[#000000] flex items-center justify-center p-6">
        <div className="border-2 border-[#000000] p-6 font-bold">Loading dashboard…</div>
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
        <div className="border-2 border-[#000000] p-6 bg-[#FFFFFF] flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
          <div>
            <span className="inline-block bg-[#C9A227] border border-[#000000] px-2 py-0.5 text-xs font-bold mb-2">
              DASHBOARD · {activeStudent?.my_role || "MEMBER"}
            </span>
            <h1 className="text-2xl font-bold tracking-tight">
              {activeStudent ? activeStudent.full_name : "No student selected"}
            </h1>
            {activeStudent && (
              <p className="text-sm mt-1">
                {activeStudent.target_course} ({activeStudent.degree_level}) ·{" "}
                {activeStudent.target_country} · {activeStudent.intake}
              </p>
            )}
          </div>
          {activeStudent && (
            <div className="border-2 border-[#000000] p-3 text-sm bg-[#FFFFFF]">
              <div className="font-bold">Year-One Net Price Target</div>
              <div className="text-lg font-bold">
                {activeStudent.year_one_net_price_target !== null
                  ? `${activeStudent.budget_currency} ${activeStudent.year_one_net_price_target.toLocaleString()}`
                  : "Not set"}
              </div>
            </div>
          )}
        </div>

        {colleges.length === 0 && (
          <div className="border-2 border-[#000000] bg-[#FFFFFF] p-4 flex items-center justify-between gap-3 text-sm">
            <span className="font-bold">No universities added yet. Start by searching a university.</span>
            <Link
              href="/search"
              className="border-2 border-[#000000] bg-[#C9A227] px-3 py-1.5 font-bold no-underline"
            >
              Go to University Search
            </Link>
          </div>
        )}

        {error && (
          <div
            role="alert"
            className="border-2 border-[#000000] bg-[#C9A227] p-4 flex items-center gap-2 text-sm font-bold"
          >
            <AlertCircle className="w-4 h-4 shrink-0" aria-hidden="true" />
            <span>{error}</span>
          </div>
        )}

        {reminders.length > 0 && (
          <div className="border-2 border-[#000000] bg-[#C9A227] p-4 space-y-2">
            <div className="flex items-center gap-2 font-bold text-sm">
              <Bell className="w-4 h-4" aria-hidden="true" />
              <span>Upcoming Deadline Reminders ({reminders.length})</span>
            </div>
            <div className="space-y-1.5">
              {reminders.map((rem) => (
                <div
                  key={rem.id}
                  className="bg-[#FFFFFF] border border-[#000000] px-3 py-2 flex items-center justify-between gap-2 text-xs font-semibold"
                >
                  <span>{rem.message}</span>
                  <button
                    type="button"
                    onClick={() => handleDismissReminder(rem.id)}
                    className="inline-flex items-center gap-1 border border-[#000000] px-2 py-0.5 font-bold hover:bg-[#000000] hover:text-[#FFFFFF] cursor-pointer shrink-0"
                  >
                    <Check className="w-3 h-3" /> Dismiss
                  </button>
                </div>
              ))}
            </div>
          </div>
        )}

        {dashLoading && (
          <div className="border-2 border-[#000000] p-6 text-sm font-bold">
            Calculating tracker metrics…
          </div>
        )}

        {data && (
          <>
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
              {data.trackers.map((t) => (
                <Link
                  key={t.tracker}
                  href={TRACKER_ROUTES[t.tracker] || "/dashboard"}
                  className="border-2 border-[#000000] bg-[#FFFFFF] p-4 no-underline hover:bg-[#C9A227] block"
                >
                  <div className="flex items-center justify-between mb-2">
                    <h2 className="font-bold text-base">{t.tracker}</h2>
                    <ArrowRight className="w-4 h-4" aria-hidden="true" />
                  </div>
                  <div className="text-2xl font-bold mb-2">{t.percent_done}% done</div>
                  <div className="w-full h-3 border-2 border-[#000000] bg-[#FFFFFF] mb-3">
                    <div
                      className="h-full bg-[#000000]"
                      style={{ width: `${Math.min(100, Math.max(0, t.percent_done))}%` }}
                    />
                  </div>
                  <div className="grid grid-cols-2 gap-1 text-xs font-semibold">
                    <div>Total: {t.total}</div>
                    <div>Done: {t.done}</div>
                    <div>Overdue: {t.overdue}</div>
                    <div>Due 14d: {t.due_in_14_days}</div>
                  </div>
                </Link>
              ))}
            </div>

            <div className="border-2 border-[#000000] bg-[#FFFFFF] overflow-x-auto">
              <div className="border-b-2 border-[#000000] px-4 py-3 bg-[#C9A227]">
                <h2 className="font-bold text-base">Tracker Breakdown (Excludes Dropped / N/A from %)</h2>
              </div>
              <table className="w-full text-left border-collapse text-sm">
                <thead>
                  <tr className="border-b-2 border-[#000000]">
                    <th className="p-3 font-bold">Tracker</th>
                    <th className="p-3 font-bold">Total</th>
                    <th className="p-3 font-bold">Done</th>
                    <th className="p-3 font-bold">In Progress</th>
                    <th className="p-3 font-bold">Not Started</th>
                    <th className="p-3 font-bold">Blocked</th>
                    <th className="p-3 font-bold">Overdue</th>
                    <th className="p-3 font-bold">Due in 14d</th>
                    <th className="p-3 font-bold">% Done</th>
                  </tr>
                </thead>
                <tbody>
                  {data.trackers.map((t) => (
                    <tr key={t.tracker} className="border-b border-[#000000]">
                      <td className="p-3 font-bold">{t.tracker}</td>
                      <td className="p-3">{t.total}</td>
                      <td className="p-3">{t.done}</td>
                      <td className="p-3">{t.in_progress}</td>
                      <td className="p-3">{t.not_started}</td>
                      <td className="p-3 font-bold">{t.blocked}</td>
                      <td className="p-3 font-bold">{t.overdue}</td>
                      <td className="p-3">{t.due_in_14_days}</td>
                      <td className="p-3 font-bold">{t.percent_done}%</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="border-2 border-[#000000] bg-[#FFFFFF] p-5">
              <h2 className="font-bold text-lg mb-3">College Outcomes & Affordability</h2>
              <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-7 gap-3 text-sm">
                <div className="border border-[#000000] p-3">
                  <div className="text-xs font-bold">Total</div>
                  <div className="text-xl font-bold">{data.college_outcomes.total}</div>
                </div>
                <div className="border border-[#000000] p-3 bg-[#C9A227]">
                  <div className="text-xs font-bold">Accepted</div>
                  <div className="text-xl font-bold">{data.college_outcomes.accepted}</div>
                </div>
                <div className="border border-[#000000] p-3">
                  <div className="text-xs font-bold">Waitlisted</div>
                  <div className="text-xl font-bold">{data.college_outcomes.waitlisted}</div>
                </div>
                <div className="border border-[#000000] p-3">
                  <div className="text-xs font-bold">Deferred</div>
                  <div className="text-xl font-bold">{data.college_outcomes.deferred}</div>
                </div>
                <div className="border border-[#000000] p-3">
                  <div className="text-xs font-bold">Pending</div>
                  <div className="text-xl font-bold">{data.college_outcomes.pending}</div>
                </div>
                <div className="border border-[#000000] p-3">
                  <div className="text-xs font-bold">Within Target</div>
                  <div className="text-xl font-bold">{data.college_outcomes.within_target_count}</div>
                </div>
                <div className="border border-[#000000] p-3">
                  <div className="text-xs font-bold">Awaiting Offer</div>
                  <div className="text-xl font-bold">{data.college_outcomes.awaiting_offer_count}</div>
                </div>
              </div>
            </div>

            {milestones.length > 0 && (
              <div className="border-2 border-[#000000] bg-[#FFFFFF] p-5 space-y-3">
                <div className="flex items-center justify-between">
                  <h2 className="font-bold text-lg">Next 5 Milestones & Gate Status</h2>
                  <Link href="/milestones" className="text-xs font-bold underline">
                    View all
                  </Link>
                </div>
                <div className="grid grid-cols-1 md:grid-cols-5 gap-2 text-xs">
                  {milestones.map((m) => (
                    <div key={m.id} className="border-2 border-[#000000] p-3 space-y-1">
                      <div className="flex items-center justify-between gap-1">
                        <span className="font-bold">{m.code}</span>
                        {m.is_gate && (
                          <span className="border border-[#000000] bg-[#C9A227] px-1.5 py-0.5 font-bold">
                            GATE
                          </span>
                        )}
                      </div>
                      <div className="font-bold">{m.name}</div>
                      <div>Target: {m.target_date || "—"}</div>
                      <div>Status: <strong>{m.status}</strong></div>
                      <CycleDates cycleDates={m.cycle_dates} intake={activeStudent?.intake} compact />
                    </div>
                  ))}
                </div>
              </div>
            )}
          </>
        )}
      </div>
    </AppShell>
  );
}
