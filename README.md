# CS Event Explorer — HLTV Demo Ingestion Pipeline

Demo ingestion pipeline that discovers, downloads, parses, and stores Counter-Strike match data from HLTV into a structured analytics database. Part of a larger CS2/CSGO analytics platform designed for 200k+ matches at scale.

**Principle:** Parse once, store forever — raw demo files are not kept; only structured data is persisted.

## What This Pipeline Does

1. **Discover** matches via HLTV API/scraper
2. **Download** demo archives from `https://www.hltv.org/download/demo/{match_id}` (.rar)
3. **Extract** .rar to obtain the raw .dem file
4. **Parse** .dem with version-specific parsers (awpy 2.x for CS2, awpy 1.x for CSGO)
5. **Insert** parsed data into PostgreSQL (metadata) and ClickHouse (events/stats)
6. **Clean up** — delete .rar and .dem after successful ingestion
7. **Track state** — skip already-processed matches; reruns are safe

## Tech Stack

- **Language:** Python
- **HLTV:** Unofficial API or scraper (e.g. `hltv-api`, or requests + BeautifulSoup)
- **RAR extraction:** `patool` or `rarfile`, or unrar CLI
- **Demo parsing:** awpy 2.x (CS2), awpy 1.x (CSGO in separate venv/subprocess)
- **Databases:** PostgreSQL (metadata), ClickHouse (events and high-volume stats)

## Project Layout

```
migrations/
  postgres/     # PostgreSQL DDL
  clickhouse/   # ClickHouse DDL
src/
  cs_event_explorer/
    ...
docs/
  PLAN.md       # Implementation plan and phases
```

## Setup

1. Create a virtual environment and install dependencies:
   ```bash
   python -m venv .venv
   .venv\Scripts\activate   # Windows
   pip install -r requirements.txt
   ```
2. For CSGO parsing, use a separate venv with `awpy==1.3.1` (see PLAN.md).
3. Run PostgreSQL and ClickHouse migrations, then configure environment variables for DB URLs.

## Usage

### Phase 2: Discover and download demos

From the project root (with `PYTHONPATH=src` or install the package):

```bash
# Dry run: discover demo IDs for an event, log everything, no download
python -m cs_event_explorer discover --event-id 2713 --dry-run -v

# Download at most 2 demos (for verification)
python -m cs_event_explorer discover --event-id 2713 --limit 2
```

**Logging:** Use `-v` for DEBUG. You’ll see: event page fetch, demo IDs found, processed_demos check (or “PostgreSQL not configured”), then for each download: URL, status, final URL, path and size.

**If HLTV returns 403:** The project uses **curl_cffi** to impersonate Chrome’s TLS fingerprint (JA3), which usually gets past Cloudflare without a cookie. Install deps with `pip install -r requirements.txt` (includes `curl_cffi`). On first run you should see: `Using curl_cffi (Chrome TLS impersonation) for HLTV requests`. If you still get 403, set `HLTV_COOKIE` in `.env` to the full Cookie header from DevTools (same as below). Postman/Insomnia will still 403 because they don’t use Chrome’s TLS fingerprint.

- Idempotent: already-processed demos are skipped when `POSTGRES_URL` is set and migrations are applied.

## License

MIT
