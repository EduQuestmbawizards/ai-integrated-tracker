"use client";

import { useCallback, useEffect, useState } from "react";
import { AlertCircle, Copy, Plus, Trash2 } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { ApiError, aiApi, studentsApi } from "@/lib/api";
import type { AICallLogItem, MemberItem, UserRole } from "@/lib/types";
import { useActiveStudent } from "@/lib/useActiveStudent";

export default function SettingsPage() {
  const {
    user,
    students,
    activeStudent,
    selectStudent,
    colleges,
    activeCollegeId,
    selectCollege,
    loading,
    reload,
  } = useActiveStudent(true);
  const [members, setMembers] = useState<MemberItem[]>([]);
  const [error, setError] = useState<string | null>(null);

  const [inviteEmail, setInviteEmail] = useState("");
  const [inviteRole, setInviteRole] = useState<UserRole>("Parent");
  const [ownerCode, setOwnerCode] = useState("F");
  const [lastInviteToken, setLastInviteToken] = useState<string | null>(null);

  const [targetPrice, setTargetPrice] = useState("");
  const [aiLogs, setAiLogs] = useState<AICallLogItem[]>([]);

  const loadMembers = useCallback(async () => {
    if (!activeStudent) return;
    setTargetPrice(
      activeStudent.year_one_net_price_target !== null
        ? String(activeStudent.year_one_net_price_target)
        : ""
    );
    try {
      const [mList, logs] = await Promise.all([
        studentsApi.listMembers(activeStudent.id),
        aiApi.listLogs(activeStudent.id),
      ]);
      setMembers(mList);
      setAiLogs(logs);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load members.");
    }
  }, [activeStudent]);

  useEffect(() => {
    loadMembers();
  }, [loadMembers]);

  async function handleSaveTarget(e: React.FormEvent) {
    e.preventDefault();
    if (!activeStudent) return;
    setError(null);
    try {
      await studentsApi.update(activeStudent.id, {
        year_one_net_price_target: targetPrice ? Number(targetPrice) : null,
      });
      await reload();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to update settings.");
    }
  }

  async function handleInvite(e: React.FormEvent) {
    e.preventDefault();
    if (!activeStudent) return;
    setError(null);
    try {
      const res = await studentsApi.createInvite(activeStudent.id, {
        invited_email: inviteEmail,
        role: inviteRole,
        owner_code: ownerCode,
      });
      setLastInviteToken(res.invite_token);
      setInviteEmail("");
      await loadMembers();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to send invite.");
    }
  }

  async function handleRevoke(accessId: string) {
    if (!activeStudent) return;
    try {
      await studentsApi.revokeMember(activeStudent.id, accessId);
      await loadMembers();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to revoke member.");
    }
  }

  if (loading || !user) {
    return (
      <div className="min-h-screen bg-[#FFFFFF] text-[#000000] flex items-center justify-center p-6">
        <div className="border-2 border-[#000000] p-6 font-bold">Loading settings…</div>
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
        <h1 className="text-2xl font-bold border-b-2 border-[#000000] pb-3">
          Settings & Access Control
        </h1>

        {error && (
          <div role="alert" className="border-2 border-[#000000] bg-[#C9A227] p-3 flex items-center gap-2 text-sm font-bold">
            <AlertCircle className="w-4 h-4 shrink-0" aria-hidden="true" />
            <span>{error}</span>
          </div>
        )}

        <form onSubmit={handleSaveTarget} className="border-2 border-[#000000] p-4 bg-[#FFFFFF] space-y-3">
          <h2 className="font-bold text-base">Affordability Target</h2>
          <div className="flex flex-col sm:flex-row gap-3">
            <input
              type="number"
              min="0"
              placeholder="Year-one net price target"
              value={targetPrice}
              onChange={(e) => setTargetPrice(e.target.value)}
              className="border-2 border-[#000000] px-3 py-1.5 text-sm flex-1"
            />
            <button
              type="submit"
              className="border-2 border-[#000000] bg-[#C9A227] hover:bg-[#000000] hover:text-[#FFFFFF] font-bold text-sm px-4 py-1.5 cursor-pointer"
            >
              Save Target
            </button>
          </div>
        </form>

        <div className="border-2 border-[#000000] p-4 bg-[#FFFFFF] space-y-4">
          <h2 className="font-bold text-base">Invite Parent / Counselor</h2>
          <form onSubmit={handleInvite} className="grid grid-cols-1 sm:grid-cols-4 gap-3">
            <input
              type="email"
              required
              placeholder="Email address"
              value={inviteEmail}
              onChange={(e) => setInviteEmail(e.target.value)}
              className="border-2 border-[#000000] px-2.5 py-1.5 text-sm"
            />
            <select
              aria-label="Invite role"
              value={inviteRole}
              onChange={(e) => setInviteRole(e.target.value as UserRole)}
              className="border-2 border-[#000000] bg-[#FFFFFF] px-2.5 py-1.5 text-sm font-semibold"
            >
              <option value="Parent">Parent</option>
              <option value="Counselor">Counselor</option>
              <option value="Student">Student</option>
              <option value="Admin">Admin</option>
            </select>
            <input
              type="text"
              required
              placeholder="Owner code (F/M/C)"
              value={ownerCode}
              onChange={(e) => setOwnerCode(e.target.value)}
              className="border-2 border-[#000000] px-2.5 py-1.5 text-sm"
            />
            <button
              type="submit"
              className="inline-flex items-center justify-center gap-1 border-2 border-[#000000] bg-[#C9A227] hover:bg-[#000000] hover:text-[#FFFFFF] font-bold text-sm px-3 py-1.5 cursor-pointer"
            >
              <Plus className="w-4 h-4" aria-hidden="true" /> Send Invite
            </button>
          </form>

          {lastInviteToken && (
            <div className="border-2 border-[#000000] bg-[#C9A227] p-3 text-xs font-bold flex items-center justify-between gap-2">
              <span className="break-all">
                Invite link (single-use, 72h): /invite/{lastInviteToken}
              </span>
              <button
                type="button"
                onClick={() => navigator.clipboard?.writeText(`${window.location.origin}/invite/${lastInviteToken}`)}
                className="border border-[#000000] bg-[#FFFFFF] px-2 py-1 inline-flex items-center gap-1 shrink-0 cursor-pointer"
              >
                <Copy className="w-3.5 h-3.5" /> Copy
              </button>
            </div>
          )}

          <table className="w-full text-left border-collapse text-sm">
            <thead>
              <tr className="border-b-2 border-[#000000]">
                <th className="p-2 font-bold">Email</th>
                <th className="p-2 font-bold">Role</th>
                <th className="p-2 font-bold">Code</th>
                <th className="p-2 font-bold">Status</th>
                <th className="p-2 font-bold">Revoke</th>
              </tr>
            </thead>
            <tbody>
              {members.map((m) => (
                <tr key={m.id} className="border-b border-[#000000]">
                  <td className="p-2">{m.invited_email}</td>
                  <td className="p-2 font-semibold">{m.role}</td>
                  <td className="p-2 font-bold">{m.owner_code}</td>
                  <td className="p-2">{m.status}</td>
                  <td className="p-2">
                    <button
                      type="button"
                      aria-label={`Revoke ${m.invited_email}`}
                      onClick={() => handleRevoke(m.id)}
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

        <div className="border-2 border-[#000000] p-4 bg-[#FFFFFF] space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="font-bold text-base">AI Call Log (Sources & Tokens)</h2>
            <span className="border border-[#000000] bg-[#C9A227] px-2 py-0.5 text-xs font-bold">
              {aiLogs.length} calls
            </span>
          </div>
          {aiLogs.length === 0 ? (
            <p className="text-xs">No AI research calls recorded yet.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left border-collapse text-xs">
                <thead>
                  <tr className="border-b-2 border-[#000000]">
                    <th className="p-2 font-bold">Time</th>
                    <th className="p-2 font-bold">University</th>
                    <th className="p-2 font-bold">Section</th>
                    <th className="p-2 font-bold">Provider / Model</th>
                    <th className="p-2 font-bold">Tokens</th>
                    <th className="p-2 font-bold">Sources</th>
                  </tr>
                </thead>
                <tbody>
                  {aiLogs.map((log) => (
                    <tr key={log.id} className="border-b border-[#000000]">
                      <td className="p-2 whitespace-nowrap">{log.created_at.slice(0, 16).replace("T", " ")}</td>
                      <td className="p-2 font-bold">{log.college_name || "—"}</td>
                      <td className="p-2">{log.section}</td>
                      <td className="p-2">{log.provider} · {log.model}</td>
                      <td className="p-2 font-bold">{log.tokens_used ?? "—"}</td>
                      <td className="p-2">{log.sources.length}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>
    </AppShell>
  );
}
