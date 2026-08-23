# LeadFlow AI 🚀

**AI-Powered Lead Generation for Freelancers**

Every morning, LeadFlow AI automatically:
- 🔍 Scrapes FinSMEs for newly funded startups
- 🌍 Scrapes Remote.co for companies actively hiring remote AI/ML roles
- 🧠 Extracts structured data using AI (Gemini)
- 👤 Enriches leads with founder/CTO contacts
- 🤖 Detects specific AI/ML opportunities
- 📂 Matches your portfolio projects
- ✉️ Generates personalized outreach emails
- 📊 Saves everything to SQLite + Google Sheets

## Quick Start

### 1. Install Dependencies

```bash
pip install -r requirements.txt
playwright install chromium
```

### 2. Configure Environment

```bash
cp .env.example .env
# Edit .env with your API keys
```

**Required:**
- `GEMINI_API_KEY` — Get from [Google AI Studio](https://aistudio.google.com/apikey)

**Optional (but recommended):**
- `GEMINI_MODEL` — Defaults to `gemini-flash-latest` (a stable alias for the newest flash model; `gemini-2.5-flash` is deprecated for new users and returns 404)
- `GEMINI_RATE_LIMIT_PER_MINUTE` — Free-tier flash models allow ~5 req/min; the pipeline throttles itself to 4 by default to avoid 429 quota errors. Raise it if your tier allows more.
- `HUNTER_API_KEY` — For contact enrichment ([Hunter.io](https://hunter.io))
- `GOOGLE_SHEET_ID` — For Google Sheets sync
- `PROXY_URL` — Optional HTTP(S) proxy for scraping. **Required to reach
  remote.co from networks whose IP is geo-blocked by its CDN (Akamai) — e.g.
  many Nigerian egress IPs can't connect to it at all.** Point it at any US/EU
  HTTP proxy or VPN endpoint (e.g. `http://user:pass@proxy.example.com:8080`).

> **LLM robustness:** every Gemini call goes through a shared helper with a global rate
> limiter and a model fallback chain. If the primary model returns 404 (deprecated),
> 429 (quota), or 503 (high demand), it automatically retries on the next model in the
> fallback list.

### 3. Customize Your Portfolio

Edit `portfolio.yaml` with your actual projects, skills, and contact info.

### 4. Run the Pipeline

```bash
python morning_pipeline.py
```

Options:
```bash
python morning_pipeline.py                       # FinSMEs only (default)
python morning_pipeline.py --source remoteok     # RemoteOK job board
python morning_pipeline.py --source all          # Every registered source
python morning_pipeline.py --source all --query "AI engineer"
                                                 # Keyword feed across all sources
python morning_pipeline.py --source techcrunch --query fintech
                                                 # Funding news filtered by topic
python morning_pipeline.py --pages 5             # Scrape more FinSMEs pages
python morning_pipeline.py --skip-scrape         # Resume processing leads not yet drafted
```

### Multi-source leads & keyword feeds

The pipeline pulls from a pluggable registry of lead sources (`leadflow/sources.py`), split into two kinds:

- **`funding`** — startup/funding news (FinSMEs, TechCrunch, EU-Startups, Tech.eu, VentureBeat, Sifted)
- **`hiring`** — companies actively hiring AI/ML roles (RemoteOK, Remotive, HN "Who is Hiring?", Working Nomads, Remote.co)

Every source is a `--source` value (or `all`). The `--query` flag is a keyword
feed: `--query "AI engineer"` keeps only items matching all those words, so one
command collects matching leads from every source. Job-board leads get outreach
emails that reference the exact role they're hiring for.

Feed sources (RemoteOK/Remotive/HN/RSS…) use public JSON/RSS endpoints and need
no browser, VPN, or Cloudflare workaround — they work even from networks where
CDNs geo-block the egress IP. Remote.co is the exception (Akamai blocks many
Nigerian IPs): use `remote_co_offline.py` with a US/EU VPN for live data, or the
saved-snapshot path below.

Remote.co keywords/caps are configurable via `REMOTE_CO_KEYWORDS`,
`REMOTE_CO_PAGES`, `REMOTE_CO_MAX_LEADS`, `REMOTE_CO_ONLY_WORLDWIDE`; feed caps
via `FEED_MAX_ITEMS_PER_SOURCE` and `RSS_MAX_ITEMS_PER_SOURCE` (see `.env.example`).
Adding a new source = one registry entry in `leadflow/sources.py` + one fetch
function in `leadflow/feeds.py`.

**How the Remote.co scraper works** (verified against real site snapshots):

- Searches `remote.co/remote-jobs/search?searchkeyword=<kw>&remoteoptions=100%25+Remote+Work`
- Parses each results page via the site's stable per-job ids
  (`a#job-name-<uuid>` + `h3#company-name-<uuid>`), so it survives theme changes
- Reads the job detail page's embedded JSON (title, summary, salary, benefits,
  ATS) — the company name is paywalled there, but the listing exposes it and it
  is carried into the extracted text automatically
- `REMOTE_CO_ONLY_WORLDWIDE=true` drops postings locked to US states / "US
  National" and keeps worldwide + multi-country postings (e.g. roles open to
  Nigeria)

To test the parsers offline against a saved page:

```bash
python -m leadflow.remote_co remote_co_test.html remote_co_job.html
```

`--skip-scrape` picks up any lead that hasn't reached a terminal status (`drafted`/
`sent`/`replied`/`closed`) and resumes each one from its current stage — so if a
step failed part-way, the next run finishes the job without redoing completed work.

### 5. View the Dashboard

```bash
uvicorn api.main:app --reload
```

Visit `http://localhost:8000` to see your leads.

Dashboard features:
- **Source filter pills** — filter by any lead source (FinSMEs, RemoteOK, Remotive, HN, TechCrunch, …)
- **Status filter pills** — click any pipeline status to filter the table
- **Search** — instant client-side search across companies/industries
- **Sortable columns** — click any table header to sort (numeric-aware)
- **CSV export** — downloads the current (filtered) view as CSV
- **Lead detail** — update a lead's status (auto-sets `outreach_status` + a 3-day follow-up when marked `sent`), copy the outreach email, and view the full AI analysis (opportunity, suggested solution, matched projects, talking points)

## Project Structure

```
AI-LEAD-GEN/
├── leadflow/
│   ├── config.py       # Settings & env vars
│   ├── models.py       # Database models & schemas
│   ├── database.py     # SQLite operations
│   ├── sources.py      # Lead source registry + dispatcher
│   ├── feeds.py        # JSON/RSS feed scrapers (RemoteOK, Remotive, HN, RSS…)
│   ├── scraper.py      # FinSMEs Playwright scraper
│   ├── remote_co.py    # Remote.co Playwright scraper
│   ├── extractor.py    # LLM data extraction
│   ├── enricher.py     # Contact enrichment
│   ├── analyzer.py     # AI opportunity detection
│   ├── matcher.py      # Portfolio matching
│   ├── outreach.py     # Email generation
│   ├── sheets.py       # Google Sheets sync
│   └── utils.py        # Shared utilities
├── api/
│   ├── main.py         # FastAPI dashboard
│   ├── templates/      # HTML templates
│   └── static/         # CSS/JS
├── portfolio.yaml      # Your projects & skills
├── morning_pipeline.py # Main daily script
└── requirements.txt
```

## Tech Stack

- **Python 3.11+**
- **Playwright** — Browser automation for scraping
- **Google Gemini** — LLM-powered extraction & analysis
- **FastAPI** — Web dashboard & API
- **SQLite** — Local database
- **Hunter.io** — Contact enrichment (optional)
- **Google Sheets** — CRM tracking (optional)
- **Rich** — Beautiful CLI output

## License

MIT
