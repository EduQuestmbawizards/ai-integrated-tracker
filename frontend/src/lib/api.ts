import type {
  AddToTrackerResponse,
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
    const detail =
      typeof data === "object" && data !== null && "detail" in data
        ? String((data as { detail: unknown }).detail)
        : `Request failed with status ${res.status}`;
    throw new ApiError(detail, res.status);
  }

  return data as T;
}

export const authApi = {
  register: (payload: {
    email: string;
    password: string;
    full_name: string;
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

export const trackerApi = {
  dashboard: (studentId: string) =>
    apiFetch<DashboardData>(`/api/students/${studentId}/dashboard`),

  // Milestones
  listMilestones: (studentId: string) =>
    apiFetch<Milestone[]>(`/api/students/${studentId}/milestones`),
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
  listTasks: (studentId: string) =>
    apiFetch<TaskItem[]>(`/api/students/${studentId}/tasks`),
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
  listDeadlines: (studentId: string) =>
    apiFetch<DeadlineItem[]>(`/api/students/${studentId}/deadlines`),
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
  listColleges: (studentId: string) =>
    apiFetch<CollegeItem[]>(`/api/students/${studentId}/colleges`),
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
  listGrades: (studentId: string) =>
    apiFetch<GradeItem[]>(`/api/students/${studentId}/grades`),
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
  listWeeklyReviews: (studentId: string) =>
    apiFetch<WeeklyReviewItem[]>(`/api/students/${studentId}/weekly-reviews`),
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
      deadlines: Record<string, unknown>[];
      tasks: Record<string, unknown>[];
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
  exportUrl: (studentId: string) => `/api/students/${studentId}/excel/export`,
};

export const remindersApi = {
  list: (studentId: string) =>
    apiFetch<ReminderItem[]>(`/api/students/${studentId}/reminders`),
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
