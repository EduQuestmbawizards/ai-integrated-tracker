# University Application Tracker

A full-stack, multi-role University Application Tracker with grounded AI research, time-zone-aware deadlines, net-price affordability tracking, and formula-preserving Excel import/export.

## Stack
- **Frontend**: `frontend/` — Next.js App Router, TypeScript (`strict`), Tailwind CSS (strict 3-color palette: `#FFFFFF`, `#C9A227`, `#000000`).
- **Backend**: `backend/` — Python 3.11+, FastAPI, Pydantic v2, SQLAlchemy 2.0, Alembic, `openpyxl`.
- **Database**: SQLite locally (`sqlite:///./tracker.db`), PostgreSQL in production (`DATABASE_URL`).
- **AI**: Backend-only keys. OpenAI Responses API + `web_search` (default) or Gemini + `google_search` grounding via `AI_PROVIDER=openai|gemini`.

## Local Development

### 1. Backend
```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
cp ../.env.example .env
# Edit backend/.env with AUTH_SECRET and OPENAI_API_KEY / GEMINI_API_KEY
alembic upgrade head
uvicorn app.main:app --reload --port 8000
```

### 2. Frontend
```bash
cd frontend
npm install
npm run dev
```
Open `http://localhost:3000`. Next.js proxies `/api/*` to `BACKEND_URL` (`http://localhost:8000`) via `next.config.ts` rewrites so `httpOnly` auth cookies work seamlessly.

### 3. Docker Compose
```bash
docker compose up --build
```

## Testing & Quality Checks
- **Backend**:
  ```bash
  cd backend
  pytest -v
  ruff check app tests
  mypy app
  ```
- **Frontend**:
  ```bash
  cd frontend
  npm run typecheck
  npm test
  npm run build
  ```

## Deployment Guide (Vercel + Render / Railway)

### 1. Backend on Render or Railway (with Supabase Postgres & Storage)
1. In **Supabase**:
   - Run [supabase/schema.sql](supabase/schema.sql) in the **Supabase SQL Editor** (this creates all 14 tables and the private `tracker-files` Storage bucket).
   - Copy your Supabase SQL connection string (`Settings -> Database -> Connection string`, e.g., `postgresql://postgres.[ref]:[password]@aws-0-...pooler.supabase.com:6543/postgres?sslmode=require`).
   - Copy `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY` (`Settings -> API`).
2. Deploy `backend/` as a Web Service using `backend/Dockerfile` (or start command `alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port $PORT`).
3. Set environment variables on Render/Railway:
   - `DATABASE_URL` = your Supabase PostgreSQL connection string
   - `SUPABASE_URL` = your Supabase project URL
   - `SUPABASE_SERVICE_ROLE_KEY` = your Supabase service role key
   - `SUPABASE_STORAGE_BUCKET` = `tracker-files`
   - `AUTH_SECRET` = strong random 32+ char secret
   - `COOKIE_SECURE` = `true`
   - `CORS_ORIGINS` = `https://your-app.vercel.app`
   - `AI_PROVIDER` = `openai` (or `gemini`)
   - `OPENAI_API_KEY` / `OPENAI_MODEL` (or `GEMINI_API_KEY` / `GEMINI_MODEL`)

### 2. Frontend on Vercel
1. Import the repository into Vercel with Root Directory set to `frontend`.
2. Set `BACKEND_URL` = `https://your-backend.onrender.com` (or Railway URL).
3. Deploy. All `/api/*` calls from the browser stay first-party on Vercel and are proxied to your backend, preserving `httpOnly` session and CSRF cookies.
