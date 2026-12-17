"use client";

import { useCallback, useEffect, useState } from "react";
import { AlertCircle, CheckCircle2, Download, FileSpreadsheet, Trash2, Upload } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { ApiError, excelApi, filesApi } from "@/lib/api";
import type { ExcelCommitResponse, ExcelPreviewResponse, StudentFileItem } from "@/lib/types";
import { useActiveStudent } from "@/lib/useActiveStudent";

export default function ImportExportPage() {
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
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<ExcelPreviewResponse | null>(null);
  const [commitResult, setCommitResult] = useState<ExcelCommitResponse | null>(null);
  const [dupStrategy, setDupStrategy] = useState<"skip" | "update">("skip");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [storedFiles, setStoredFiles] = useState<StudentFileItem[]>([]);
  const [docFile, setDocFile] = useState<File | null>(null);

  const loadFiles = useCallback(async () => {
    if (!activeStudent) return;
    try {
      setStoredFiles(await filesApi.list(activeStudent.id));
    } catch {
      // ignore initial load errors
    }
  }, [activeStudent]);

  useEffect(() => {
    loadFiles();
  }, [loadFiles]);

  async function handlePreview(e: React.FormEvent) {
    e.preventDefault();
    if (!activeStudent || !file) return;
    setBusy(true);
    setError(null);
    setCommitResult(null);
    try {
      setPreview(await excelApi.preview(activeStudent.id, file));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to preview workbook.");
    } finally {
      setBusy(false);
    }
  }

  async function handleCommit() {
    if (!activeStudent || !file) return;
    setBusy(true);
    setError(null);
    try {
      const res = await excelApi.commit(activeStudent.id, file, dupStrategy);
      setCommitResult(res);
      setPreview(null);
      await reload();
      await loadFiles();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to commit import.");
    } finally {
      setBusy(false);
    }
  }

  async function handleDocUpload(e: React.FormEvent) {
    e.preventDefault();
    if (!activeStudent || !docFile) return;
    setBusy(true);
    setError(null);
    try {
      await filesApi.upload(activeStudent.id, docFile, "document");
      setDocFile(null);
      await loadFiles();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to upload file.");
    } finally {
      setBusy(false);
    }
  }

  async function handleDeleteFile(fileId: string) {
    if (!activeStudent) return;
    try {
      await filesApi.delete(activeStudent.id, fileId);
      await loadFiles();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to delete file.");
    }
  }

  async function handleExport() {
    if (!activeStudent) return;
    setBusy(true);
    setError(null);
    try {
      await excelApi.downloadExport(activeStudent.id, activeCollegeId || undefined);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to export Excel workbook.");
    } finally {
      setBusy(false);
    }
  }

  if (loading || !user) {
    return (
      <div className="min-h-screen bg-[#FFFFFF] text-[#000000] flex items-center justify-center p-6">
        <div className="border-2 border-[#000000] p-6 font-bold">Loading Excel tools…</div>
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
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 border-b-2 border-[#000000] pb-3">
          <div>
            <h1 className="text-2xl font-bold">Excel Import & Export</h1>
            <p className="text-xs mt-0.5">
              Maps Dashboard, Milestones, Tasks (WBS), Deadlines, Colleges, A-Level Grades, and Weekly Review.
            </p>
          </div>
          {activeStudent && (
            <button
              type="button"
              disabled={busy}
              onClick={handleExport}
              className="inline-flex items-center gap-2 border-2 border-[#000000] bg-[#C9A227] hover:bg-[#000000] hover:text-[#FFFFFF] px-4 py-2 text-sm font-bold cursor-pointer"
            >
              <Download className="w-4 h-4" aria-hidden="true" />
              Export .xlsx (with formulas)
            </button>
          )}
        </div>

        {error && (
          <div role="alert" className="border-2 border-[#000000] bg-[#C9A227] p-3 flex items-center gap-2 text-sm font-bold">
            <AlertCircle className="w-4 h-4 shrink-0" aria-hidden="true" />
            <span>{error}</span>
          </div>
        )}

        {commitResult && (
          <div className="border-2 border-[#000000] bg-[#C9A227] p-4 flex items-center gap-2 text-sm font-bold">
            <CheckCircle2 className="w-5 h-5 shrink-0" aria-hidden="true" />
            <span>
              Import committed: {commitResult.inserted} inserted, {commitResult.updated} updated,{" "}
              {commitResult.skipped} skipped.
            </span>
          </div>
        )}

        <form onSubmit={handlePreview} className="border-2 border-[#000000] p-6 bg-[#FFFFFF] space-y-4">
          <div className="flex items-center gap-2 font-bold text-base">
            <FileSpreadsheet className="w-5 h-5" aria-hidden="true" />
            <span>Upload .xlsx to Preview & Validate</span>
          </div>
          <input
            type="file"
            accept=".xlsx"
            onChange={(e) => {
              setFile(e.target.files?.[0] || null);
              setPreview(null);
            }}
            className="block w-full border-2 border-[#000000] p-2 text-sm bg-[#FFFFFF]"
          />
          <button
            type="submit"
            disabled={!file || busy}
            className="inline-flex items-center gap-2 border-2 border-[#000000] bg-[#C9A227] hover:bg-[#000000] hover:text-[#FFFFFF] font-bold text-sm px-4 py-2 cursor-pointer"
          >
            <Upload className="w-4 h-4" aria-hidden="true" />
            {busy ? "Validating…" : "Preview Import"}
          </button>
        </form>

        {preview && (
          <div className="border-2 border-[#000000] p-6 bg-[#FFFFFF] space-y-4">
            <h2 className="font-bold text-lg">Import Preview</h2>

            <div className="grid grid-cols-2 sm:grid-cols-6 gap-2 text-xs font-bold">
              {Object.entries(preview.counts).map(([k, v]) => (
                <div key={k} className="border border-[#000000] p-2">
                  <div>{k}</div>
                  <div className="text-lg">{v}</div>
                </div>
              ))}
            </div>

            {preview.year_one_net_price_target !== null && (
              <div className="text-sm font-bold">
                Year-One Net Price Target detected: {preview.year_one_net_price_target.toLocaleString()}
              </div>
            )}

            {preview.errors.length > 0 && (
              <div className="border-2 border-[#000000] bg-[#000000] text-[#FFFFFF] p-4 space-y-2 text-xs">
                <div className="flex items-center justify-between gap-2">
                  <div className="font-bold text-sm">Validation Errors ({preview.errors.length})</div>
                  <button
                    type="button"
                    onClick={() => {
                      const blob = new Blob([preview.errors.join("\n")], { type: "text/plain" });
                      const url = URL.createObjectURL(blob);
                      const a = document.createElement("a");
                      a.href = url;
                      a.download = "unitracker-import-errors.txt";
                      a.click();
                      URL.revokeObjectURL(url);
                    }}
                    className="inline-flex items-center gap-1 border border-[#FFFFFF] px-2.5 py-1 font-bold cursor-pointer"
                  >
                    <Download className="w-3.5 h-3.5" /> Download error report
                  </button>
                </div>
                {(() => {
                  const grouped: Record<string, string[]> = {};
                  for (const err of preview.errors) {
                    const sheet = err.split(" row ")[0] || "General";
                    if (!grouped[sheet]) grouped[sheet] = [];
                    grouped[sheet].push(err);
                  }
                  return Object.entries(grouped).map(([sheet, errs]) => (
                    <div key={sheet} className="border-t border-[#FFFFFF] pt-1.5 space-y-0.5">
                      <div className="font-bold">{sheet} ({errs.length})</div>
                      {errs.slice(0, 10).map((e, i) => (
                        <div key={i}>• {e}</div>
                      ))}
                      {errs.length > 10 && <div>… and {errs.length - 10} more</div>}
                    </div>
                  ));
                })()}
              </div>
            )}

            {preview.duplicates.length > 0 && (
              <div className="border-2 border-[#000000] bg-[#C9A227] p-4 space-y-2 text-xs">
                <div className="font-bold text-sm">
                  Duplicate Rows Detected ({preview.duplicates.length})
                </div>
                {preview.duplicates.map((d, i) => (
                  <div key={i}>• {d}</div>
                ))}
                <div className="pt-2 flex items-center gap-4 font-bold">
                  <label className="flex items-center gap-1.5">
                    <input
                      type="radio"
                      name="dupStrategy"
                      checked={dupStrategy === "skip"}
                      onChange={() => setDupStrategy("skip")}
                      className="accent-[#000000]"
                    />
                    Skip duplicates
                  </label>
                  <label className="flex items-center gap-1.5">
                    <input
                      type="radio"
                      name="dupStrategy"
                      checked={dupStrategy === "update"}
                      onChange={() => setDupStrategy("update")}
                      className="accent-[#000000]"
                    />
                    Update existing
                  </label>
                </div>
              </div>
            )}

            {preview.can_commit && (
              <button
                type="button"
                disabled={busy}
                onClick={handleCommit}
                className="border-2 border-[#000000] bg-[#C9A227] hover:bg-[#000000] hover:text-[#FFFFFF] font-bold text-sm px-5 py-2.5 cursor-pointer"
              >
                {busy ? "Saving…" : "Confirm & Save Import"}
              </button>
            )}
          </div>
        )}

        <div className="border-2 border-[#000000] p-6 bg-[#FFFFFF] space-y-4">
          <h2 className="font-bold text-lg">Saved Files & Documents (Supabase Storage)</h2>
          <form onSubmit={handleDocUpload} className="flex flex-col sm:flex-row gap-3">
            <input
              type="file"
              onChange={(e) => setDocFile(e.target.files?.[0] || null)}
              className="flex-1 border-2 border-[#000000] p-2 text-sm bg-[#FFFFFF]"
            />
            <button
              type="submit"
              disabled={!docFile || busy}
              className="inline-flex items-center justify-center gap-1.5 border-2 border-[#000000] bg-[#C9A227] hover:bg-[#000000] hover:text-[#FFFFFF] font-bold text-sm px-4 py-2 cursor-pointer"
            >
              <Upload className="w-4 h-4" /> Upload File
            </button>
          </form>

          {storedFiles.length === 0 ? (
            <p className="text-sm">No files saved yet.</p>
          ) : (
            <table className="w-full text-left border-collapse text-sm">
              <thead>
                <tr className="border-b-2 border-[#000000]">
                  <th className="p-2 font-bold">Filename</th>
                  <th className="p-2 font-bold">Category</th>
                  <th className="p-2 font-bold">Storage</th>
                  <th className="p-2 font-bold">Size</th>
                  <th className="p-2 font-bold">Actions</th>
                </tr>
              </thead>
              <tbody>
                {storedFiles.map((f) => (
                  <tr key={f.id} className="border-b border-[#000000]">
                    <td className="p-2 font-semibold">{f.filename}</td>
                    <td className="p-2">{f.category}</td>
                    <td className="p-2 font-bold">{f.storage_backend}</td>
                    <td className="p-2">{Math.max(1, Math.round(f.size_bytes / 1024))} KB</td>
                    <td className="p-2 flex items-center gap-2">
                      {activeStudent && (
                        <a
                          href={filesApi.downloadUrl(activeStudent.id, f.id)}
                          className="border border-[#000000] px-2 py-0.5 text-xs font-bold no-underline hover:bg-[#C9A227]"
                        >
                          Download
                        </a>
                      )}
                      <button
                        type="button"
                        aria-label={`Delete ${f.filename}`}
                        onClick={() => handleDeleteFile(f.id)}
                        className="border border-[#000000] p-1 hover:bg-[#000000] hover:text-[#FFFFFF] cursor-pointer"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>
    </AppShell>
  );
}
