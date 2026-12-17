import type {
  AddToTrackerResponse,
  AdminAuditLogItem,
  AdminEmailLogItem,
  AdminStudentDetail,
  AdminStudentListItem,
  AICallLogItem,
  AIResearchRun,
  AuthResponse,
  CollegeItem,
  DashboardData,
  DeadlineItem,
  ExcelCommitResponse,
  ExcelPreviewResponse,
  GradeItem,
  InviteCreateResponse,
  MemberItem,
  Milestone,
  ProgramCheckResponse,
  RegisterRole,
  ReminderItem,
  ResolveUniversityResponse,
  SearchAllResponse,
  SearchSectionName,
  SearchSectionResponse,
  StudentFileItem,
  StudentProfile,
  StudentProfileCreate,
  TaskItem,
  User,
  UserRole,
  WeeklyReviewItem,
} from "./types";

function getCookie(name: string): string | null {
  if (typeof document === "undefined") return null;
  const match = document.cookie.match(new RegExp(`(^| )${name}=([^;]+)`));
  return match ? decodeURIComponent(match[2]) : null;
}

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

function formatApiErrorDetail(raw: unknown, status: number): string {
  if (typeof raw === "string" && raw.trim()) {
    return raw;
  }
  if (Array.isArray(raw) && raw.length > 0) {
    const parts = raw.map((item) => {
      if (typeof item === "string") return item;
      if (typeof item === "object" && item !== null) {
        const obj = item as { loc?: unknown[]; msg?: unknown };
        const msg = String(obj.msg || "Invalid value").replace(/^Value error,\s*/i, "");
        const loc = Array.isArray(obj.loc)
          ? obj.loc.filter((p) => p !== "body").map(String).join(".")
          : "";
        return loc ? `${loc}: ${msg}` : msg;
      }
      return String(item);
    });
    return parts.join("; ");
  }
  if (typeof raw === "object" && raw !== null) {
    const obj = raw as { message?: unknown; msg?: unknown };
    if (obj.message) return String(obj.message);
    if (obj.msg) return String(obj.msg);
    return JSON.stringify(raw);
  }
  return `Request failed with status ${status}`;
}

export async function apiFetch<T>(path: string, options: RequestInit = {}): Promise<T> {
  const method = (options.method || "GET").toUpperCase();
  const headers = new Headers(options.headers || {});
  if (!headers.has("Content-Type") && !(options.body instanceof FormData)) {
    headers.set("Content-Type", "application/json");
  }

  if (["POST", "PUT", "PATCH", "DELETE"].includes(method)) {
    const csrf = getCookie("csrf_token");
    if (csrf) {
      headers.set("X-CSRF-Token", csrf);
    }
  }

  const res = await fetch(path, {
    ...options,
    method,
    headers,
    credentials: "include",
  });

  if (res.status === 204) {
    return undefined as T;
  }

  const text = await res.text();
  let data: unknown = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = { detail: text };
    }
  }

  if (!res.ok) {
    const rawDetail =
      typeof data === "object" && data !== null && "detail" in data
        ? (data as { detail: unknown }).detail
        : undefined;
    throw new ApiError(formatApiErrorDetail(rawDetail, res.status), res.status);
  }

  return data as T;
}

export const authApi = {
  register: (payload: {
    email: string;
    password: string;
    full_name: string;
    phone: string;
    role: RegisterRole;
  }) =>
    apiFetch<AuthResponse>("/api/auth/register", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  login: (payload: { email: string; password: string }) =>
    apiFetch<AuthResponse>("/api/auth/login", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  logout: () => apiFetch<{ status: string }>("/api/auth/logout", { method: "POST" }),
  me: () => apiFetch<User>("/api/auth/me"),
};

export const studentsApi = {
  list: () => apiFetch<StudentProfile[]>("/api/students"),
  create: (payload: StudentProfileCreate) =>
    apiFetch<StudentProfile>("/api/students", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  get: (studentId: string) => apiFetch<StudentProfile>(`/api/students/${studentId}`),
  update: (studentId: string, payload: Partial<StudentProfileCreate>) =>
    apiFetch<StudentProfile>(`/api/students/${studentId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  listMembers: (studentId: string) =>
    apiFetch<MemberItem[]>(`/api/students/${studentId}/members`),
  createInvite: (
    studentId: string,
    payload: { invited_email: string; role: UserRole; owner_code: string }
  ) =>
    apiFetch<InviteCreateResponse>(`/api/students/${studentId}/invites`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  revokeMember: (studentId: string, accessId: string) =>
    apiFetch<void>(`/api/students/${studentId}/members/${accessId}`, {
      method: "DELETE",
    }),
  acceptInvite: (token: string) =>
    apiFetch<{ id: string; student_id: string; role: string }>("/api/invites/accept", {
      method: "POST",
      body: JSON.stringify({ token }),
    }),
};

function withCollegeQuery(path: string, collegeId?: string): string {
  if (!collegeId) return path;
  const sep = path.includes("?") ? "&" : "?";
  return `${path}${sep}college_id=${encodeURIComponent(collegeId)}`;
}

export const trackerApi = {
  dashboard: (studentId: string, collegeId?: string) =>
    apiFetch<DashboardData>(withCollegeQuery(`/api/students/${studentId}/dashboard`, collegeId)),

  // Milestones
  listMilestones: (studentId: string, collegeId?: string) =>
    apiFetch<Milestone[]>(withCollegeQuery(`/api/students/${studentId}/milestones`, collegeId)),
  createMilestone: (studentId: string, payload: Partial<Milestone>) =>
    apiFetch<Milestone>(`/api/students/${studentId}/milestones`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  updateMilestone: (studentId: string, id: string, payload: Partial<Milestone>) =>
    apiFetch<Milestone>(`/api/students/${studentId}/milestones/${id}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  deleteMilestone: (studentId: string, id: string) =>
    apiFetch<void>(`/api/students/${studentId}/milestones/${id}`, { method: "DELETE" }),

  // Tasks
  listTasks: (studentId: string, collegeId?: string) =>
    apiFetch<TaskItem[]>(withCollegeQuery(`/api/students/${studentId}/tasks`, collegeId)),
  createTask: (studentId: string, payload: Partial<TaskItem>) =>
    apiFetch<TaskItem>(`/api/students/${studentId}/tasks`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  updateTask: (studentId: string, id: string, payload: Partial<TaskItem>) =>
    apiFetch<TaskItem>(`/api/students/${studentId}/tasks/${id}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  deleteTask: (studentId: string, id: string) =>
    apiFetch<void>(`/api/students/${studentId}/tasks/${id}`, { method: "DELETE" }),

  // Deadlines
  listDeadlines: (studentId: string, collegeId?: string) =>
    apiFetch<DeadlineItem[]>(withCollegeQuery(`/api/students/${studentId}/deadlines`, collegeId)),
  createDeadline: (studentId: string, payload: Partial<DeadlineItem>) =>
    apiFetch<DeadlineItem>(`/api/students/${studentId}/deadlines`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  updateDeadline: (studentId: string, id: string, payload: Partial<DeadlineItem>) =>
    apiFetch<DeadlineItem>(`/api/students/${studentId}/deadlines/${id}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  deleteDeadline: (studentId: string, id: string) =>
    apiFetch<void>(`/api/students/${studentId}/deadlines/${id}`, { method: "DELETE" }),

  // Colleges
  listColleges: (studentId: string, collegeId?: string) =>
    apiFetch<CollegeItem[]>(withCollegeQuery(`/api/students/${studentId}/colleges`, collegeId)),
  createCollege: (studentId: string, payload: Partial<CollegeItem>) =>
    apiFetch<CollegeItem>(`/api/students/${studentId}/colleges`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  updateCollege: (studentId: string, id: string, payload: Partial<CollegeItem>) =>
    apiFetch<CollegeItem>(`/api/students/${studentId}/colleges/${id}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  deleteCollege: (studentId: string, id: string) =>
    apiFetch<void>(`/api/students/${studentId}/colleges/${id}`, { method: "DELETE" }),

  // Grades
  listGrades: (studentId: string, collegeId?: string) =>
    apiFetch<GradeItem[]>(withCollegeQuery(`/api/students/${studentId}/grades`, collegeId)),
  createGrade: (studentId: string, payload: Partial<GradeItem>) =>
    apiFetch<GradeItem>(`/api/students/${studentId}/grades`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  updateGrade: (studentId: string, id: string, payload: Partial<GradeItem>) =>
    apiFetch<GradeItem>(`/api/students/${studentId}/grades/${id}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  deleteGrade: (studentId: string, id: string) =>
    apiFetch<void>(`/api/students/${studentId}/grades/${id}`, { method: "DELETE" }),

  // Weekly Reviews
  listWeeklyReviews: (studentId: string, collegeId?: string) =>
    apiFetch<WeeklyReviewItem[]>(
      withCollegeQuery(`/api/students/${studentId}/weekly-reviews`, collegeId)
    ),
  createWeeklyReview: (studentId: string, payload: Partial<WeeklyReviewItem>) =>
    apiFetch<WeeklyReviewItem>(`/api/students/${studentId}/weekly-reviews`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  updateWeeklyReview: (studentId: string, id: string, payload: Partial<WeeklyReviewItem>) =>
    apiFetch<WeeklyReviewItem>(`/api/students/${studentId}/weekly-reviews/${id}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  deleteWeeklyReview: (studentId: string, id: string) =>
    apiFetch<void>(`/api/students/${studentId}/weekly-reviews/${id}`, { method: "DELETE" }),
};

export const aiApi = {
  resolveUniversity: (studentId: string, query: string, country_hint = "") =>
    apiFetch<ResolveUniversityResponse>(`/api/students/${studentId}/ai/resolve-university`, {
      method: "POST",
      body: JSON.stringify({ query, country_hint }),
    }),

  researchCollege: (
    studentId: string,
    payload: {
      college_id: string;
      program?: string;
      degree_level?: string;
      intake?: string;
      applicant_type?: string;
      refresh?: boolean;
    }
  ) =>
    apiFetch<AIResearchRun>(`/api/students/${studentId}/ai/research`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  listRuns: (studentId: string) =>
    apiFetch<AIResearchRun[]>(`/api/students/${studentId}/ai/runs`),

  approveRun: (
    studentId: string,
    runId: string,
    approved_fact_ids: string[],
    rejected_fact_ids: string[]
  ) =>
    apiFetch<AIResearchRun>(`/api/students/${studentId}/ai/runs/${runId}/approve`, {
      method: "POST",
      body: JSON.stringify({ approved_fact_ids, rejected_fact_ids }),
    }),

  checkProgram: (
    studentId: string,
    payload: {
      canonical_name: string;
      short_name: string;
      country: string;
      official_domain: string;
      course: string;
      degree_level: string;
      intake: string;
    }
  ) =>
    apiFetch<ProgramCheckResponse>(`/api/students/${studentId}/ai/check-program`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  searchSection: (
    studentId: string,
    payload: {
      canonical_name: string;
      short_name: string;
      country: string;
      official_domain: string;
      course: string;
      degree_level: string;
      intake: string;
      citizenship: string;
      curriculum: string;
      grades_summary: string;
      section: SearchSectionName;
      refresh?: boolean;
    }
  ) =>
    apiFetch<SearchSectionResponse>(`/api/students/${studentId}/ai/search-report/section`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  searchAll: (
    studentId: string,
    payload: {
      canonical_name: string;
      short_name: string;
      country: string;
      official_domain: string;
      course: string;
      degree_level: string;
      intake: string;
      citizenship: string;
      curriculum: string;
      grades_summary: string;
      refresh?: boolean;
    }
  ) =>
    apiFetch<SearchAllResponse>(`/api/students/${studentId}/ai/search-report/all`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  addToTracker: (
    studentId: string,
    payload: {
      canonical_name: string;
      short_name: string;
      country: string;
      official_domain: string;
      program: string;
      cost_year_one: number | null;
      cost_currency?: string;
      deadlines: Record<string, unknown>[];
      tasks: Record<string, unknown>[];
      requirements_items?: Record<string, unknown>[];
      how_to_apply_items?: Record<string, unknown>[];
      scholarships_items?: Record<string, unknown>[];
      financial_aid_items?: Record<string, unknown>[];
      section_statuses?: Record<string, string>;
      internal_lead_days?: number;
      confirm_estimated?: boolean;
      generate_full_milestones?: boolean;
      owner_code?: string;
      preview_only: boolean;
    }
  ) =>
    apiFetch<AddToTrackerResponse>(`/api/students/${studentId}/ai/search-report/add-to-tracker`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  listLogs: (studentId: string) =>
    apiFetch<AICallLogItem[]>(`/api/students/${studentId}/ai/logs`),
};

export const excelApi = {
  preview: (studentId: string, file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return apiFetch<ExcelPreviewResponse>(`/api/students/${studentId}/excel/preview`, {
      method: "POST",
      body: fd,
    });
  },
  commit: (studentId: string, file: File, duplicateStrategy: "skip" | "update") => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("duplicate_strategy", duplicateStrategy);
    return apiFetch<ExcelCommitResponse>(`/api/students/${studentId}/excel/commit`, {
      method: "POST",
      body: fd,
    });
  },
  exportUrl: (studentId: string, collegeId?: string) =>
    withCollegeQuery(`/api/students/${studentId}/excel/export`, collegeId),
  downloadExport: async (studentId: string, collegeId?: string): Promise<void> => {
    const url = withCollegeQuery(`/api/students/${studentId}/excel/export`, collegeId);
    const res = await fetch(url, { credentials: "include" });
    if (!res.ok) {
      let detail = `Export failed with status ${res.status}`;
      try {
        const errJson = (await res.json()) as { detail?: unknown };
        if (errJson?.detail) detail = formatApiErrorDetail(errJson.detail, res.status);
      } catch {
        // ignore JSON parse errors
      }
      throw new ApiError(detail, res.status);
    }
    const blob = await res.blob();
    const disp = res.headers.get("content-disposition") || "";
    const m = disp.match(/filename="?([^"]+)"?/i);
    const filename = m ? m[1] : "unitracker_export.xlsx";
    const objUrl = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = objUrl;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(objUrl);
  },
};

export const remindersApi = {
  list: (studentId: string, collegeId?: string) =>
    apiFetch<ReminderItem[]>(withCollegeQuery(`/api/students/${studentId}/reminders`, collegeId)),
  markRead: (studentId: string, notificationId: string) =>
    apiFetch<ReminderItem>(`/api/students/${studentId}/reminders/${notificationId}/read`, {
      method: "POST",
    }),
};

export const filesApi = {
  list: (studentId: string) =>
    apiFetch<StudentFileItem[]>(`/api/students/${studentId}/files`),
  upload: (studentId: string, file: File, category = "document") => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("category", category);
    return apiFetch<StudentFileItem>(`/api/students/${studentId}/files`, {
      method: "POST",
      body: fd,
    });
  },
  downloadUrl: (studentId: string, fileId: string) =>
    `/api/students/${studentId}/files/${fileId}/download`,
  delete: (studentId: string, fileId: string) =>
    apiFetch<void>(`/api/students/${studentId}/files/${fileId}`, {
      method: "DELETE",
    }),
};

export const adminApi = {
  listStudents: (q = "", status = "") => {
    const params = new URLSearchParams();
    if (q) params.set("q", q);
    if (status) params.set("status", status);
    const qs = params.toString();
    return apiFetch<AdminStudentListItem[]>(`/api/admin/students${qs ? `?${qs}` : ""}`);
  },
  getStudent: (userId: string) => apiFetch<AdminStudentDetail>(`/api/admin/students/${userId}`),
  grant: (userId: string) =>
    apiFetch<{ id: string; approval_status: string; email_status: string; email_error: string }>(
      `/api/admin/students/${userId}/grant`,
      { method: "POST" }
    ),
  revoke: (userId: string) =>
    apiFetch<{ id: string; approval_status: string; email_status: string; email_error: string }>(
      `/api/admin/students/${userId}/revoke`,
      { method: "POST" }
    ),
  deleteStudent: (userId: string) =>
    apiFetch<{ deleted: boolean; id: string; email: string }>(
      `/api/admin/students/${userId}`,
      { method: "DELETE" }
    ),
  auditLogs: () => apiFetch<AdminAuditLogItem[]>("/api/admin/audit-logs"),
  emailLogs: () => apiFetch<AdminEmailLogItem[]>("/api/admin/email-logs"),
  resendEmail: (logId: string) =>
    apiFetch<{ id: string; status: string; error_message: string; sent_at_ist: string | null }>(
      `/api/admin/email-logs/${logId}/resend`,
      { method: "POST" }
    ),
};
