"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { AlertCircle, CheckCircle2, Mail, RefreshCw, ShieldCheck, Trash2, UserX } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { ApiError, adminApi } from "@/lib/api";
import type {
  AdminAuditLogItem,
  AdminEmailLogItem,
  AdminStudentListItem,
} from "@/lib/types";
import { useActiveStudent } from "@/lib/useActiveStudent";

const STATUS_FILTERS: { label: string; value: string }[] = [
  { label: "All statuses", value: "" },
  { label: "Pending", value: "pending" },
  { label: "Approved", value: "approved" },
  { label: "Revoked", value: "revoked" },
];

export default function AdminDashboardPage() {
  const { user, loading } = useActiveStudent(false);
  const [students, setStudents] = useState<AdminStudentListItem[]>([]);
  const [auditLogs, setAuditLogs] = useState<AdminAuditLogItem[]>([]);
  const [emailLogs, setEmailLogs] = useState<AdminEmailLogItem[]>([]);
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [busy, setBusy] = useState(false);
  const [actionId, setActionId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const loadAll = useCallback(async () => {
    setBusy(true);
    setError(null);
    try {
      const [sList, aList, eList] = await Promise.all([
        adminApi.listStudents(search.trim(), statusFilter),
        adminApi.auditLogs(),
        adminApi.emailLogs(),
      ]);
      setStudents(sList);
      setAuditLogs(aList);
      setEmailLogs(eList);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load admin dashboard.");
    } finally {
      setBusy(false);
    }
  }, [search, statusFilter]);

  useEffect(() => {
    if (user?.role === "Admin") {
      loadAll();
    }
  }, [user, loadAll]);

  async function handleGrant(student: AdminStudentListItem) {
    if (
      !window.confirm(
        `Grant tracker access to ${student.full_name} (${student.email})?`
      )
    ) {
      return;
    }
    setActionId(student.id);
    setError(null);
    setNotice(null);
    try {
      const res = await adminApi.grant(student.id);
      if (res.email_status === "failed") {
        setNotice(
          `Access granted for ${student.full_name}, but notification email failed: ${res.email_error || "SMTP error"}. You can resend below.`
        );
      } else {
        setNotice(`Access granted for ${student.full_name} and confirmation email sent.`);
      }
      await loadAll();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to grant access.");
    } finally {
      setActionId(null);
    }
  }

  async function handleRevoke(student: AdminStudentListItem) {
    if (
      !window.confirm(
        `Revoke tracker access for ${student.full_name} (${student.email})? They and any linked Parent/Counselor will immediately lose access.`
      )
    ) {
      return;
    }
    setActionId(student.id);
    setError(null);
    setNotice(null);
    try {
      const res = await adminApi.revoke(student.id);
      if (res.email_status === "failed") {
        setNotice(
          `Access revoked for ${student.full_name}, but notification email failed: ${res.email_error || "SMTP error"}. You can resend below.`
        );
      } else {
        setNotice(`Access revoked for ${student.full_name} and notification email sent.`);
      }
      await loadAll();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to revoke access.");
    } finally {
      setActionId(null);
    }
  }

  async function handleDelete(student: AdminStudentListItem) {
    if (
      !window.confirm(
        `Permanently delete ${student.full_name} (${student.email}) and ALL their signup & tracker data (profiles, colleges, milestones, tasks, deadlines, grades)? This cannot be undone.`
      )
    ) {
      return;
    }
    setActionId(student.id);
    setError(null);
    setNotice(null);
    try {
      await adminApi.deleteStudent(student.id);
      setNotice(`Deleted ${student.full_name} (${student.email}) and all associated tracker data.`);
      await loadAll();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to delete user.");
    } finally {
      setActionId(null);
    }
  }

  async function handleResend(log: AdminEmailLogItem) {
    setActionId(log.id);
    setError(null);
    setNotice(null);
    try {
      const res = await adminApi.resendEmail(log.id);
      if (res.status === "sent") {
        setNotice(`Email resent successfully to ${log.recipient_email}.`);
      } else {
        setError(`Resend failed for ${log.recipient_email}: ${res.error_message}`);
      }
      await loadAll();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to resend email.");
    } finally {
      setActionId(null);
    }
  }

  if (loading || !user) {
    return (
      <div className="p-8 text-sm font-bold text-[#000000]">
        Loading admin console…
      </div>
    );
  }

  if (user.role !== "Admin") {
    return (
      <AppShell user={user} students={[]} activeStudent={null} onSelectStudent={() => {}}>
        <div className="border-2 border-[#000000] bg-[#C9A227] p-4 font-bold text-sm text-[#000000]">
          Admin access required. You do not have permission to view this page.
        </div>
      </AppShell>
    );
  }

  const pendingCount = students.filter((s) => s.approval_status === "pending").length;
  const approvedCount = students.filter((s) => s.approval_status === "approved").length;
  const revokedCount = students.filter((s) => s.approval_status === "revoked").length;
  const failedEmails = emailLogs.filter((e) => e.status === "failed");

  return (
    <AppShell user={user} students={[]} activeStudent={null} onSelectStudent={() => {}}>
      <div className="space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b-2 border-[#000000] pb-4">
          <div>
            <h1 className="text-2xl font-bold text-[#000000]">Admin Dashboard</h1>
            <p className="text-xs text-[#000000]">
              Review student signups, grant or revoke access, inspect student trackers, and monitor SMTP emails.
            </p>
          </div>
          <button
            type="button"
            onClick={loadAll}
            disabled={busy}
            className="inline-flex items-center gap-1.5 border-2 border-[#000000] bg-[#FFFFFF] hover:bg-[#C9A227] text-[#000000] px-3 py-1.5 text-xs font-bold cursor-pointer"
          >
            <RefreshCw className="w-3.5 h-3.5" aria-hidden="true" />
            {busy ? "Refreshing…" : "Refresh"}
          </button>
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
            className="border-2 border-[#000000] bg-[#FFFFFF] p-3 flex items-start gap-2 text-sm font-semibold text-[#000000]"
          >
            <CheckCircle2 className="w-4 h-4 shrink-0 mt-0.5" aria-hidden="true" />
            <span>{notice}</span>
          </div>
        )}

        {/* Summary KPI strip */}
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
          <div className="border-2 border-[#000000] bg-[#FFFFFF] p-3">
            <div className="text-xs font-bold uppercase text-[#000000]">Pending</div>
            <div className="text-2xl font-bold text-[#000000]">{pendingCount}</div>
          </div>
          <div className="border-2 border-[#000000] bg-[#FFFFFF] p-3">
            <div className="text-xs font-bold uppercase text-[#000000]">Approved</div>
            <div className="text-2xl font-bold text-[#000000]">{approvedCount}</div>
          </div>
          <div className="border-2 border-[#000000] bg-[#FFFFFF] p-3">
            <div className="text-xs font-bold uppercase text-[#000000]">Revoked</div>
            <div className="text-2xl font-bold text-[#000000]">{revokedCount}</div>
          </div>
          <div className="border-2 border-[#000000] bg-[#C9A227] p-3">
            <div className="text-xs font-bold uppercase text-[#000000]">Failed Emails</div>
            <div className="text-2xl font-bold text-[#000000]">{failedEmails.length}</div>
          </div>
        </div>

        {/* Search & status filter */}
        <div className="border-2 border-[#000000] bg-[#FFFFFF] p-4 flex flex-col sm:flex-row gap-3 items-stretch sm:items-end">
          <div className="flex-1">
            <label htmlFor="admin-search" className="block text-xs font-bold mb-1">
              Search by name, email, or phone
            </label>
            <input
              id="admin-search"
              type="text"
              placeholder="Search users…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="w-full border-2 border-[#000000] bg-[#FFFFFF] text-[#000000] px-3 py-1.5 text-sm"
            />
          </div>
          <div className="sm:w-48">
            <label htmlFor="admin-status" className="block text-xs font-bold mb-1">
              Status filter
            </label>
            <select
              id="admin-status"
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
              className="w-full border-2 border-[#000000] bg-[#FFFFFF] text-[#000000] px-3 py-1.5 text-sm font-semibold"
            >
              {STATUS_FILTERS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </div>
        </div>

        {/* Users table */}
        <section className="border-2 border-[#000000] bg-[#FFFFFF]">
          <div className="border-b-2 border-[#000000] bg-[#C9A227] px-4 py-2 font-bold text-sm text-[#000000]">
            Registered Users ({students.length})
          </div>
          {students.length === 0 ? (
            <div className="p-6 text-sm text-[#000000]">No users match the current filter.</div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left border-collapse text-sm">
                <thead>
                  <tr className="border-b-2 border-[#000000] bg-[#FFFFFF]">
                    <th className="p-3 font-bold">Name</th>
                    <th className="p-3 font-bold">Email</th>
                    <th className="p-3 font-bold">Phone</th>
                    <th className="p-3 font-bold">Role</th>
                    <th className="p-3 font-bold">Signup (IST)</th>
                    <th className="p-3 font-bold">Status</th>
                    <th className="p-3 font-bold">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {students.map((s) => (
                    <tr key={s.id} className="border-b border-[#000000]">
                      <td className="p-3 font-semibold">
                        <Link
                          href={`/admin/students/${s.id}`}
                          className="underline font-bold text-[#000000]"
                        >
                          {s.full_name}
                        </Link>
                        <div className="text-xs font-normal">
                          {s.student_profiles_count} profile(s) · {s.colleges_count} college(s)
                        </div>
                      </td>
                      <td className="p-3">{s.email}</td>
                      <td className="p-3 whitespace-nowrap">{s.phone || "—"}</td>
                      <td className="p-3">{s.role}</td>
                      <td className="p-3 whitespace-nowrap text-xs">{s.signup_ist}</td>
                      <td className="p-3">
                        <span
                          className={`inline-block border-2 border-[#000000] px-2 py-0.5 text-xs font-bold uppercase ${
                            s.approval_status === "approved"
                              ? "bg-[#C9A227] text-[#000000]"
                              : s.approval_status === "revoked"
                              ? "bg-[#000000] text-[#FFFFFF]"
                              : "bg-[#FFFFFF] text-[#000000]"
                          }`}
                        >
                          {s.approval_status}
                        </span>
                      </td>
                      <td className="p-3">
                        <div className="flex flex-wrap gap-2">
                          <Link
                            href={`/admin/students/${s.id}`}
                            className="border-2 border-[#000000] bg-[#FFFFFF] hover:bg-[#C9A227] text-[#000000] px-2.5 py-1 text-xs font-bold"
                          >
                            View
                          </Link>
                          {s.approval_status !== "approved" && (
                            <button
                              type="button"
                              disabled={actionId === s.id}
                              onClick={() => handleGrant(s)}
                              className="inline-flex items-center gap-1 border-2 border-[#000000] bg-[#C9A227] hover:bg-[#000000] hover:text-[#FFFFFF] text-[#000000] px-2.5 py-1 text-xs font-bold cursor-pointer"
                            >
                              <ShieldCheck className="w-3.5 h-3.5" aria-hidden="true" />
                              Grant access
                            </button>
                          )}
                          {s.approval_status !== "revoked" && (
                            <button
                              type="button"
                              disabled={actionId === s.id}
                              onClick={() => handleRevoke(s)}
                              className="inline-flex items-center gap-1 border-2 border-[#000000] bg-[#FFFFFF] hover:bg-[#000000] hover:text-[#FFFFFF] text-[#000000] px-2.5 py-1 text-xs font-bold cursor-pointer"
                            >
                              <UserX className="w-3.5 h-3.5" aria-hidden="true" />
                              Revoke access
                            </button>
                          )}
                          <button
                            type="button"
                            disabled={actionId === s.id}
                            onClick={() => handleDelete(s)}
                            className="inline-flex items-center gap-1 border-2 border-[#000000] bg-[#000000] hover:bg-[#C9A227] hover:text-[#000000] text-[#FFFFFF] px-2.5 py-1 text-xs font-bold cursor-pointer"
                          >
                            <Trash2 className="w-3.5 h-3.5" aria-hidden="true" />
                            Delete
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>

        {/* Audit Log & Email Delivery Logs */}
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          <section className="border-2 border-[#000000] bg-[#FFFFFF]">
            <div className="border-b-2 border-[#000000] bg-[#C9A227] px-4 py-2 font-bold text-sm text-[#000000]">
              Access Audit Log ({auditLogs.length})
            </div>
            {auditLogs.length === 0 ? (
              <div className="p-4 text-xs text-[#000000]">No grant/revoke actions recorded yet.</div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left border-collapse text-xs">
                  <thead>
                    <tr className="border-b-2 border-[#000000]">
                      <th className="p-2.5 font-bold">When (IST)</th>
                      <th className="p-2.5 font-bold">Admin</th>
                      <th className="p-2.5 font-bold">Action</th>
                      <th className="p-2.5 font-bold">User</th>
                    </tr>
                  </thead>
                  <tbody>
                    {auditLogs.map((log) => (
                      <tr key={log.id} className="border-b border-[#000000]">
                        <td className="p-2.5 whitespace-nowrap">{log.created_at_ist}</td>
                        <td className="p-2.5">{log.actor_email}</td>
                        <td className="p-2.5 font-bold uppercase">{log.action}</td>
                        <td className="p-2.5">
                          <div className="font-semibold">{log.target_name}</div>
                          <div>{log.target_email}</div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section className="border-2 border-[#000000] bg-[#FFFFFF]">
            <div className="border-b-2 border-[#000000] bg-[#C9A227] px-4 py-2 font-bold text-sm text-[#000000] flex items-center gap-2">
              <Mail className="w-4 h-4" aria-hidden="true" />
              <span>Email Delivery Log ({emailLogs.length})</span>
            </div>
            {emailLogs.length === 0 ? (
              <div className="p-4 text-xs text-[#000000]">No emails logged yet.</div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left border-collapse text-xs">
                  <thead>
                    <tr className="border-b-2 border-[#000000]">
                      <th className="p-2.5 font-bold">Time (IST)</th>
                      <th className="p-2.5 font-bold">Recipient</th>
                      <th className="p-2.5 font-bold">Type</th>
                      <th className="p-2.5 font-bold">Status</th>
                      <th className="p-2.5 font-bold">Action</th>
                    </tr>
                  </thead>
                  <tbody>
                    {emailLogs.map((log) => (
                      <tr key={log.id} className="border-b border-[#000000]">
                        <td className="p-2.5 whitespace-nowrap">{log.created_at_ist}</td>
                        <td className="p-2.5">{log.recipient_email}</td>
                        <td className="p-2.5">{log.email_type}</td>
                        <td className="p-2.5">
                          <span
                            className={`inline-block border border-[#000000] px-1.5 py-0.5 font-bold uppercase ${
                              log.status === "sent"
                                ? "bg-[#C9A227] text-[#000000]"
                                : "bg-[#000000] text-[#FFFFFF]"
                            }`}
                          >
                            {log.status}
                          </span>
                          {log.error_message && (
                            <div className="mt-1 text-[11px] font-semibold">
                              {log.error_message}
                            </div>
                          )}
                        </td>
                        <td className="p-2.5">
                          {log.status === "failed" ? (
                            <button
                              type="button"
                              disabled={actionId === log.id}
                              onClick={() => handleResend(log)}
                              className="border-2 border-[#000000] bg-[#C9A227] hover:bg-[#000000] hover:text-[#FFFFFF] text-[#000000] px-2 py-1 font-bold cursor-pointer"
                            >
                              Resend
                            </button>
                          ) : (
                            <span>—</span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </div>
      </div>
    </AppShell>
  );
}
