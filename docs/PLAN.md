# University Application Tracker — Architecture & Plan (Updated)

## 1. System Architecture
- **Monorepo**:
  - `frontend/`: Next.js (App Router, TypeScript `strict: true`, Tailwind CSS). Proxies `/api/*` through `next.config.ts` rewrites to the FastAPI backend so `httpOnly` auth cookies work seamlessly across Vercel + Render/Railway.
  - `backend/`: Python 3.11+ FastAPI, Pydantic v2, SQLAlchemy 2.0, Alembic, `openpyxl`, `openai`, `google-genai`, `httpx`.
  - **DB**: SQLite (`sqlite:///./tracker.db`) locally; PostgreSQL (`postgresql+psycopg://...`) in production via `DATABASE_URL`.
  - **AI**: Backend-only keys. Provider adapter (`AI_PROVIDER=openai|gemini`) using OpenAI Responses API (`web_search`) and Gemini (`google_search` grounding).

## 2. Database Schema & Business Rules
1. **`users`**: `id`, `email` (unique), `password_hash`, `full_name`, `role` (`Student | Parent | Counselor | Admin` — `Admin` cannot be chosen at registration), `is_active`, `created_at`.
2. **`student_profiles`**: `id`, `owner_user_id`, `full_name`, `target_country`, `target_course`, `degree_level`, `intake`, `curriculum`, `grades_summary`, `test_scores` (JSON), `english_score` (JSON), `citizenship`, `budget_amount`, `budget_currency`, `year_one_net_price_target` (separate affordability target field), `aid_needed` (bool), `custom_owner_codes` (JSON `[{code, label}]`), `created_at`, `updated_at`.
3. **`student_access`**: `id`, `student_id`, `user_id` (nullable until accepted), `invited_email`, `role` (`Student | Parent | Counselor | Admin`), `owner_code`, `token_hash` (SHA-256 of raw token; never stored raw), `expires_at`, `used_at`, `status` (`Pending | Active | Revoked`), `created_at`.
4. **`milestones`**: `id`, `student_id`, `code`, `name`, `phase`, `is_gate`, `target_date`, `pass_criteria`, `owner_code`, `status`, `actual_date`, `notes`, `sort_order`.
5. **`tasks`**: `id`, `student_id`, `number`, `title`, `sub_tasks` (JSON), `owner_code`, `start_date`, `due_date`, `dependencies`, `effort_hours`, `status`, `percent_complete`, `notes`, `sort_order`.
6. **`colleges`**: `id`, `student_id`, `canonical_name`, `short_name`, `country`, `official_domain`, `program`, `category`, `round`, `deadline_date`, `application_status`, `portfolio_status`, `recommendations_status`, `school_report_status`, `test_scores_status`, `requires_fafsa` (bool), `requires_css` (bool), `fafsa_status`, `css_status`, `portal_last_checked`, `decision`, `cost`, `merit`, `need_grant`, `credit_policy`, `credential_evaluation`, `notes`, `sort_order`.
   - **Net price**: Computed as `cost - (merit or 0) - (need_grant or 0)` only when `(merit or 0) > 0` or `(need_grant or 0) > 0`; otherwise `"Awaiting offer"`.
   - **Within target**: Computed dynamically (`net_price <= year_one_net_price_target` when net price is numeric; `null` / `"Awaiting offer"` otherwise). Never stored in DB, never compares sticker cost to target.
   - **FAFSA / CSS visibility**: Depends on `colleges.requires_fafsa` / `colleges.requires_css` AND student citizenship/eligibility (e.g., US citizen/eligible non-citizen for FAFSA; aid-seeking for CSS), not solely `country == USA`.
7. **`deadlines`**: `id`, `student_id`, `college_id`, `school_name`, `item`, `due_date`, `due_time` (nullable), `source_timezone` (nullable IANA TZ), `deadline_type` (`Official | Internal target`), `is_verified` (bool, handles `[V]` entries), `submission_status`, `confirmation_notes`, `reminders_enabled`.
   - Never invents a time. Converts to IST (`Asia/Kolkata`, DST-aware via `zoneinfo`) only when both `due_time` and `source_timezone` are known.
8. **`grades`**: `id`, `student_id`, `subject`, `board`, `level`, `earlier_result`, `predicted`, `mock`, `final`, `notes`, `sort_order`.
   - Scale: `A*, A, B, C, D, E, U`.
   - `change_vs_predicted`: Compares `predicted` with `final` only; `null`/blank until both exist. Positive means improved (`final_rank - predicted_rank`).
9. **`weekly_reviews`**: `id`, `student_id`, `week_label`, `week_start_date`, `deadlines_checked`, `portfolio_vs_gate`, `essays`, `school_report_recs`, `aid_documents`, `portals`, `studies_wellbeing`, `decision`, `next_action_owner`.
10. **`ai_research_runs` & `ai_research_facts`**:
    - Marked `"Verified"` ONLY if the URL is in the provider's citations, belongs to the confirmed official domain, and the fetched page content supports the extracted value (with SSRF protection blocking private/loopback/link-local IPs and unsafe redirects). Otherwise `"Not verified"`.
11. **`ai_cache`**: Cache key includes `(provider, model, schema_version, college, program, degree, intake, applicant_type)`. Supports manual `refresh=true`.
12. **`notifications`**: 30, 14, 7, 2-day reminders.

## 3. Role & Access Matrix (from `student_access` per student)
- **Student**: Full read/write on own profile, all tracker modules, AI research/approval, Excel import/export, member invites & revocation.
- **Admin**: Same as Student for assigned students (cannot be self-selected at `/register`).
- **Counselor**: Read all; create/edit milestones, tasks, deadlines, colleges, grades, weekly reviews; run AI research; export Excel. Cannot delete student profile or revoke owner access.
- **Parent**: Read all; edit tasks, deadlines, weekly reviews, and notes; export Excel. Cannot approve AI overwrites, import Excel, or manage invites.

## 4. Security Controls
- Hashed (`SHA-256`), expiring (72h), single-use invite tokens bound to `invited_email`.
- CSRF protection via double-submit cookie (`csrf_token`) + `X-CSRF-Token` header on all state-changing routes.
- Login rate limiting (per IP + email sliding window).
- SSRF protection on URL verification (DNS resolution check rejecting private, loopback, link-local, multicast, and reserved IPs; restricted schemes `http`/`https`; safe redirect validation).
- Formula-injection sanitization (`=`, `+`, `-`, `@`, `\t`, `\r` prefix escaping) on Excel import/export.
