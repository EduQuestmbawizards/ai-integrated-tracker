"use client";

import { useCallback, useEffect, useState } from "react";
import { AlertCircle, Plus, Trash2 } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { ApiError, trackerApi } from "@/lib/api";
import type { CollegeItem, GradeItem, GradeValue } from "@/lib/types";
import { useActiveStudent } from "@/lib/useActiveStudent";

const GRADE_OPTIONS: GradeValue[] = ["", "A*", "A", "B", "C", "D", "E", "U"];

export default function GradesPage() {
  const {
    user,
    students,
    activeStudent,
    selectStudent,
    colleges: allColleges,
    activeCollegeId,
    selectCollege,
    loading,
  } = useActiveStudent(true);
  const [items, setItems] = useState<GradeItem[]>([]);
  const [colleges, setColleges] = useState<CollegeItem[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [subject, setSubject] = useState("");
  const [board, setBoard] = useState("CAIE");
  const [level, setLevel] = useState("A-Level");
  const [earlierResult, setEarlierResult] = useState<GradeValue>("");
  const [predicted, setPredicted] = useState<GradeValue>("");
  const [mock, setMock] = useState<GradeValue>("");
  const [finalGrade, setFinalGrade] = useState<GradeValue>("");

  const load = useCallback(async () => {
    if (!activeStudent) return;
    setBusy(true);
    setError(null);
    try {
      const [gList, cList] = await Promise.all([
        trackerApi.listGrades(activeStudent.id, activeCollegeId || undefined),
        trackerApi.listColleges(activeStudent.id, activeCollegeId || undefined),
      ]);
      setItems(gList);
      setColleges(cList);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load grades.");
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
      await trackerApi.createGrade(activeStudent.id, {
        subject,
        board,
        level,
        earlier_result: earlierResult,
        predicted,
        mock,
        final: finalGrade,
      });
      setSubject("");
      setEarlierResult("");
      setPredicted("");
      setMock("");
      setFinalGrade("");
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to add grade.");
    }
  }

  async function handleGradeUpdate(id: string, patch: Partial<GradeItem>) {
    if (!activeStudent) return;
    try {
      await trackerApi.updateGrade(activeStudent.id, id, patch);
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to update grade.");
    }
  }

  async function handleDelete(id: string) {
    if (!activeStudent) return;
    try {
      await trackerApi.deleteGrade(activeStudent.id, id);
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to delete grade.");
    }
  }

  if (loading || !user) {
    return (
      <div className="min-h-screen bg-[#FFFFFF] text-[#000000] flex items-center justify-center p-6">
        <div className="border-2 border-[#000000] p-6 font-bold">Loading grades…</div>
      </div>
    );
  }

  return (
    <AppShell
      user={user}
      students={students}
      activeStudent={activeStudent}
      onSelectStudent={selectStudent}
      colleges={allColleges}
      activeCollegeId={activeCollegeId}
      onSelectCollege={selectCollege}
    >
      <div className="space-y-6">
        <div className="flex items-center justify-between border-b-2 border-[#000000] pb-3">
          <div>
            <h1 className="text-2xl font-bold">A-Level Grades</h1>
            <p className="text-xs mt-0.5">
              Scale: A*, A, B, C, D, E, U. Change vs Predicted compares Predicted with Final only.
            </p>
          </div>
          <span className="text-sm font-bold border border-[#000000] px-2.5 py-1 bg-[#C9A227]">
            {items.length} subjects
          </span>
        </div>

        {error && (
          <div role="alert" className="border-2 border-[#000000] bg-[#C9A227] p-3 flex items-center gap-2 text-sm font-bold">
            <AlertCircle className="w-4 h-4 shrink-0" aria-hidden="true" />
            <span>{error}</span>
          </div>
        )}

        <form onSubmit={handleAdd} className="border-2 border-[#000000] p-4 grid grid-cols-2 sm:grid-cols-8 gap-3 bg-[#FFFFFF]">
          <input
            type="text"
            required
            placeholder="Subject"
            value={subject}
            onChange={(e) => setSubject(e.target.value)}
            className="col-span-2 border-2 border-[#000000] px-2.5 py-1.5 text-sm"
          />
          <input
            type="text"
            placeholder="Board"
            value={board}
            onChange={(e) => setBoard(e.target.value)}
            className="border-2 border-[#000000] px-2.5 py-1.5 text-sm"
          />
          <input
            type="text"
            placeholder="Level"
            value={level}
            onChange={(e) => setLevel(e.target.value)}
            className="border-2 border-[#000000] px-2.5 py-1.5 text-sm"
          />
          <select
            aria-label="Predicted grade"
            value={predicted}
            onChange={(e) => setPredicted(e.target.value as GradeValue)}
            className="border-2 border-[#000000] bg-[#FFFFFF] px-2 py-1.5 text-sm"
          >
            <option value="">Predicted</option>
            {GRADE_OPTIONS.filter(Boolean).map((g) => (
              <option key={g} value={g}>{g}</option>
            ))}
          </select>
          <select
            aria-label="Mock grade"
            value={mock}
            onChange={(e) => setMock(e.target.value as GradeValue)}
            className="border-2 border-[#000000] bg-[#FFFFFF] px-2 py-1.5 text-sm"
          >
            <option value="">Mock</option>
            {GRADE_OPTIONS.filter(Boolean).map((g) => (
              <option key={g} value={g}>{g}</option>
            ))}
          </select>
          <select
            aria-label="Final grade"
            value={finalGrade}
            onChange={(e) => setFinalGrade(e.target.value as GradeValue)}
            className="border-2 border-[#000000] bg-[#FFFFFF] px-2 py-1.5 text-sm"
          >
            <option value="">Final</option>
            {GRADE_OPTIONS.filter(Boolean).map((g) => (
              <option key={g} value={g}>{g}</option>
            ))}
          </select>
          <button
            type="submit"
            className="inline-flex items-center justify-center gap-1 border-2 border-[#000000] bg-[#C9A227] hover:bg-[#000000] hover:text-[#FFFFFF] font-bold text-sm px-3 py-1.5 cursor-pointer"
          >
            <Plus className="w-4 h-4" aria-hidden="true" /> Add
          </button>
        </form>

        <div className="border-2 border-[#000000] overflow-x-auto bg-[#FFFFFF]">
          <table className="w-full text-left border-collapse text-sm">
            <thead>
              <tr className="border-b-2 border-[#000000] bg-[#C9A227]">
                <th className="p-3 font-bold">Subject</th>
                <th className="p-3 font-bold">Board</th>
                <th className="p-3 font-bold">Level</th>
                <th className="p-3 font-bold">Earlier</th>
                <th className="p-3 font-bold">Predicted</th>
                <th className="p-3 font-bold">Mock</th>
                <th className="p-3 font-bold">Final</th>
                <th className="p-3 font-bold">Change vs Predicted</th>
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
                  <td colSpan={9} className="p-6 text-center">No subjects yet. Add one above.</td>
                </tr>
              ) : (
                items.map((g) => (
                  <tr key={g.id} className="border-b border-[#000000]">
                    <td className="p-3 font-bold">{g.subject}</td>
                    <td className="p-3">{g.board || "—"}</td>
                    <td className="p-3">{g.level}</td>
                    <td className="p-3">{g.earlier_result || "—"}</td>
                    <td className="p-3">
                      <select
                        aria-label={`Predicted for ${g.subject}`}
                        value={g.predicted}
                        onChange={(e) =>
                          handleGradeUpdate(g.id, { predicted: e.target.value as GradeValue })
                        }
                        className="border border-[#000000] bg-[#FFFFFF] px-1.5 py-0.5 text-sm font-bold"
                      >
                        {GRADE_OPTIONS.map((opt) => (
                          <option key={opt} value={opt}>{opt || "—"}</option>
                        ))}
                      </select>
                    </td>
                    <td className="p-3">{g.mock || "—"}</td>
                    <td className="p-3">
                      <select
                        aria-label={`Final for ${g.subject}`}
                        value={g.final}
                        onChange={(e) =>
                          handleGradeUpdate(g.id, { final: e.target.value as GradeValue })
                        }
                        className="border border-[#000000] bg-[#FFFFFF] px-1.5 py-0.5 text-sm font-bold"
                      >
                        {GRADE_OPTIONS.map((opt) => (
                          <option key={opt} value={opt}>{opt || "—"}</option>
                        ))}
                      </select>
                    </td>
                    <td className="p-3 font-bold">
                      {g.change_vs_predicted === null
                        ? ""
                        : g.change_vs_predicted > 0
                        ? `+${g.change_vs_predicted}`
                        : String(g.change_vs_predicted)}
                    </td>
                    <td className="p-3">
                      <button
                        type="button"
                        aria-label={`Delete ${g.subject}`}
                        onClick={() => handleDelete(g.id)}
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

        {colleges.length > 0 && (
          <div className="border-2 border-[#000000] bg-[#FFFFFF] p-4 space-y-2">
            <h2 className="font-bold text-base">Eligibility Check vs Saved Colleges</h2>
            <p className="text-xs">
              Current A-Level summary:{" "}
              <strong>
                {items.length > 0
                  ? items
                      .map((g) => `${g.subject}: ${g.final || g.predicted || g.mock || "TBD"}`)
                      .join(" · ")
                  : "No grades entered yet"}
              </strong>
            </p>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-2 text-xs">
              {colleges.map((c) => {
                const strongCount = items.filter((g) =>
                  ["A*", "A", "B"].includes((g.final || g.predicted || "").toUpperCase())
                ).length;
                return (
                  <div key={c.id} className="border border-[#000000] p-3 flex items-center justify-between gap-2">
                    <div>
                      <div className="font-bold">{c.canonical_name}</div>
                      <div>{c.program || "General"} · {c.country}</div>
                    </div>
                    <span className="border border-[#000000] bg-[#C9A227] px-2 py-0.5 font-bold">
                      {strongCount >= 3 ? "Meets A*-B baseline" : `${strongCount}/3 A*-B subjects`}
                    </span>
                  </div>
                );
              })}
            </div>
          </div>
        )}
      </div>
    </AppShell>
  );
}
