# Kuwait Pulse · Rasd project record
Version 0.1 · 28 December 2026 · Asia/Kuwait

## Try it

The private web preview runs entirely in a browser. It includes six manually summarized, source-linked historical items from four publishers. Five match the default keywords. Add “airport” to see the sixth. Start monitoring opens the matching archive. No external search, cloud account, push delivery or unattended collection runs in this hosted build. All entered terms, saved links, preferences and the latest 20 report selections remain in browser storage. Use non-confidential test data only.

Choose Feed, select items and use Export PDF. The report screen offers Default, Corporate, Government and Minimalist themes, custom themes (logo, cover, letterhead in PNG, JPG or PDF, colors, fonts, sizes, header, footer, borders, watermark, page numbers, QR), article ordering and a live page preview with zoom. The preview page images are what the PDF contains. Pages are raster at about 203 dpi with clickable overlays, not selectable embedded fonts. Long text is abbreviated. Themes and uploaded artwork are stored in this browser (IndexedDB). Selections are references, not immutable report copies. Outlet logos and article images appear only when connected to the server, which proxies them (`GET /api/image`). The Feed has Compact, Standard and Full article display sizes. Full article shows the stored text (`GET /api/article`). Fonts in `dist/fonts` are under the OFL; `dist/vendor` holds pdf.js (Apache 2.0), used to read PDF uploads. The statistics reflect matched articles in the current corpus, not internet-wide coverage or inferred sentiment.

## Social media

The monitor searches YouTube (`YOUTUBE_API_KEY`) X (`X_BEARER_TOKEN`) and Instagram (`INSTAGRAM_ACCESS_TOKEN` with `INSTAGRAM_USER_ID`) for each enabled keyword and its aliases. A platform without its keys is skipped. Posts appear only when their own text matches. YouTube looks back 30 days, X 7 days. Limits are in `.env.example`. X bills per post read. Instagram searches hashtags only: public posts from the last 24 hours, at most 30 different hashtags a week, and it needs Meta App Review for Instagram Public Content Access. TikTok and Facebook offer no platform-wide keyword search and are not covered.

## Web search

The monitor searches the web for free through the [GDELT](https://www.gdeltproject.org/) DOC API, one keyword per cycle. GDELT supplies links only. A page is stored when its own date and text are readable and it matches the keyword. It searches English text, so a keyword with only Arabic terms is skipped until it gets an English alias. GDELT limits requests per address and often refuses with HTTP 429, then the next cycle retries. The paid OpenAI search is optional and separate.

## Hourly Google search

A Railway cron service runs `python cron.py` every hour (`0 * * * *`). It asks the backend (`POST /api/agent/run`), whose `agent` worker searches Google through [Serper](https://serper.dev) for each enabled keyword exactly as typed, with Google's Past hour filter and Kuwait as the location. A keyword shared by several entries is searched once. Aliases and the source setting do not change the query.

Each keyword gets up to `SERPER_MAX_PAGES` result pages; the next page is read only while the current one is full and has something new. New pages are read for their headline, date and image. A result is dropped as a duplicate when its address, or its headline or text within a few days, matches a stored article. A returning article that changed substantially is marked Updated, when Google returns it again. Failed searches are retried. `GET /api/agent/log` (access key) lists past runs. Results stay in SQLite until the database is cleared. Google results are only as complete as the search provider returns, and login-walled social posts show Google's snippet only.

## Local pilot

Run from this directory on an isolated Linux workstation with Python 3.12, curl, Tesseract 5, English and Arabic data and the standard tsv config. Use Node 22+ for JS tests. Verify publisher permissions before polling. Never expose this unauthenticated pilot on a network.

```sh
python -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
tesseract --list-langs
python test.py
node test.cjs
python backend.py once
uvicorn backend:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000/desk/ and start monitoring. Load a previously collected issue with the scan command below. In independent terminals, activate the same environment. Run only one instance of each worker (`python workers.py agent` runs searches requested by the cron job).

```sh
python backend.py rss
python backend.py scan 2026-12-28
python backend.py night
```

RSS defaults to 300 seconds between cycles, adjustable via PULSE_SECONDS with a five-minute minimum. A publisher failure records an attempt and retries on the next cycle. To stop, interrupt the worker. The browser switch gates RSS refresh, not the shared process. The browser polls its local API once a minute and matches the latest 2,000 stored entries plus the starter corpus. Other users cannot sync. The news API serves the latest record for each URL, without revision history. The archive fallback is always available. Source status shows the last attempt, not a heartbeat.

GET /api/news returns articles as [source index, Kuwait timestamp, headline, excerpt, URL] and latest health by source index. See dist/data.js for indices. GET /api/editions returns stored edition runs and page checks. GET /docs lists the API. SQLite schema is created by backend.db. Use PULSE_DB to change the file. No authentication or API keys are needed on loopback. Keep database and cache outside dist. Midnight Scan in the UI shows fixed test evidence, independent of these APIs.

## Newspaper pipeline

The night worker checks the Kuwait Times index on startup and at 5, 10, 15, 30 and 60 minute intervals starting at 00, 02, 04, 06 and 12 Kuwait time. It checks the expected primary URL is listed, verifies cover text, counts pages, and keys cached results by file digest. A revision receives a new digest. Rechecking downloads the PDF again but skips successful OCR pages. A failure before storage is logged to stderr. Persistent health, backoff for publisher limits, a second OCR engine, nonpublication days, split pages, supplements and automated Al Jarida discovery remain pending. The worker requires a readable masthead and cannot yet validate image-only issues.

For an authorized PDF, run the following with its real date and a private output directory.

```sh
python scan.py newspaper.pdf 2026-12-27 cache
python clip.py newspaper.pdf cache "food security" private-clips
```

Never process untrusted files outside a resource-limited sandbox. The pilot expects tested cover formats. PyMuPDF extracts native word boxes and renders grayscale pages. Tesseract eng+ara produces independent TSV boxes, confidence and text. Initial resolution 150 dpi, retry at 220 dpi when mean confidence falls below 75 or fewer than 20 tokens are present. These are provisional thresholds. Arabic masthead discrepancies hold the issue for review. English mastheads currently rely on the native layer. Word windows use normalized substring matching in extraction order and can cross columns. They highlight candidate locations for internal review. They do not segment entire articles or merge continued stories. OCR results do not yet flow automatically into Feed. Check publisher rights before sharing.

## Verification log

* Browser QA completed for keyword addition/edit/delete, immediate matching (5 to 6 to 5), archive start, PAFN search (2), reset, select all, Arabic switch, report preview and download. Parsed the output with PyMuPDF. Three A4 pages, five link annotations. Reviewed a rendered bilingual article page. QR decoding, real-device mobile QA and accessibility audits remain open.
* Python tests cover scheduling boundaries, normalization, repeated RSS input, rejection of wrong sources, empty data and API responses. Node assertions cover exact boundaries, normalization, aliases, exclusions, source and date filtering. Tests use isolated fixtures. No paid service was called.
* Actual RSS run on 28 Dec returned 50 Kuwait Times, 50 Al Seyassah and 100 Arab Times records after fixing HTTPS redirect handling. 200 unique URLs read back. Initial errors were recorded. Feed counts are not total publication coverage. No publisher corpus is bundled beyond linked summaries.
* Kuwait Times 28 Dec, SHA-256 e37a6a186c706bc68774f88911707c26117242bf45f263e3398f342c89a31a73. 16 declared and processed, 16 passed provisional checks. Mean page confidence 91.93. Repeated retrieval used cached words. “Food security” was found and clipped on page 1 from both layers.
* Al Jarida 27 Dec, SHA-256 bd5f06f7425d5d0cd2322e434491ac0c6339ad6f64018f9e5b5511903cf5ded6. 16 processed, 15 provisionally passed. Page 1 OCR read 7 December instead of 27 despite mean confidence 85.5. Held for human review. Neither confidence nor page completion measures recognition accuracy. Recall, precision, character error, false positives, false negatives, latency and SLA remain unmeasured.

## Architecture and remaining work

The thin HTML/CSS/JS client keeps the first mobile web build inexpensive. The local FastAPI pilot demonstrates real ingestion with a single public archive. Before commercial launch, separate operator services from the tenant API. Use PostgreSQL with tenant-scoped policies, licensed content scopes, encrypted object storage and a Celery/Redis queue with idempotent jobs keyed by digest and processing version. Index permitted shared content once, fan out private matches by access grant, isolate restricted sources and retain every publication occurrence. Add OpenSearch when corpus size and measured query latency justify the cost. Plan React Native clients against the same versioned API after the web workflow stabilizes.

1. Connect a persistent approved worker, add source heartbeats and retries, secret storage, access controls, audit logs, backups and restore tests. Obtain ingestion and clipping rights. Pilot server-side keyword rules, edition health and push delivery.
2. Add Arabic layout segmentation, a second recognizer, disagreement review, benchmark datasets and human correction. Wire page evidence into the feed. Add 06:00 delayed-source notices and versioned briefings.
3. Add licensed social, search and website connectors. Add clearly labeled bilingual AI analysis after privacy approval. Never substitute zero for missing data.
4. Add branded server PDFs with embedded fonts, five templates and delivery controls. Implement organization roles, owner console, billing and plan entitlements. Conduct privacy, security, load, mobile and recovery testing before app store submission.

See RESEARCH.md for publisher links, provider access, benchmark method and conditional KWD pricing. No operational cost or profit margin has been verified for a production deployment. Review PyMuPDF licensing (AGPL or commercial), Tesseract models, jsPDF and QR library licenses before distribution. Do not use this prototype as an official morning briefing service.
