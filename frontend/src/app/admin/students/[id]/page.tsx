"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { AlertCircle, ArrowLeft, ShieldCheck, Trash2, UserX } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { CycleDates } from "@/components/CycleDates";
import { StatusBadge } from "@/components/StatusBadge";
import { ApiError, adminApi } from "@/lib/api";
import { groupItemsByCollege } from "@/lib/groupByCollege";
import type { AdminStudentDetail } from "@/lib/types";
import { useActiveStudent } from "@/lib/useActiveStudent";

type DetailTab =
  | "dashboard"
  | "milestones"
  | "tasks"
  | "deadlines"
  | "colleges"
  | "grades"
  | "weekly";

const TABS: { id: DetailTab; label: string }[] = [
  { id: "dashboard", label: "Dashboard" },
  { id: "milestones", label: "Milestones" },
  { id: "tasks", label: "Tasks" },
  { id: "deadlines", label: "Deadlines" },
  { id: "colleges", label: "Colleges" },
  { id: "grades", label: "Grades" },
  { id: "weekly", label: "Weekly Review" },
];

export default function AdminStudentDetailPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const userId = params?.id || "";
  const { user, loading } = useActiveStudent(false);
  const [detail, setDetail] = useState<AdminStudentDetail | null>(null);
  const [busy, setBusy] = useState(false);
  const [acting, setActing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<DetailTab>("dashboard");
  const [profileIdx, setProfileIdx] = useState(0);
  const [collegeFilter, setCollegeFilter] = useState("");

  const load = useCallback(async () => {
    if (!userId) return;
    setBusy(true);
    setError(null);
    try {
      setDetail(await adminApi.getStudent(userId));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load student details.");
    } finally {
      setBusy(false);
    }
  }, [userId]);

  useEffect(() => {
    if (user?.role === "Admin" && userId) {
      load();
    }
  }, [user, userId, load]);

  async function handleGrant() {
    if (!detail) return;
    if (!window.confirm(`Grant tracker access to ${detail.user.full_name} (${detail.user.email})?`)) {
      return;
    }
    setActing(true);
    setError(null);
    setNotice(null);
    try {
      await adminApi.grant(detail.user.id);
      setNotice("Access granted.");
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to grant access.");
    } finally {
      setActing(false);
    }
  }

  async function handleRevoke() {
    if (!detail) return;
    if (!window.confirm(`Revoke tracker access for ${detail.user.full_name} (${detail.user.email})?`)) {
      return;
    }
    setActing(true);
    setError(null);
    setNotice(null);
    try {
      await adminApi.revoke(detail.user.id);
      setNotice("Access revoked.");
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to revoke access.");
    } finally {
      setActing(false);
    }
  }

  async function handleDelete() {
    if (!detail) return;
    if (
      !window.confirm(
        `Permanently delete ${detail.user.full_name} (${detail.user.email}) and ALL their signup & tracker data? This cannot be undone.`
      )
    ) {
      return;
    }
    setActing(true);
    setError(null);
    try {
      await adminApi.deleteStudent(detail.user.id);
      router.replace("/admin");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to delete user.");
      setActing(false);
    }
  }

  if (loading || busy || !user) {
    return (
      <div className="p-8 text-sm font-bold text-[#000000]">
        Loading student details…
      </div>
    );
  }

  if (user.role !== "Admin") {
    return (
      <AppShell user={user} students={[]} activeStudent={null} onSelectStudent={() => {}}>
        <div className="border-2 border-[#000000] bg-[#C9A227] p-4 font-bold text-sm text-[#000000]">
          Admin access required.
        </div>
      </AppShell>
    );
  }

  const entry = detail?.profiles[profileIdx] || detail?.profiles[0] || null;
  const colleges = entry?.colleges || [];
  const filteredColleges = collegeFilter
    ? colleges.filter((c) => c.id === collegeFilter)
    : colleges;
  const filteredMilestones = (entry?.milestones || []).filter((m) =>
    collegeFilter ? (collegeFilter === "general" ? !m.college_id : m.college_id === collegeFilter) : true
  );
  const filteredTasks = (entry?.tasks || []).filter((t) =>
    collegeFilter ? (collegeFilter === "general" ? !t.college_id : t.college_id === collegeFilter) : true
  );
  const filteredDeadlines = (entry?.deadlines || []).filter((d) =>
    collegeFilter ? (collegeFilter === "general" ? !d.college_id : d.college_id === collegeFilter) : true
  );
  const filteredReviews = (entry?.weekly_reviews || []).filter((w) =>
    collegeFilter ? (collegeFilter === "general" ? !w.college_id : w.college_id === collegeFilter) : true
  );

  const milestoneGroups = groupItemsByCollege(entry?.milestones || [], colleges, collegeFilter);
  const taskGroups = groupItemsByCollege(entry?.tasks || [], colleges, collegeFilter);
  const deadlineGroups = groupItemsByCollege(entry?.deadlines || [], colleges, collegeFilter);
  const reviewGroups = groupItemsByCollege(entry?.weekly_reviews || [], colleges, collegeFilter);

  function computeTrackerSummary(
    name: string,
    rows: { status: string; is_overdue?: boolean; days_left?: number | null }[]
  ) {
    const active = rows.filter((r) => r.status !== "Dropped" && r.status !== "N/A");
    const done = active.filter((r) => r.status === "Done" || r.status === "Confirmed" || r.status === "Submitted").length;
    const inProg = active.filter((r) => r.status === "In progress").length;
    const blocked = active.filter((r) => r.status === "Blocked").length;
    const overdue = active.filter((r) => r.is_overdue).length;
    const due14 = active.filter(
      (r) => !r.is_overdue && r.days_left != null && r.days_left >= 0 && r.days_left <= 14
    ).length;
    const pct = active.length > 0 ? Math.round((done / active.length) * 100) : 0;
    return { name, total: active.length, done, inProg, blocked, overdue, due14, pct };
  }

  return (
    <AppShell user={user} students={[]} activeStudent={null} onSelectStudent={() => {}}>
      <div className="space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b-2 border-[#000000] pb-4">
          <div className="space-y-1">
            <Link
              href="/admin"
              className="inline-flex items-center gap-1 text-xs font-bold underline text-[#000000]"
            >
              <ArrowLeft className="w-3.5 h-3.5" aria-hidden="true" />
              Back to Admin Dashboard
            </Link>
            <h1 className="text-2xl font-bold text-[#000000]">
              {detail?.user.full_name || "Student Detail"} (Read-only)
            </h1>
          </div>

          {detail && (
            <div className="flex flex-wrap gap-2">
              {detail.user.approval_status !== "approved" && (
                <button
                  type="button"
                  disabled={acting}
                  onClick={handleGrant}
                  className="inline-flex items-center gap-1.5 border-2 border-[#000000] bg-[#C9A227] hover:bg-[#000000] hover:text-[#FFFFFF] text-[#000000] px-3 py-1.5 text-xs font-bold cursor-pointer"
                >
                  <ShieldCheck className="w-4 h-4" aria-hidden="true" />
                  Grant access
                </button>
              )}
              {detail.user.approval_status !== "revoked" && (
                <button
                  type="button"
                  disabled={acting}
                  onClick={handleRevoke}
                  className="inline-flex items-center gap-1.5 border-2 border-[#000000] bg-[#FFFFFF] hover:bg-[#000000] hover:text-[#FFFFFF] text-[#000000] px-3 py-1.5 text-xs font-bold cursor-pointer"
                >
                  <UserX className="w-4 h-4" aria-hidden="true" />
                  Revoke access
                </button>
              )}
              <button
                type="button"
                disabled={acting}
                onClick={handleDelete}
                className="inline-flex items-center gap-1.5 border-2 border-[#000000] bg-[#000000] hover:bg-[#C9A227] hover:text-[#000000] text-[#FFFFFF] px-3 py-1.5 text-xs font-bold cursor-pointer"
              >
                <Trash2 className="w-4 h-4" aria-hidden="true" />
                Delete User &amp; Data
              </button>
            </div>
          )}
        </div>

        {error && (
          <div
            role="alert"
            className="border-2 border-[#000000] bg-[#C9A227] p-3 flex items-start gap-2 text-sm font-semibold text-[#000000]"
          >
            <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" aria-hidden="true" />
            <span>{error}</span>
          </div>
        )}

        {notice && (
          <div
            role="status"
            className="border-2 border-[#000000] bg-[#FFFFFF] p-3 text-sm font-semibold text-[#000000]"
          >
            {notice}
          </div>
        )}

        {detail && (
          <>
            <section className="border-2 border-[#000000] bg-[#FFFFFF] p-4 grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3 text-sm">
              <div>
                <div className="text-xs font-bold uppercase">Email</div>
                <div className="font-semibold break-all">{detail.user.email}</div>
              </div>
              <div>
                <div className="text-xs font-bold uppercase">Phone</div>
                <div className="font-semibold">{detail.user.phone || "—"}</div>
              </div>
              <div>
                <div className="text-xs font-bold uppercase">Role</div>
                <div className="font-semibold">{detail.user.role}</div>
              </div>
              <div>
                <div className="text-xs font-bold uppercase">Signup (IST)</div>
                <div className="font-semibold">{detail.user.signup_ist}</div>
              </div>
              <div>
                <div className="text-xs font-bold uppercase">Approval Status</div>
                <span className="inline-block border-2 border-[#000000] bg-[#C9A227] px-2 py-0.5 text-xs font-bold uppercase">
                  {detail.user.approval_status}
                </span>
              </div>
            </section>

            {!entry ? (
              <div className="border-2 border-[#000000] bg-[#FFFFFF] p-6 text-sm">
                This user has not created a student tracker profile yet.
              </div>
            ) : (
              <>
                {/* Profile & University Filter Bar */}
                <div className="border-2 border-[#000000] bg-[#FFFFFF] p-3 flex flex-wrap items-center justify-between gap-3">
                  <div className="flex flex-wrap items-center gap-3">
                    {detail.profiles.length > 1 && (
                      <select
                        aria-label="Select profile"
                        value={profileIdx}
                        onChange={(e) => {
                          setProfileIdx(Number(e.target.value));
                          setCollegeFilter("");
                        }}
                        className="border-2 border-[#000000] bg-[#FFFFFF] px-2.5 py-1.5 text-xs font-bold"
                      >
                        {detail.profiles.map((p, idx) => (
                          <option key={p.profile.id} value={idx}>
                            Profile: {p.profile.full_name} ({p.profile.intake})
                          </option>
                        ))}
                      </select>
                    )}
                    <label className="flex items-center gap-2 text-xs font-bold">
                      <span>University filter:</span>
                      <select
                        aria-label="Filter by university"
                        value={collegeFilter}
                        onChange={(e) => setCollegeFilter(e.target.value)}
                        className="border-2 border-[#000000] bg-[#C9A227] text-[#000000] px-2.5 py-1.5 text-xs font-bold"
                      >
                        <option value="">All universities ({colleges.length})</option>
                        {colleges.map((c) => (
                          <option key={c.id} value={c.id}>
                            {c.canonical_name}
                          </option>
                        ))}
                        <option value="general">General (Unassigned)</option>
                      </select>
                    </label>
                  </div>
                  <div className="text-xs font-bold">
                    {entry.profile.target_country} · {entry.profile.target_course} ·{" "}
                    {entry.profile.degree_level} · {entry.profile.intake}
                  </div>
                </div>

                {/* Proper Tab Bar */}
                <div className="flex flex-wrap gap-1 border-b-2 border-[#000000] pb-2">
                  {TABS.map((t) => (
                    <button
                      key={t.id}
                      type="button"
                      onClick={() => setActiveTab(t.id)}
                      className={`border-2 border-[#000000] px-3 py-1.5 text-xs font-bold cursor-pointer ${
                        activeTab === t.id
                          ? "bg-[#C9A227] text-[#000000]"
                          : "bg-[#FFFFFF] text-[#000000] hover:bg-[#C9A227]"
                      }`}
                    >
                      {t.label}
                    </button>
                  ))}
                </div>

                {/* TAB: DASHBOARD */}
                {activeTab === "dashboard" && (
                  <div className="space-y-6">
                    <section className="border-2 border-[#000000] bg-[#FFFFFF] p-4 space-y-3">
                      <div className="border-b-2 border-[#000000] pb-2 flex flex-wrap justify-between gap-2">
                        <h2 className="text-base font-bold">
                          Student Profile: {entry.profile.full_name}
                        </h2>
                        <span className="text-xs font-bold">
                          Year-1 Net Target:{" "}
                          {entry.profile.year_one_net_price_target != null
                            ? `${entry.profile.budget_currency} ${entry.profile.year_one_net_price_target}`
                            : "Not set"}
                        </span>
                      </div>
                      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
                        <div>
                          <span className="font-bold">Curriculum:</span> {entry.profile.curriculum}
                        </div>
                        <div>
                          <span className="font-bold">Citizenship:</span>{" "}
                          {entry.profile.citizenship || "—"}
                        </div>
                        <div>
                          <span className="font-bold">Grades summary:</span>{" "}
                          {entry.profile.grades_summary || "—"}
                        </div>
                        <div>
                          <span className="font-bold">Budget / Aid:</span>{" "}
                          {entry.profile.budget_amount != null
                            ? `${entry.profile.budget_currency} ${entry.profile.budget_amount}`
                            : "—"}{" "}
                          · Aid needed: {entry.profile.aid_needed ? "Yes" : "No"}
                        </div>
                        <div className="sm:col-span-2">
                          <span className="font-bold">Test scores:</span>{" "}
                          {Object.keys(entry.profile.test_scores || {}).length
                            ? Object.entries(entry.profile.test_scores)
                                .map(([k, v]) => `${k}: ${v}`)
                                .join(", ")
                            : "—"}
                        </div>
                        <div className="sm:col-span-2">
                          <span className="font-bold">English scores:</span>{" "}
                          {Object.keys(entry.profile.english_score || {}).length
                            ? Object.entries(entry.profile.english_score)
                                .map(([k, v]) => `${k}: ${v}`)
                                .join(", ")
                            : "—"}
                        </div>
                      </div>
                    </section>

                    <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
                      {[
                        computeTrackerSummary("Milestones", filteredMilestones),
                        computeTrackerSummary(
                          "Tasks",
                          filteredTasks.map((t) => ({
                            status: t.status,
                            days_left: t.days_left,
                            is_overdue: t.days_left != null && t.days_left < 0 && t.status !== "Done",
                          }))
                        ),
                        computeTrackerSummary(
                          "Deadlines",
                          filteredDeadlines.map((d) => ({
                            status: d.submission_status,
                            is_overdue: d.is_overdue,
                            days_left: d.days_left,
                          }))
                        ),
                        computeTrackerSummary(
                          "Colleges",
                          filteredColleges.map((c) => ({
                            status: c.application_status,
                          }))
                        ),
                      ].map((card) => (
                        <div key={card.name} className="border-2 border-[#000000] bg-[#FFFFFF] p-4 space-y-2">
                          <div className="flex items-center justify-between border-b-2 border-[#000000] pb-1">
                            <span className="font-bold text-sm">{card.name}</span>
                            <span className="border border-[#000000] bg-[#C9A227] px-2 py-0.5 text-xs font-bold">
                              {card.pct}% done
                            </span>
                          </div>
                          <div className="grid grid-cols-2 gap-1 text-xs">
                            <div>Total: <strong>{card.total}</strong></div>
                            <div>Done: <strong>{card.done}</strong></div>
                            <div>In progress: <strong>{card.inProg}</strong></div>
                            <div>Blocked: <strong>{card.blocked}</strong></div>
                            <div>Overdue: <strong>{card.overdue}</strong></div>
                            <div>Due in 14d: <strong>{card.due14}</strong></div>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {/* TAB: MILESTONES */}
                {activeTab === "milestones" && (
                  <div className="space-y-4">
                    {milestoneGroups.length === 0 ? (
                      <div className="border-2 border-[#000000] bg-[#FFFFFF] p-6 text-sm">
                        No milestones recorded.
                      </div>
                    ) : (
                      milestoneGroups.map((group) => (
                        <section key={group.key} className="border-2 border-[#000000] bg-[#FFFFFF]">
                          <div className="border-b-2 border-[#000000] bg-[#C9A227] px-4 py-2 font-bold text-sm">
                            {group.label} ({group.items.length})
                          </div>
                          <div className="overflow-x-auto">
                            <table className="w-full text-left border-collapse text-xs">
                              <thead>
                                <tr className="border-b-2 border-[#000000]">
                                  <th className="p-2.5 font-bold">ID</th>
                                  <th className="p-2.5 font-bold">Milestone</th>
                                  <th className="p-2.5 font-bold">Phase</th>
                                  <th className="p-2.5 font-bold">Gate</th>
                                  <th className="p-2.5 font-bold">Owner</th>
                                  <th className="p-2.5 font-bold">Target Date</th>
                                  <th className="p-2.5 font-bold">Actual Date</th>
                                  <th className="p-2.5 font-bold">Days Left</th>
                                  <th className="p-2.5 font-bold">Status</th>
                                  <th className="p-2.5 font-bold">Pass Criteria / Notes</th>
                                </tr>
                              </thead>
                              <tbody>
                                {group.items.map((m) => (
                                  <tr key={m.id} className="border-b border-[#000000]">
                                    <td className="p-2.5 font-bold whitespace-nowrap">{m.code}</td>
                                    <td className="p-2.5 font-semibold">{m.name}</td>
                                    <td className="p-2.5">{m.phase}</td>
                                    <td className="p-2.5">{m.is_gate ? "Yes" : "No"}</td>
                                    <td className="p-2.5">{m.owner_code}</td>
                                    <td className="p-2.5 whitespace-nowrap">{m.target_date || "—"}</td>
                                    <td className="p-2.5 whitespace-nowrap">{m.actual_date || "—"}</td>
                                    <td className="p-2.5">{m.days_left ?? "—"}</td>
                                    <td className="p-2.5"><StatusBadge status={m.status} /></td>
                                    <td className="p-2.5">
                                      <div>{m.pass_criteria || "—"}</div>
                                      {m.notes && <div className="mt-1 font-semibold">{m.notes}</div>}
                                    </td>
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          </div>
                        </section>
                      ))
                    )}
                  </div>
                )}

                {/* TAB: TASKS */}
                {activeTab === "tasks" && (
                  <div className="space-y-4">
                    {taskGroups.length === 0 ? (
                      <div className="border-2 border-[#000000] bg-[#FFFFFF] p-6 text-sm">
                        No tasks recorded.
                      </div>
                    ) : (
                      taskGroups.map((group) => (
                        <section key={group.key} className="border-2 border-[#000000] bg-[#FFFFFF]">
                          <div className="border-b-2 border-[#000000] bg-[#C9A227] px-4 py-2 font-bold text-sm">
                            {group.label} ({group.items.length})
                          </div>
                          <div className="overflow-x-auto">
                            <table className="w-full text-left border-collapse text-xs">
                              <thead>
                                <tr className="border-b-2 border-[#000000]">
                                  <th className="p-2.5 font-bold">#</th>
                                  <th className="p-2.5 font-bold">Task</th>
                                  <th className="p-2.5 font-bold">Owner</th>
                                  <th className="p-2.5 font-bold">Start</th>
                                  <th className="p-2.5 font-bold">Target / Due</th>
                                  <th className="p-2.5 font-bold">Official Deadline</th>
                                  <th className="p-2.5 font-bold">Days Left</th>
                                  <th className="p-2.5 font-bold">Deps</th>
                                  <th className="p-2.5 font-bold">Hours</th>
                                  <th className="p-2.5 font-bold">%</th>
                                  <th className="p-2.5 font-bold">Status</th>
                                </tr>
                              </thead>
                              <tbody>
                                {group.items.map((t) => (
                                  <tr key={t.id} className="border-b border-[#000000]">
                                    <td className="p-2.5 font-bold whitespace-nowrap">{t.number}</td>
                                    <td className="p-2.5">
                                      <div className="font-semibold">{t.title}</div>
                                      {t.notes && <div className="text-[11px]">{t.notes}</div>}
                                    </td>
                                    <td className="p-2.5">{t.owner_code}</td>
                                    <td className="p-2.5 whitespace-nowrap">{t.start_date || "—"}</td>
                                    <td className="p-2.5 whitespace-nowrap">{t.due_date || "—"}</td>
                                    <td className="p-2.5 whitespace-nowrap">{t.official_deadline || "—"}</td>
                                    <td className="p-2.5">{t.days_left ?? "—"}</td>
                                    <td className="p-2.5">{t.dependencies || "—"}</td>
                                    <td className="p-2.5">{t.effort_hours ?? "—"}</td>
                                    <td className="p-2.5">{t.percent_complete}%</td>
                                    <td className="p-2.5"><StatusBadge status={t.status} /></td>
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          </div>
                        </section>
                      ))
                    )}
                  </div>
                )}

                {/* TAB: DEADLINES */}
                {activeTab === "deadlines" && (
                  <div className="space-y-4">
                    {deadlineGroups.length === 0 ? (
                      <div className="border-2 border-[#000000] bg-[#FFFFFF] p-6 text-sm">
                        No deadlines recorded.
                      </div>
                    ) : (
                      deadlineGroups.map((group) => (
                        <section key={group.key} className="border-2 border-[#000000] bg-[#FFFFFF]">
                          <div className="border-b-2 border-[#000000] bg-[#C9A227] px-4 py-2 font-bold text-sm">
                            {group.label} ({group.items.length})
                          </div>
                          <div className="p-3 space-y-3">
                            {group.items.map((d) => (
                              <div key={d.id} className="border-2 border-[#000000] p-3 space-y-2 text-xs">
                                <div className="flex flex-wrap items-center justify-between gap-2">
                                  <div className="font-bold text-sm">{d.item}</div>
                                  <div className="flex flex-wrap gap-2 items-center">
                                    <StatusBadge status={d.submission_status} />
                                    <span className="border border-[#000000] px-2 py-0.5 font-bold">
                                      {d.deadline_type} · {d.is_verified ? "Verified" : "Not verified"}
                                    </span>
                                  </div>
                                </div>
                                <CycleDates
                                  cycleDates={d.cycle_dates}
                                  intake={entry.profile.intake}
                                />
                                <div className="grid grid-cols-1 sm:grid-cols-3 gap-2 pt-1">
                                  <div>
                                    <span className="font-bold">Timezone:</span>{" "}
                                    {d.source_timezone || "—"} {d.due_time ? `· ${d.due_time}` : ""}
                                  </div>
                                  <div>
                                    <span className="font-bold">IST:</span> {d.ist_datetime || "—"}
                                  </div>
                                  <div>
                                    <span className="font-bold">Notes:</span>{" "}
                                    {d.confirmation_notes || "—"}
                                  </div>
                                </div>
                              </div>
                            ))}
                          </div>
                        </section>
                      ))
                    )}
                  </div>
                )}

                {/* TAB: COLLEGES */}
                {activeTab === "colleges" && (
                  <div className="space-y-4">
                    {filteredColleges.length === 0 ? (
                      <div className="border-2 border-[#000000] bg-[#FFFFFF] p-6 text-sm">
                        No colleges saved.
                      </div>
                    ) : (
                      filteredColleges.map((col) => (
                        <section key={col.id} className="border-2 border-[#000000] bg-[#FFFFFF]">
                          <div className="border-b-2 border-[#000000] bg-[#C9A227] px-4 py-2 flex flex-wrap justify-between gap-2 font-bold text-sm">
                            <span>
                              {col.canonical_name} ({col.country})
                            </span>
                            <span>
                              {col.program} · {col.category} · {col.round} · Decision: {col.decision}
                            </span>
                          </div>
                          <div className="p-4 space-y-3 text-xs">
                            <CycleDates cycleDates={col.cycle_dates} intake={entry.profile.intake} />
                            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                              <div><strong>Application:</strong> {col.application_status}</div>
                              <div><strong>Portfolio:</strong> {col.portfolio_status}</div>
                              <div><strong>Recommendations:</strong> {col.recommendations_status}</div>
                              <div><strong>School Report:</strong> {col.school_report_status}</div>
                              <div><strong>Test Scores:</strong> {col.test_scores_status}</div>
                              <div><strong>FAFSA:</strong> {col.show_fafsa ? col.fafsa_status : "N/A"}</div>
                              <div><strong>CSS Profile:</strong> {col.show_css ? col.css_status : "N/A"}</div>
                              <div><strong>Portal Checked:</strong> {col.portal_last_checked || "—"}</div>
                              <div><strong>Cost:</strong> {col.cost ?? "—"}</div>
                              <div><strong>Merit:</strong> {col.merit ?? "—"}</div>
                              <div><strong>Need Grant:</strong> {col.need_grant ?? "—"}</div>
                              <div>
                                <strong>Net Price:</strong> {col.net_price_display}
                                {col.within_target === true
                                  ? " (Within target)"
                                  : col.within_target === false
                                  ? " (Above target)"
                                  : ""}
                              </div>
                            </div>
                            {(col.credit_policy || col.credential_evaluation || col.notes) && (
                              <div className="border-t border-[#000000] pt-2 space-y-1">
                                {col.credit_policy && <div><strong>Credit Policy:</strong> {col.credit_policy}</div>}
                                {col.credential_evaluation && (
                                  <div><strong>Credential Evaluation:</strong> {col.credential_evaluation}</div>
                                )}
                                {col.notes && <div><strong>Notes:</strong> {col.notes}</div>}
                              </div>
                            )}
                          </div>
                        </section>
                      ))
                    )}
                  </div>
                )}

                {/* TAB: GRADES */}
                {activeTab === "grades" && (
                  <section className="border-2 border-[#000000] bg-[#FFFFFF]">
                    <div className="border-b-2 border-[#000000] bg-[#C9A227] px-4 py-2 font-bold text-sm">
                      Grades ({entry.grades.length})
                    </div>
                    {entry.grades.length === 0 ? (
                      <div className="p-6 text-sm">No grades entered.</div>
                    ) : (
                      <div className="overflow-x-auto">
                        <table className="w-full text-left border-collapse text-xs">
                          <thead>
                            <tr className="border-b-2 border-[#000000]">
                              <th className="p-2.5 font-bold">Subject</th>
                              <th className="p-2.5 font-bold">Board</th>
                              <th className="p-2.5 font-bold">Level</th>
                              <th className="p-2.5 font-bold">Earlier</th>
                              <th className="p-2.5 font-bold">Predicted</th>
                              <th className="p-2.5 font-bold">Mock</th>
                              <th className="p-2.5 font-bold">Final</th>
                              <th className="p-2.5 font-bold">Change vs Predicted</th>
                              <th className="p-2.5 font-bold">Notes</th>
                            </tr>
                          </thead>
                          <tbody>
                            {entry.grades.map((g) => (
                              <tr key={g.id} className="border-b border-[#000000]">
                                <td className="p-2.5 font-semibold">{g.subject}</td>
                                <td className="p-2.5">{g.board || "—"}</td>
                                <td className="p-2.5">{g.level || "—"}</td>
                                <td className="p-2.5">{g.earlier_result || "—"}</td>
                                <td className="p-2.5">{g.predicted || "—"}</td>
                                <td className="p-2.5">{g.mock || "—"}</td>
                                <td className="p-2.5">{g.final || "—"}</td>
                                <td className="p-2.5 font-bold">{g.change_vs_predicted ?? "—"}</td>
                                <td className="p-2.5">{g.notes || "—"}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </section>
                )}

                {/* TAB: WEEKLY REVIEW */}
                {activeTab === "weekly" && (
                  <div className="space-y-4">
                    {reviewGroups.length === 0 || filteredReviews.length === 0 ? (
                      <div className="border-2 border-[#000000] bg-[#FFFFFF] p-6 text-sm">
                        No weekly reviews recorded.
                      </div>
                    ) : (
                      reviewGroups.map((group) => (
                        <section key={group.key} className="border-2 border-[#000000] bg-[#FFFFFF]">
                          <div className="border-b-2 border-[#000000] bg-[#C9A227] px-4 py-2 font-bold text-sm">
                            {group.label} ({group.items.length})
                          </div>
                          <div className="p-3 space-y-3">
                            {group.items.map((w) => (
                              <div key={w.id} className="border-2 border-[#000000] p-3 text-xs space-y-1">
                                <div className="flex flex-wrap justify-between font-bold text-sm border-b border-[#000000] pb-1">
                                  <span>{w.week_label} ({w.week_start_date})</span>
                                  <span>Next Owner: {w.next_action_owner || "—"}</span>
                                </div>
                                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 pt-1">
                                  <div><strong>Deadlines checked:</strong> {w.deadlines_checked || "—"}</div>
                                  <div><strong>Portfolio vs gate:</strong> {w.portfolio_vs_gate || "—"}</div>
                                  <div><strong>Essays:</strong> {w.essays || "—"}</div>
                                  <div><strong>School report / recs:</strong> {w.school_report_recs || "—"}</div>
                                  <div><strong>Aid documents:</strong> {w.aid_documents || "—"}</div>
                                  <div><strong>Portals:</strong> {w.portals || "—"}</div>
                                  <div><strong>Studies &amp; wellbeing:</strong> {w.studies_wellbeing || "—"}</div>
                                  <div><strong>Decision:</strong> {w.decision || "—"}</div>
                                </div>
                              </div>
                            ))}
                          </div>
                        </section>
                      ))
                    )}
                  </div>
                )}
              </>
            )}
          </>
        )}
      </div>
    </AppShell>
  );
}
