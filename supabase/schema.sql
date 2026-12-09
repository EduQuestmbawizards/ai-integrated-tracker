-- University Application Tracker — Supabase SQL Schema (Isolated Schema: unitracker)
-- Safe to run alongside other projects in the same Supabase database:
-- All tables live inside the `unitracker` schema and never touch `public`.

CREATE SCHEMA IF NOT EXISTS unitracker;
SET search_path TO unitracker, public;

CREATE TABLE IF NOT EXISTS users (
    id VARCHAR(36) PRIMARY KEY,
    email VARCHAR(255) NOT NULL UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    full_name VARCHAR(255) NOT NULL,
    role VARCHAR(32) NOT NULL DEFAULT 'Student',
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS ix_users_email ON users (email);

CREATE TABLE IF NOT EXISTS student_profiles (
    id VARCHAR(36) PRIMARY KEY,
    owner_user_id VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    full_name VARCHAR(255) NOT NULL,
    target_country VARCHAR(128) NOT NULL DEFAULT 'USA',
    target_course VARCHAR(255) NOT NULL DEFAULT '',
    degree_level VARCHAR(64) NOT NULL DEFAULT 'Undergraduate',
    intake VARCHAR(64) NOT NULL DEFAULT 'Fall 2027',
    curriculum VARCHAR(128) NOT NULL DEFAULT 'A-Levels',
    grades_summary TEXT NOT NULL DEFAULT '',
    test_scores JSONB NOT NULL DEFAULT '{}'::jsonb,
    english_score JSONB NOT NULL DEFAULT '{}'::jsonb,
    citizenship VARCHAR(128) NOT NULL DEFAULT '',
    budget_amount DOUBLE PRECISION,
    budget_currency VARCHAR(16) NOT NULL DEFAULT 'USD',
    year_one_net_price_target DOUBLE PRECISION,
    aid_needed BOOLEAN NOT NULL DEFAULT FALSE,
    custom_owner_codes JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS ix_student_profiles_owner_user_id ON student_profiles (owner_user_id);

CREATE TABLE IF NOT EXISTS student_access (
    id VARCHAR(36) PRIMARY KEY,
    student_id VARCHAR(36) NOT NULL REFERENCES student_profiles(id) ON DELETE CASCADE,
    user_id VARCHAR(36) REFERENCES users(id) ON DELETE SET NULL,
    invited_email VARCHAR(255) NOT NULL,
    role VARCHAR(32) NOT NULL,
    owner_code VARCHAR(16) NOT NULL DEFAULT 'S',
    token_hash VARCHAR(64),
    expires_at TIMESTAMPTZ,
    used_at TIMESTAMPTZ,
    status VARCHAR(32) NOT NULL DEFAULT 'Pending',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_student_access_email UNIQUE (student_id, invited_email)
);
CREATE INDEX IF NOT EXISTS ix_student_access_student_id ON student_access (student_id);
CREATE INDEX IF NOT EXISTS ix_student_access_user_id ON student_access (user_id);
CREATE INDEX IF NOT EXISTS ix_student_access_invited_email ON student_access (invited_email);
CREATE INDEX IF NOT EXISTS ix_student_access_token_hash ON student_access (token_hash);

CREATE TABLE IF NOT EXISTS milestones (
    id VARCHAR(36) PRIMARY KEY,
    student_id VARCHAR(36) NOT NULL REFERENCES student_profiles(id) ON DELETE CASCADE,
    code VARCHAR(32) NOT NULL,
    name VARCHAR(255) NOT NULL,
    phase VARCHAR(128) NOT NULL DEFAULT '',
    is_gate BOOLEAN NOT NULL DEFAULT FALSE,
    target_date DATE,
    pass_criteria TEXT NOT NULL DEFAULT '',
    owner_code VARCHAR(16) NOT NULL DEFAULT 'S',
    status VARCHAR(32) NOT NULL DEFAULT 'Not started',
    actual_date DATE,
    notes TEXT NOT NULL DEFAULT '',
    sort_order INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_milestones_student_id ON milestones (student_id);

CREATE TABLE IF NOT EXISTS tasks (
    id VARCHAR(36) PRIMARY KEY,
    student_id VARCHAR(36) NOT NULL REFERENCES student_profiles(id) ON DELETE CASCADE,
    number VARCHAR(32) NOT NULL,
    title VARCHAR(255) NOT NULL,
    sub_tasks JSONB NOT NULL DEFAULT '[]'::jsonb,
    owner_code VARCHAR(16) NOT NULL DEFAULT 'S',
    start_date DATE,
    due_date DATE,
    official_deadline DATE,
    target_label VARCHAR(64) NOT NULL DEFAULT 'Internal target',
    dependencies VARCHAR(255) NOT NULL DEFAULT '',
    effort_hours DOUBLE PRECISION,
    status VARCHAR(32) NOT NULL DEFAULT 'Not started',
    percent_complete INTEGER NOT NULL DEFAULT 0,
    notes TEXT NOT NULL DEFAULT '',
    sort_order INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_tasks_student_id ON tasks (student_id);

CREATE TABLE IF NOT EXISTS colleges (
    id VARCHAR(36) PRIMARY KEY,
    student_id VARCHAR(36) NOT NULL REFERENCES student_profiles(id) ON DELETE CASCADE,
    canonical_name VARCHAR(255) NOT NULL,
    short_name VARCHAR(64) NOT NULL DEFAULT '',
    country VARCHAR(128) NOT NULL DEFAULT 'USA',
    official_domain VARCHAR(255) NOT NULL DEFAULT '',
    program VARCHAR(255) NOT NULL DEFAULT '',
    category VARCHAR(32) NOT NULL DEFAULT 'Target',
    round VARCHAR(64) NOT NULL DEFAULT 'RD',
    deadline_date DATE,
    application_status VARCHAR(64) NOT NULL DEFAULT 'Not started',
    portfolio_status VARCHAR(64) NOT NULL DEFAULT 'Not started',
    recommendations_status VARCHAR(64) NOT NULL DEFAULT 'Not started',
    school_report_status VARCHAR(64) NOT NULL DEFAULT 'Not started',
    test_scores_status VARCHAR(64) NOT NULL DEFAULT 'Not started',
    requires_fafsa BOOLEAN NOT NULL DEFAULT FALSE,
    requires_css BOOLEAN NOT NULL DEFAULT FALSE,
    fafsa_status VARCHAR(64) NOT NULL DEFAULT 'N/A',
    css_status VARCHAR(64) NOT NULL DEFAULT 'N/A',
    portal_last_checked DATE,
    decision VARCHAR(64) NOT NULL DEFAULT 'Pending',
    cost DOUBLE PRECISION,
    merit DOUBLE PRECISION,
    need_grant DOUBLE PRECISION,
    credit_policy TEXT NOT NULL DEFAULT '',
    credential_evaluation TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    sort_order INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_colleges_student_id ON colleges (student_id);

CREATE TABLE IF NOT EXISTS deadlines (
    id VARCHAR(36) PRIMARY KEY,
    student_id VARCHAR(36) NOT NULL REFERENCES student_profiles(id) ON DELETE CASCADE,
    college_id VARCHAR(36) REFERENCES colleges(id) ON DELETE SET NULL,
    school_name VARCHAR(255) NOT NULL,
    item VARCHAR(255) NOT NULL,
    due_date DATE NOT NULL,
    official_date DATE,
    expected_date DATE,
    source_tag VARCHAR(64) NOT NULL DEFAULT 'Official',
    due_time VARCHAR(16),
    source_timezone VARCHAR(64),
    deadline_type VARCHAR(32) NOT NULL DEFAULT 'Official',
    is_verified BOOLEAN NOT NULL DEFAULT FALSE,
    is_estimated BOOLEAN NOT NULL DEFAULT FALSE,
    estimate_basis TEXT NOT NULL DEFAULT '',
    cycle_group VARCHAR(32) NOT NULL DEFAULT 'current',
    submission_status VARCHAR(32) NOT NULL DEFAULT 'Not yet',
    confirmation_notes TEXT NOT NULL DEFAULT '',
    reminders_enabled BOOLEAN NOT NULL DEFAULT TRUE
);
CREATE INDEX IF NOT EXISTS ix_deadlines_student_id ON deadlines (student_id);
CREATE INDEX IF NOT EXISTS ix_deadlines_college_id ON deadlines (college_id);

CREATE TABLE IF NOT EXISTS grades (
    id VARCHAR(36) PRIMARY KEY,
    student_id VARCHAR(36) NOT NULL REFERENCES student_profiles(id) ON DELETE CASCADE,
    subject VARCHAR(255) NOT NULL,
    board VARCHAR(128) NOT NULL DEFAULT '',
    level VARCHAR(64) NOT NULL DEFAULT 'A-Level',
    earlier_result VARCHAR(8) NOT NULL DEFAULT '',
    predicted VARCHAR(8) NOT NULL DEFAULT '',
    mock VARCHAR(8) NOT NULL DEFAULT '',
    final VARCHAR(8) NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    sort_order INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_grades_student_id ON grades (student_id);

CREATE TABLE IF NOT EXISTS weekly_reviews (
    id VARCHAR(36) PRIMARY KEY,
    student_id VARCHAR(36) NOT NULL REFERENCES student_profiles(id) ON DELETE CASCADE,
    week_label VARCHAR(64) NOT NULL,
    week_start_date DATE NOT NULL,
    deadlines_checked TEXT NOT NULL DEFAULT '',
    portfolio_vs_gate TEXT NOT NULL DEFAULT '',
    essays TEXT NOT NULL DEFAULT '',
    school_report_recs TEXT NOT NULL DEFAULT '',
    aid_documents TEXT NOT NULL DEFAULT '',
    portals TEXT NOT NULL DEFAULT '',
    studies_wellbeing TEXT NOT NULL DEFAULT '',
    decision TEXT NOT NULL DEFAULT '',
    next_action_owner VARCHAR(64) NOT NULL DEFAULT 'S'
);
CREATE INDEX IF NOT EXISTS ix_weekly_reviews_student_id ON weekly_reviews (student_id);

CREATE TABLE IF NOT EXISTS ai_research_runs (
    id VARCHAR(36) PRIMARY KEY,
    student_id VARCHAR(36) NOT NULL REFERENCES student_profiles(id) ON DELETE CASCADE,
    college_id VARCHAR(36) REFERENCES colleges(id) ON DELETE SET NULL,
    provider VARCHAR(32) NOT NULL,
    model VARCHAR(128) NOT NULL,
    query_payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    raw_response JSONB NOT NULL DEFAULT '{}'::jsonb,
    status VARCHAR(32) NOT NULL DEFAULT 'PendingApproval',
    created_by_user_id VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS ix_ai_research_runs_student_id ON ai_research_runs (student_id);
CREATE INDEX IF NOT EXISTS ix_ai_research_runs_college_id ON ai_research_runs (college_id);

CREATE TABLE IF NOT EXISTS ai_research_facts (
    id VARCHAR(36) PRIMARY KEY,
    run_id VARCHAR(36) NOT NULL REFERENCES ai_research_runs(id) ON DELETE CASCADE,
    college_id VARCHAR(36) REFERENCES colleges(id) ON DELETE SET NULL,
    category VARCHAR(64) NOT NULL,
    field_key VARCHAR(128) NOT NULL,
    proposed_value TEXT NOT NULL,
    source_url TEXT NOT NULL DEFAULT '',
    last_checked_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    verification_status VARCHAR(32) NOT NULL DEFAULT 'Not verified',
    approval_status VARCHAR(32) NOT NULL DEFAULT 'Pending',
    applied_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS ix_ai_research_facts_run_id ON ai_research_facts (run_id);

CREATE TABLE IF NOT EXISTS ai_cache (
    id VARCHAR(36) PRIMARY KEY,
    cache_key VARCHAR(128) NOT NULL UNIQUE,
    provider VARCHAR(32) NOT NULL,
    response_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    expires_at TIMESTAMPTZ NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS ix_ai_cache_cache_key ON ai_cache (cache_key);

CREATE TABLE IF NOT EXISTS notifications (
    id VARCHAR(36) PRIMARY KEY,
    student_id VARCHAR(36) NOT NULL REFERENCES student_profiles(id) ON DELETE CASCADE,
    deadline_id VARCHAR(36) NOT NULL REFERENCES deadlines(id) ON DELETE CASCADE,
    threshold_days INTEGER NOT NULL,
    message TEXT NOT NULL,
    is_read BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_notification_deadline_threshold UNIQUE (deadline_id, threshold_days)
);
CREATE INDEX IF NOT EXISTS ix_notifications_student_id ON notifications (student_id);
CREATE INDEX IF NOT EXISTS ix_notifications_deadline_id ON notifications (deadline_id);

CREATE TABLE IF NOT EXISTS student_files (
    id VARCHAR(36) PRIMARY KEY,
    student_id VARCHAR(36) NOT NULL REFERENCES student_profiles(id) ON DELETE CASCADE,
    uploaded_by_user_id VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    filename VARCHAR(255) NOT NULL,
    content_type VARCHAR(128) NOT NULL DEFAULT 'application/octet-stream',
    size_bytes INTEGER NOT NULL DEFAULT 0,
    storage_backend VARCHAR(32) NOT NULL DEFAULT 'supabase',
    storage_path TEXT NOT NULL,
    category VARCHAR(64) NOT NULL DEFAULT 'document',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS ix_student_files_student_id ON student_files (student_id);

-- Create private Supabase Storage bucket for uploaded/exported files
INSERT INTO storage.buckets (id, name, public)
VALUES ('tracker-files', 'tracker-files', false)
ON CONFLICT (id) DO NOTHING;
