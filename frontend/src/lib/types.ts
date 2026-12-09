export type UserRole = "Student" | "Parent" | "Counselor" | "Admin";
export type RegisterRole = "Student" | "Parent" | "Counselor";
export type TrackerStatus =
  | "Not started"
  | "In progress"
  | "Blocked"
  | "Done"
  | "Dropped"
  | "Closed for this cycle";
export type CycleGroupType = "passed" | "current" | "next_cycle";
export type CollegeCategory = "Reach" | "Target-Reach" | "Target" | "Likely";
export type DeadlineType = "Official" | "Internal target";
export type SubmissionStatus = "Not yet" | "Submitted" | "Confirmed" | "N/A";
export type GradeValue = "" | "A*" | "A" | "B" | "C" | "D" | "E" | "U";

export interface User {
  id: string;
  email: string;
  full_name: string;
  role: UserRole;
  is_active: boolean;
}

export interface AuthResponse {
  user: User;
  csrf_token: string;
}

export interface OwnerCodeItem {
  code: string;
  label: string;
}

export interface StudentProfile {
  id: string;
  owner_user_id: string;
  full_name: string;
  target_country: string;
  target_course: string;
  degree_level: string;
  intake: string;
  curriculum: string;
  grades_summary: string;
  test_scores: Record<string, string>;
  english_score: Record<string, string>;
  citizenship: string;
  budget_amount: number | null;
  budget_currency: string;
  year_one_net_price_target: number | null;
  aid_needed: boolean;
  custom_owner_codes: OwnerCodeItem[];
  my_role: UserRole | null;
  created_at: string;
  updated_at: string;
}

export type StudentProfileCreate = Omit<
  StudentProfile,
  "id" | "owner_user_id" | "my_role" | "created_at" | "updated_at"
>;

export interface MemberItem {
  id: string;
  student_id: string;
  user_id: string | null;
  invited_email: string;
  role: UserRole;
  owner_code: string;
  status: string;
  expires_at: string | null;
  created_at: string;
}

export interface InviteCreateResponse {
  id: string;
  student_id: string;
  invited_email: string;
  role: UserRole;
  owner_code: string;
  status: string;
  expires_at: string;
  invite_token: string;
}

export interface Milestone {
  id: string;
  student_id: string;
  college_id?: string | null;
  cycle?: "previous" | "target";
  code: string;
  name: string;
  phase: string;
  is_gate: boolean;
  target_date: string | null;
  pass_criteria: string;
  owner_code: string;
  status: TrackerStatus;
  actual_date: string | null;
  notes: string;
  sort_order: number;
  days_left: number | null;
}

export interface TaskItem {
  id: string;
  student_id: string;
  college_id?: string | null;
  milestone_id?: string | null;
  cycle?: "previous" | "target";
  is_archived?: boolean;
  number: string;
  title: string;
  sub_tasks: string[];
  owner_code: string;
  start_date: string | null;
  due_date: string | null;
  official_deadline: string | null;
  target_label: string;
  dependencies: string;
  effort_hours: number | null;
  status: TrackerStatus;
  percent_complete: number;
  notes: string;
  sort_order: number;
  days_left: number | null;
}

export interface DeadlineItem {
  id: string;
  student_id: string;
  college_id: string | null;
  school_name: string;
  item: string;
  due_date: string;
  official_date: string | null;
  expected_date: string | null;
  source_tag: string;
  due_time: string | null;
  source_timezone: string | null;
  deadline_type: DeadlineType;
  is_verified: boolean;
  is_estimated: boolean;
  estimate_basis: string;
  cycle_group: CycleGroupType;
  cycle?: "previous" | "target";
  source_title?: string;
  confidence?: number | null;
  submission_status: SubmissionStatus;
  confirmation_notes: string;
  reminders_enabled: boolean;
  ist_datetime: string | null;
  days_left: number;
  is_overdue: boolean;
  active_reminder_days: number[];
}

export interface CollegeItem {
  id: string;
  student_id: string;
  canonical_name: string;
  short_name: string;
  country: string;
  official_domain: string;
  program: string;
  category: CollegeCategory;
  round: string;
  deadline_date: string | null;
  application_status: string;
  portfolio_status: string;
  recommendations_status: string;
  school_report_status: string;
  test_scores_status: string;
  requires_fafsa: boolean;
  requires_css: boolean;
  fafsa_status: string;
  css_status: string;
  portal_last_checked: string | null;
  decision: string;
  cost: number | null;
  merit: number | null;
  need_grant: number | null;
  credit_policy: string;
  credential_evaluation: string;
  notes: string;
  sort_order: number;
  net_price: number | null;
  net_price_display: string;
  within_target: boolean | null;
  show_fafsa: boolean;
  show_css: boolean;
}

export interface GradeItem {
  id: string;
  student_id: string;
  subject: string;
  board: string;
  level: string;
  earlier_result: GradeValue;
  predicted: GradeValue;
  mock: GradeValue;
  final: GradeValue;
  notes: string;
  sort_order: number;
  change_vs_predicted: number | null;
}

export interface WeeklyReviewItem {
  id: string;
  student_id: string;
  week_label: string;
  week_start_date: string;
  deadlines_checked: string;
  portfolio_vs_gate: string;
  essays: string;
  school_report_recs: string;
  aid_documents: string;
  portals: string;
  studies_wellbeing: string;
  decision: string;
  next_action_owner: string;
}

export interface TrackerStats {
  tracker: string;
  total: number;
  done: number;
  in_progress: number;
  not_started: number;
  blocked: number;
  overdue: number;
  due_in_14_days: number;
  percent_done: number;
}

export interface CollegeOutcomeSummary {
  total: number;
  accepted: number;
  rejected: number;
  waitlisted: number;
  deferred: number;
  pending: number;
  within_target_count: number;
  awaiting_offer_count: number;
}

export interface DashboardData {
  trackers: TrackerStats[];
  college_outcomes: CollegeOutcomeSummary;
}

export interface UniversityCandidate {
  canonical_name: string;
  short_name: string;
  country: string;
  official_domain: string;
}

export interface ResolveUniversityResponse {
  query: string;
  requires_confirmation: boolean;
  exact_match: boolean;
  candidates: UniversityCandidate[];
}

export interface AIResearchFact {
  id: string;
  run_id: string;
  college_id: string | null;
  category: string;
  field_key: string;
  proposed_value: string;
  source_url: string;
  last_checked_at: string;
  verification_status: "Verified" | "Not verified";
  approval_status: "Pending" | "Approved" | "Rejected";
  applied_at: string | null;
}

export interface AIResearchRun {
  id: string;
  student_id: string;
  college_id: string | null;
  provider: string;
  model: string;
  status: string;
  created_at: string;
  cached: boolean;
  facts: AIResearchFact[];
}

export interface ReminderItem {
  id: string;
  student_id: string;
  deadline_id: string;
  threshold_days: number;
  message: string;
  is_read: boolean;
  created_at: string;
}

export interface ExcelPreviewResponse {
  errors: string[];
  duplicates: string[];
  counts: Record<string, number>;
  year_one_net_price_target: number | null;
  can_commit: boolean;
}

export interface ExcelCommitResponse {
  inserted: number;
  updated: number;
  skipped: number;
}

export interface StudentFileItem {
  id: string;
  student_id: string;
  uploaded_by_user_id: string;
  filename: string;
  content_type: string;
  size_bytes: number;
  storage_backend: string;
  category: string;
  created_at: string;
}

export type SearchSectionName =
  | "overview"
  | "eligibility"
  | "requirements"
  | "deadlines"
  | "cost"
  | "scholarships"
  | "financial_aid"
  | "how_to_apply";

export interface SearchReportItem {
  label: string;
  value: string;
  status?: "Official" | "Expected" | "Unofficial" | "Not found";
  source_url: string;
  source_title?: string;
  official_page_to_check: string;
  academic_year: string;
  last_checked_at: string;
  verification_status: "Verified" | "Not verified";
  cycle?: "previous" | "target";
  confidence?: number | null;
  due_date: string | null;
  official_date: string | null;
  expected_date: string | null;
  source_tag: string;
  due_time: string | null;
  source_timezone: string | null;
  ist_datetime: string | null;
  is_estimated: boolean;
  estimate_basis: string;
  cycle_group: CycleGroupType;
  currency: string | null;
  amount_original: number | null;
  amount_inr: number | null;
  exchange_rate_info: string | null;
  international_allowed: string | null;
}

export interface SearchSectionResponse {
  section: SearchSectionName;
  provider: string;
  model: string;
  cached: boolean;
  items: SearchReportItem[];
  summary_note: string;
}

export interface SearchAllResponse {
  provider: string;
  model: string;
  sections: Record<SearchSectionName, SearchSectionResponse>;
}

export interface AddToTrackerPreviewItem {
  kind: "college" | "milestone" | "deadline" | "task";
  title: string;
  detail: string;
  is_duplicate: boolean;
}

export interface AddToTrackerResponse {
  preview_only: boolean;
  items: AddToTrackerPreviewItem[];
  created_college: boolean;
  created_milestones: number;
  created_deadlines: number;
  created_tasks: number;
  skipped_duplicates: number;
}

export interface AICallLogItem {
  id: string;
  provider: string;
  model: string;
  college_name: string;
  section: string;
  status: string;
  tokens_used: number | null;
  sources: string[];
  created_at: string;
}
