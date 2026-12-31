# LeadsPilotAI — Project Notes for Claude

## What This Is
Multi-tenant AI sales chatbot SaaS. Clients get a `<script>` tag that embeds a branded chatbot on their site. Current clients: Virtour Media, LeadsPilotAI (own site).

## Business Model & Onboarding
- **No Stripe/self-serve signup** — intentional. Onboarding is manual and controlled. New clients are added via the `/api/onboard` endpoint (API key protected).
- **Demo**: The LeadsPilotAI chatbot is live on the marketing site so prospects can try it themselves.
- **Contact page trick**: The contact page tells visitors the best way to reach them is through the chatbot, and automatically opens the chatbot widget when you land on it. Clever lead capture.

## Repos
- `product/` — this repo (backend Flask API + React frontend widget)
- `leadspilotai-site/` — Next.js marketing/admin site, serves `public/chatbot.js` and `public/client-configs/{slug}.json`

## Stack
- **Backend**: Python/Flask, LangChain, OpenAI (GPT + embeddings), FAISS, MongoDB Atlas
- **Frontend widget**: React, bundled with Parcel via `npm run build:widget` in `frontend/`
- **Auth**: JWT for admin dashboard, API key for onboarding endpoint
- **Hosting**: Railway (backend API at `https://leadspilotai-backend-production.up.railway.app`)

## Key Commands
- Rebuild widget after frontend changes: `cd frontend && npm run build:widget`
  - Outputs to `../../leadspilotai-site/public/chatbot.js`
  - Must push `leadspilotai-site` repo after rebuilding for changes to go live
- Run backend locally: activate `.venv` then `python backend/app.py`

## Architecture Notes
- Each client has a slug (e.g. `virtour`, `leadspilotai`)
- Client config JSON lives at `leadspilotai.com/client-configs/{slug}.json`
- FAISS vectorstores committed to git at `backend/vectorstores/{slug}_vectorstore/`
- Custom training data stored in MongoDB `custom_training` collection
- Visitor sessions live in the MongoDB `chat_sessions` collection via `session_store.py`; they expire 24 hours after the last message
- `/api/chat` and calendar booking are rate limited per visitor (`rate_limit.py`; `CHAT_RATE_LIMIT`, `BOOKING_RATE_LIMIT`)
- Chat model is set in `core.py` (`OPENAI_CHAT_MODEL` overrides it). OpenAI switches off gpt-4o-mini, gpt-4o and gpt-4.1 on 2027-01-14
- All shared DB/LLM objects should come from `core.py` (some modules still create their own MongoClient — technical debt)

## Tests
See `tests/README.md`. Run them before pushing; they never touch live services. `tests/compare_models.py --run` makes paid AI calls.

## Rebuild & Deploy Flow
1. Edit frontend → `npm run build:widget` → push `leadspilotai-site`
2. Edit backend → push `product` → deploy the backend on Railway

---

## Pending Upgrades (prioritized)

### High Priority
- [x] **Migrate backend to Railway** — Done. Backend runs on Railway; Render is retired.
- [x] **Fix in-memory session state** — Done. Sessions are stored in MongoDB (`session_store.py`).
- [x] **Consolidate MongoClient instances** — Done. All modules now import collections from `core.py`. `mongo_db.py` is a dead file (nothing imports it) and can be deleted.
- [x] **Add rate limiting to `/api/chat`** — Done with Flask-Limiter (`rate_limit.py`).

### Medium Priority
- [ ] **Switch LLM to Claude** — User prefers Claude. Keep OpenAI for embeddings only (FAISS already built with them). Compare models first with `tests/compare_models.py`.
- [x] **Invalidate priority vectorstore cache on training data changes** — Done. Rebuilt whenever the answers change, in every worker.
- [x] **Input length validation on `/api/chat`** — Done (2000 characters).

### Low Priority
- [ ] **Replace `datetime.utcnow()`** — Deprecated in Python 3.12+. Use `datetime.now(timezone.utc)` throughout.
- [ ] **Environment variable for API base URL in frontend** — `API_BASE_URL` is hardcoded in `frontend/src/App.js`. Use `process.env.REACT_APP_API_URL`.
- [ ] **Re-embed vectorstores for new clients** — `clean_and_embed.py` still has hardcoded Virtour URLs. Make it fully driven by `COMPANY_SLUG` env var and a client config file so new clients can be embedded without editing code.

---

## Admin Portal — Missing Features

### High Priority
- [x] **Clyde cache invalidation on training save** — Done, see above.
- [x] **Embed code snippet in admin portal** — Done. Bottom of admin dashboard shows their ready-to-copy `<script>` tag with a copy button. Pulled from JWT via verify-token endpoint.
- [ ] **New client onboarding checklist** — After setup, clients land on the dashboard with no guidance. Add a simple checklist: connect calendar → add training data → copy embed code → go live. Dramatically reduces confusion.

### Medium Priority
- [ ] **Password reset flow** — No way for clients to reset a forgotten password. The invite token system in `onboard.py` already does most of the work — reuse it for a forgot password email flow.
- [ ] **Conversion rate metric on analytics** — Analytics shows conversations and leads separately but not the ratio. Conversations → leads % is the single most important number for demonstrating bot value to clients. Add it to the stats row.
