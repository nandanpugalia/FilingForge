# Changelog

All notable changes to FilingForge are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project aims to
follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.29] — unreleased

### Fixed
- Figures in tables no longer run into the label or date beside them. A dividend table could read
  `FY 2025-26431.66`, a number that is not in the filing; it now reads `FY 2025-26` and `431.66`.
  Filings already in your library keep their old text until they are downloaded again. (#19)
- One page that can't be read, such as a dense newspaper scan, is marked in the `.md` instead of
  costing the whole document its text.
- The title bar stays in place on long screens; only the area below it scrolls.

## [0.1.28] — 2026-12-18

### Added
- **Four new paid Skills:** Red Flag Scan, Results Scorecard, Promoter Quality Score and Company
  Deep Primer.
- **Filing Summary, a new free Skill:** any one filing in plain English, and what is new against
  the last filing of its kind.
- Each converted `.md` now marks where every PDF page starts (`<!-- page N -->`), so a Skill can
  cite the exact file and page. Libraries built before 0.1.28 get the marks when a company is
  downloaded again.

### Changed
- Skill prices are now ₹1,000 each (Company Deep Primer ₹2,500), one-time.
- Concall Decoder, Capital Allocation Audit and Business Model Brief are sharper: every figure
  cited to its filing page, and what the filings don't hold is left out rather than guessed.

## [0.1.27] — 2026-12-17

If you update from 0.1.24, this release also brings everything in 0.1.25 and 0.1.26 below.

### Fixed
- When BSE refuses an announcement or annual report listing page, FilingForge now asks again up
  to four more times, waiting 2, 5, 10 and then 30 seconds. BSE can refuse the same page for
  several seconds at a time during a long history, and the single quick retry in 0.1.23 sometimes
  asked again before BSE recovered, so the whole history failed with "BSE isn't responding".

### Added
- The MCP server can run as a read-only Claude connector over HTTP, behind a token
  (`filingforge-mcp --transport streamable-http`). The desktop app is unchanged.

### Changed
- CI and release builds use newer pinned versions of GitHub's checkout, setup-python and
  setup-node actions.

## [0.1.26] — 2026-12-10

### Added
- **The company's own investor pages as a second source.** An optional "Company website" field
  when you build a library. FilingForge reads the investor pages on that site first and saves
  their annual reports, results, presentations, transcripts, credit ratings, merger papers and
  management-change notices into the same library, with the same clean Markdown. BSE then fills
  in whatever the site did not give. An identical copy of a file already in the library is not
  saved again, in either direction; a differently-compressed copy of the same report can still
  appear twice. It reads only the company's own domain and the file hosts it uses, says who it
  is in its User-Agent, obeys `robots.txt`, retries a busy answer (429/503) after the wait the
  site asks for, and stops for that site at a refusal (401/403, a bot check, a CAPTCHA, which it
  never tries to solve, or still busy after two retries). Exchange-hosted files are recorded and left to the
  BSE source. Only HTTPS and public addresses are fetched. A date is used only when the
  document's title states a full day; other files go under "undated". Refresh repeats the
  website.

### Fixed
- **Quarterly results filed only as a board-meeting outcome are now collected.** Many
  companies file their results on BSE under "Board Meeting → Outcome of Board Meeting"
  rather than "Result → Financial Results". With Financial Results ticked, an outcome that
  says it approved the financial results now lands in `quarterly/` (unless a Financial
  Results filing came the same day). Refresh picks up the missing quarters.
- **Search says why a company is missing.** When BSE has no match, search now says the
  company may be listed on NSE only. Searching NEPHROCARE (its NSE symbol) now finds
  Nephrocare Health Services on BSE.
- **No deliberate pause between BSE requests.** FilingForge now runs at normal speed and
  only waits when BSE says it is busy (429/5xx, honouring Retry-After up to 30 seconds).
- **The update banner no longer sits at 0%.** Progress shows in megabytes when the download
  size is unknown, and a stalled download gives up after 10 minutes instead of hanging.
- Refresh repeats what built the library: the same company by its saved BSE code (a folder named
  "MM" could otherwise match a company other than M&M), the same categories and the same
  website. Before, Refresh from the Library view pulled every BSE category.
- Stop now works while filings are still being listed, not only between downloads.
- An annual report saved from BSE's archive is no longer downloaded again when BSE also lists it
  as an announcement.
- A BSE listing that fills every page without a row count is reported as incomplete, not as a
  full history. When BSE asks the app to wait (Retry-After), it waits, up to 30 seconds.
- One damaged entry in the pending-documents list no longer hides the others.
- `library.json` and `INDEX.md` are written atomically, so a crash can't leave them half-written.

### Security
- The local engine refuses requests whose Host is not `127.0.0.1`/`localhost`, so a website
  can't drive the app by pointing its own domain at your computer (DNS rebinding).
- Linked-document and website fetches check the address actually connected to, not only the
  one looked up beforehand.
- The MCP refresh tool stays inside the library folder; a company name that cleans up to
  nothing (such as `..`) is refused everywhere.
- GitHub Actions in the CI and release workflows are pinned to commit SHAs, with Dependabot
  proposing updates.

### Removed
- An old prototype copy of the linked-document code (`spike/linked_document/`) and two unused
  images.

## [0.1.25] — 2026-12-03

### Fixed
- A cover letter whose link has died is now read from the Web Archive. A dead PDF link is read
  from the copy nearest the filing date. A dead or unhelpful page is read from copies taken after
  the filing, never before. A link to a private address is still refused, and the archive is
  never asked about it. The result says when it came from the Web Archive.
- Download links written inside `onclick` are read whole when the file name has spaces.
  L&T's transcript archive was the first case.
- The quarter is read from "Q2 / H1 FY27" and from "quarter ended June 2022" (no day).

## [0.1.24] — 2026-11-10

### Fixed
- The annual report list gets the same one extra try as announcement listing pages, and a broken
  reply from BSE is reported as an error instead of showing as "no annual reports".

## [0.1.23] — 2026-11-10

### Fixed
- Ask a BSE announcement listing page once more when BSE answers it badly (HTTP 400, a
  response that is not JSON, or no table). BSE sometimes answers one page badly and the same
  page properly seconds later; one bad page no longer fails a whole history. Other requests
  keep their retry rules.

## [0.1.22] — 2026-11-09

### Fixed
- Retry a first BSE listing timeout once. Report invalid or incomplete announcement listings
  as errors so a failed fetch cannot appear as empty history.
- Follow BSE's reported announcement count when available. Try the alternate BSE PDF
  location if the first location is unavailable.
- Use another exchange timestamp when the dissemination date is missing. Keep undated
  PDFs in the undated folder so one missing date cannot stop a build.

## [0.1.21] — 2026-09-30

### Fixed
- Restore BSE searches, announcements, annual reports and PDF downloads after BSE began
  checking TLS/HTTP2 fingerprints. Use pinned curl_cffi browser impersonation (Chrome,
  then Safari only on 403) on Windows, macOS and Linux; report persistent Akamai 403s as
  fingerprint blocks. Preserve offline test transports, certificate verification and
  rate limiting, and retry only 429/5xx responses.
- Bundle curl_cffi's native libraries in both Windows and macOS desktop sidecars.

## [0.1.20] — 2026-09-24

### Fixed
- BSE's new website (September 2026) refused every search with "Access Denied", so no
  company could be found or refreshed. FilingForge now sends the same request details BSE's
  own pages send and uses standard secure-connection settings, restoring access on networks
  where headers alone were insufficient. Certificate verification and custom certificate
  settings are preserved. Searches, announcements and downloads work again.

## [0.1.19] — 2026-09-09

### Fixed
- Multi-year searches now retrieve announcements in yearly windows. BSE silently returned
  no announcements for longer date ranges, leaving some libraries with only annual reports.
- History requests cover every selected date, paginate each window, and count overlapping
  filings once. A failed window reports an error instead of presenting incomplete history.
- Refresh an existing company after updating to discover the missing filings. Already-saved
  documents retain their identities and are not downloaded again.

## [0.1.18] — 2026-08-25

### Added
- **FilingForge now follows cover-letter links for the documents that matter.** When a BSE
  attachment is only a short notice pointing elsewhere, FilingForge safely retrieves the real
  annual report, concall transcript, investor presentation, or financial result when there is
  one unambiguous official PDF. If the issuer page cannot be resolved safely, the app keeps an
  actionable source-PDF slot and files, converts, and indexes the PDF after you choose it.

### Changed
- Build progress and new filenames use concise document types and periods instead of BSE's
  long “Please find attached…” announcement prose. Existing library files are never renamed.
- The completion screen now leads with the useful next steps: copy ready-to-use AI instructions
  or open the library, while clearly separating total ready, newly added, already present,
  failed, and source-PDF-pending documents.

### Fixed
- Cover letters are no longer saved as though they were full research documents.
- Clipboard permission failures are shown inline instead of silently doing nothing.
- Release builds now fail early if the Git tag, Tauri version, and Rust package version drift.

## [0.1.17] — 2026-08-09

### Added
- **Annual reports now go back to 1997.** BSE only started requiring annual reports in its
  announcements feed in 2015, so every FilingForge library stopped there. FilingForge now also
  reads BSE's separate annual-report archive, which reaches back to **1997** — including for
  companies that have since been delisted. **Refresh any company and up to eighteen extra years
  of annual reports fill themselves in.** Nothing you already have is downloaded again.
- **An MCP server, so your AI can work the library itself.** Point Claude Desktop, Claude Code,
  or any MCP client at your library and it can browse companies, search filings, read the clean
  Markdown, and pull new companies from BSE — without you moving files around.
  `pip install "filingforge-engine[mcp]"` then `filingforge-mcp --root ~/FilingForge`.
  Two deliberate limits: the library folder is fixed when the server starts and nothing outside
  it can be read, and pulling a company never guesses between similarly-named ones.

### Fixed
- **A duplicate annual report in some years.** BSE serves the same report from two of its systems
  under different internal ids, so 2020-2023 could arrive twice. Each report is now counted once.

## [0.1.10] — 2026-06-07

### Added
- **Premium Skills you can buy in-app.** The Skills page now offers **Concall Decoder** (₹3,000) —
  a deep, cited read on a company's earnings calls across quarters (guidance track record, tone
  shifts, what management won't answer). Click **Get**, pay securely via Razorpay in your browser,
  switch back, and it unlocks automatically. A redeem code is your backup, and it works on up to 3
  devices. The free **Business Model Brief** stays free.

### Changed
- Skills page tidied to the two live packs (Business Model Brief, Concall Decoder).

## [0.1.9] — 2026-06-07

### Added
- **Beautiful reports that open everywhere.** Generated reports now open through the app over a
  secure local connection, so citations open the source filings correctly in **Safari** (and every
  browser) — previously some citation clicks did nothing. Each company in *Your library* gains an
  *"open report ▸"* action when a report exists.
- **A redesigned report look (Report v2).** The house-style template the app maintains gains a
  refined dark masthead, a provenance line (which filings were cited, and the years covered), a
  sticky context bar, clearer fact-vs-analysis styling, and an inline revenue/margin chart — drawn
  only when the filings support it (never an empty chart). The Business Model Brief skill now fills
  these in.

### Changed
- The app now talks to its engine on a dynamically chosen local port (and a per-session token),
  so it keeps working even if the default port is busy — and serves your library files safely
  (token-gated, no directory listing, no path escapes).

## [0.1.8] — 2026-06-07

### Added
- **Pre-release updates channel.** A new Settings toggle, *"Get pre-release updates"* (off by
  default), lets you opt in to try new versions early — before they roll out to everyone. This
  lets the project test each release on real installs first, so stable updates are safer.

### Changed
- The in-app updater now selects its feed (stable or pre-release) based on your preference, with
  the update check folded into the existing once-a-day check (no extra background activity).

## [0.1.7] — 2026-06-06

### Added
- **See what you'll download before it starts.** Picking a company now shows a preview —
  how many filings will be fetched, broken down by type, and how many you already have — so
  you approve before anything downloads. No more a five-year pull starting blind.
- **A Stop button** during a download. It finishes the file in flight, keeps everything
  already saved (fully indexed), and never leaves your library half-written.
- **Smarter defaults.** New libraries pull the high-signal filings by default (annual reports,
  results, investor presentations, concall transcripts — now tagged *Recommended*) over
  **2 years** of history, instead of every routine notice and postal ballot. Tick **All
  filings** to pull everything. The app **remembers the scope you last chose** as your next
  default, and refreshing an existing library keeps whatever categories you originally chose.

### Fixed
- **Your library can no longer be corrupted by an interrupted download.** Every file is now
  written atomically — a Stop, a window-close, a crash or a dropped connection can never leave
  a half-written PDF or Markdown that the index would treat as real. (This also hardens older
  libraries against the same problem going forward.)
- Network reads time out faster (30s), so **Stop** takes effect quickly instead of appearing
  to hang on a slow connection.

## [0.1.6] — 2026-06-06

### Fixed
- **macOS app no longer hangs on the loading screen.** On the notarized build, Apple's
  hardened runtime blocked the bundled Python engine from loading its own libraries
  (*"different Team IDs"*), so the backend never started. Added the
  `disable-library-validation` entitlement so the engine loads correctly. Windows was
  unaffected.

## [0.1.5] — 2026-06-06

### Added
- **macOS build** — Apple Silicon, Apple-notarized (opens with no Gatekeeper warning).
- **"Check for updates" button in Settings**, alongside the automatic once-a-day check.
- **"Report this" button on the crash screen**, so a bug can be filed even if the app
  has errored out and the normal report button is gone.
- App **version is now shown in Settings**.

### Changed
- Automatic update checks are now **throttled to once per day** (previously on every
  launch), so the update feed reflects roughly one ping per active install per day.

### Fixed
- **Windows auto-update** no longer fails with *"Error opening file for writing…
  filingforge-api.exe"*. The installer now stops the engine sidecar before replacing
  files, so in-place updates complete cleanly.

## [0.1.2] — 2026-06-05

### Fixed
- In-app **Report a bug / request a feature** now opens a prefilled GitHub issue in
  your browser (previously a placeholder that accepted input but didn't deliver it).

## [0.1.1] — 2026-06-05

### Added
- Search any **BSE-listed** Indian company and download its official filings
  (annual reports, results, investor presentations, and more).
- Convert each filing PDF to a clean Markdown sibling — text-based extraction,
  no OCR; scanned-image PDFs are saved as-is and clearly flagged.
- Per-company and master **`INDEX.md`** so your AI can navigate the library.
- **Year-wise** library layout with smart, incremental refresh (pulls only what's new).
- **Skills** — prompt-packs you run in your own Claude or Codex. First Skill:
  **Business Model Brief** (free).
- One-window desktop app for **Windows** (macOS build in final notarization, landing
  shortly), with **signed auto-updates** (Tauri update-signing key).
- Local-first throughout: no account, no telemetry, the app never calls an LLM.
