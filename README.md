# Omnichannel AI Service Desk

Demo service desk for a supermarket, built with FastAPI, SQLite, NumPy RAG, and a Vietnamese web chat UI.

## Architecture

- **Stage 1 (`STAGE_1_RULE_EMBED`)** performs deterministic rules and semantic intent classification.
- **Stage 2 (`STAGE_2_LLM_GEMINI`)** analyzes complex or ambiguous queries with Gemini when `GEMINI_API_KEY` is configured.
- **Default mode: `hybrid_fallback`** runs locally without an API key or internet connection. It uses deterministic query analysis and NumPy embeddings.
- When `GEMINI_API_KEY` is set, analysis, SQL-answer phrasing, and RAG response synthesis try `GEMINI_PRIMARY_MODEL` followed by `GEMINI_FALLBACK_MODELS`. SQL answers are grounded in customer-scoped query results; missing keys, provider errors, or rejected output preserve the original SQL draft.
- **SQL** serves order, shipment, ticket, and product facts. Customer-owned data is always scoped to the authenticated `customer_id`.
- **RAG** retrieves public and customer-authorized private knowledge chunks from SQLite; embeddings use the local NumPy fallback unless a supported model is already available.
- The web client is served by FastAPI at `/`; CSS and JavaScript are served from `/static/`.

## Windows PowerShell setup

```powershell
Set-Location D:\omnichannel-ai-service-desk
py -m venv .venv
.\.venv\Scripts\Activate.ps1
$env:PYTHONUTF8 = "1"
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
uvicorn backend.main:app --reload
```

Open <http://127.0.0.1:8000/>. The database is created on first startup if it does not exist. Use the **Reset Database** button to restore the sample data.

If PowerShell blocks environment activation, run `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` in that terminal, then activate the virtual environment again.

## Desktop pipeline console

The optional Tkinter desktop client calls the FastAPI app in-process through `TestClient`; a separate Uvicorn server is not required:

```powershell
python tk_app.py
```

It displays the chat response, Gemini escalation metadata, pipeline steps, SQL queries, and retrieved RAG sources.

## SQLite database manager

Run the desktop database manager from the project root:

```powershell
python db_manager_app.py
```

It reads the configured SQLite database, supports browsing/editing its tables, and can create customers and orders with related address, item, payment, and shipment records. Use **Reset DB mặc định** to restore the seed data.

## Configuration

`.env.example` documents the supported settings. `.env` is ignored by Git; leave `GEMINI_API_KEY` empty for offline demos. Gemini defaults to `gemini-3.5-flash-lite`, then falls back to `gemini-3.1-flash-lite` and `gemini-2.5-flash-lite`; each request has a 15-second timeout by default. `APP_ENV` defaults to `development`. Keep credentials only in your local `.env` and never commit them.

## API endpoints

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET` | `/` | Web chat and pipeline monitor |
| `GET` | `/static/styles.css` | Frontend styles |
| `GET` | `/static/app.js` | Frontend health indicator |
| `GET` | `/api/health` | Service and database availability |
| `GET` | `/api/customers` | Demo customer accounts and membership tiers |
| `POST` | `/api/chat` | Send a chat message |
| `GET` | `/api/logs` | Recent audit logs and support tickets |
| `POST` | `/api/reset-db` | Reset and reseed the demo database |

Example chat request:

```json
{
  "customer_id": "KH001",
  "channel": "Web",
  "message": "Đơn của tôi đang giao ở đâu?"
}
```

## Verification

Run the end-to-end pipeline trace checks and 15-case acceptance checks from the project root:

```powershell
python scripts/verify_pipeline_trace.py
python scripts/run_15_check.py
```

Expected summaries are `TRACE SUMMARY: 8/8 PASSED` and `SUMMARY: 15/15 PASSED`; the 15-case script resets the database at the end.

Run lint and compile checks:

```powershell
ruff check .
python -m py_compile backend\main.py backend\router.py backend\llm_service.py backend\rag_engine.py
```
