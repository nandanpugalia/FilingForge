import { useReducer, useState, useEffect, useRef } from "react";
import "./theme.css";
import { reducer, initialState } from "./flow";
import { startBuild, subscribeBuildEvents, getStatus, openFolder, getLibrary, getPending, resolve, cancelBuild, reportUrl, engineInfo, importPendingPdf } from "./api";
import { loadSettings, saveSettings, isFirstRun } from "./settings";
import { tickerFor } from "./lib/ticker";
import type { BuildScope, BuildResult, Candidate, PendingDocument, Settings } from "./types";
import { TitleBar } from "./components/TitleBar";
import { SearchField } from "./components/SearchField";
import { ConfigPanel } from "./components/ConfigPanel";
import { ProgressView } from "./components/ProgressView";
import { DoneView } from "./components/DoneView";
import { ErrorView } from "./components/ErrorView";
import { SettingsOverlay } from "./components/SettingsOverlay";
import { LibraryOverlay } from "./components/LibraryOverlay";
import { ReportOverlay } from "./components/ReportOverlay";
import { SkillsOverlay } from "./components/SkillsOverlay";
import { FirstRunOverlay } from "./components/FirstRunOverlay";
import { UpdateBanner } from "./components/UpdateBanner";
import { useUpdate } from "./lib/useUpdate";
import { pickPdfFile } from "./lib/pickPdfFile";
import { openExternal } from "./lib/openExternal";

export default function App() {
  const [state, dispatch] = useReducer(reducer, initialState);
  const [settings, setSettings] = useState<Settings>(loadSettings());
  const [needsSetup, setNeedsSetup] = useState(isFirstRun());
  // Exactly one overlay open at a time — opening one replaces any other,
  // and its backdrop (z-index 500) covers the titlebar so its icons are
  // not clickable through an open overlay.
  const [overlay, setOverlay] = useState<null | "settings" | "library" | "report" | "skills">(null);
  // One update controller, shared by the top banner and the Settings "Check for updates" button.
  const updater = useUpdate(settings.beta);
  const [hasLibrary, setHasLibrary] = useState(false);
  const [starting, setStarting] = useState(false);
  const [stopping, setStopping] = useState(false);
  const [breakdown, setBreakdown] = useState<Record<string, number> | undefined>(undefined);
  const [importingPendingId, setImportingPendingId] = useState<string | null>(null);
  const [pendingErrors, setPendingErrors] = useState<Record<string, string>>({});
  // settingsRef gives the long-lived async callbacks (subscribeBuildEvents.onEnd, refreshLibrary)
  // the latest settings without going stale. JSX/inline handlers below use `settings` directly —
  // they're recreated every render, so the ref is only for closures that outlive their render.
  const settingsRef = useRef(settings);
  useEffect(() => { settingsRef.current = settings; }, [settings]);
  const sub = useRef<{ close(): void } | null>(null);
  const lastScope = useRef<BuildScope | null>(null);
  const inFlight = useRef(false); // R7: double-build guard

  const refreshLibrary = () =>
    getLibrary(settingsRef.current.dest).then((c) => setHasLibrary(c.length > 0)).catch(() => setHasLibrary(false));
  useEffect(() => { refreshLibrary(); return () => sub.current?.close(); }, []);   // mount + cleanup

  async function build(scope: BuildScope) {
    if (inFlight.current) return;   // R7: ignore re-entrant builds (double-click / rapid retry)
    inFlight.current = true;
    lastScope.current = scope;
    setStarting(true);
    setStopping(false);
    setPendingErrors({});
    try {
      const jobId = await startBuild(scope);
      dispatch({ type: "START_BUILD", jobId });
      setStarting(false);
      sub.current?.close();
      sub.current = subscribeBuildEvents(jobId, {
        onProgress: (p) => dispatch({ type: "PROGRESS", progress: p }),
        onEnd: async (tail) => {
          let result = tail?.result as BuildResult | undefined;
          let status = tail?.status;
          let error = tail?.error;
          if (!result && status !== "error") {
            try { const st = await getStatus(jobId); result = st.result ?? undefined; status = st.status; error = st.error; }
            catch { /* */ }
          }
          inFlight.current = false;
          setStopping(false);
          if (status === "error") dispatch({ type: "FAIL", message: error || "Build failed. Please try again." });
          else if (result) {
            const completeResult = { ...result, pending: result.pending ?? [] };
            dispatch({ type: "BUILD_DONE", result: completeResult });
            setBreakdown(undefined);
            getLibrary(scope.dest)
              .then((items) => { const hit = items.find((i) => i.ticker === scope.ticker); setBreakdown(hit?.counts); })
              .catch(() => setBreakdown(undefined));
            if (settingsRef.current.openWhenDone && completeResult.pending.length === 0) {
              openFolder(`${scope.dest}/${scope.ticker}`).catch(() => {});
            }
            refreshLibrary();
          } else dispatch({ type: "FAIL", message: "Build ended unexpectedly. Please try again." });
        },
      });
    } catch (e) { inFlight.current = false; setStarting(false); dispatch({ type: "FAIL", message: (e as Error).message }); }
  }

  // Open a generated report over http in the default browser (Safari-safe citations).
  const openReport = async (reportRel: string) => {
    try {
      const { port } = await engineInfo();
      await fetch(`http://127.0.0.1:${port}/health`);   // wake/confirm the sidecar
    } catch { /* sidecar still starting; the open below may still work shortly */ }
    try {
      const url = await reportUrl(reportRel);
      const { open } = await import("@tauri-apps/plugin-shell");
      await open(url);
    } catch (e) { console.error("open report failed", e); }
  };

  const completePendingDocument = async (item: PendingDocument) => {
    if (!state.company || importingPendingId) return;
    setImportingPendingId(item.news_id);
    setPendingErrors((current) => {
      const next = { ...current }; delete next[item.news_id]; return next;
    });
    try {
      const selected = await pickPdfFile();
      if (!selected) return;
      const ticker = tickerFor(state.company);
      const completed = await importPendingPdf(settings.dest, ticker, item.news_id, selected);
      dispatch({ type: "PENDING_IMPORTED", pending: completed.pending });
      refreshLibrary();
      getLibrary(settings.dest)
        .then((items) => { const hit = items.find((entry) => entry.ticker === ticker); setBreakdown(hit?.counts); })
        .catch(() => {});
    } catch (error) {
      setPendingErrors((current) => ({ ...current, [item.news_id]: (error as Error).message }));
    } finally {
      setImportingPendingId(null);
    }
  };

  return (
    <div className="app">
      {needsSetup && (
        <FirstRunOverlay defaultDest={settings.dest} onComplete={(d) => {
          const next = { ...settings, dest: d };
          setSettings(next); saveSettings(next); setNeedsSetup(false);
        }} />
      )}
      <UpdateBanner state={updater.state} install={updater.install} dismiss={updater.dismiss} />
      <TitleBar showLibrary={hasLibrary} showWordmark={state.phase !== "search"}
        onSettings={() => setOverlay("settings")} onLibrary={() => setOverlay("library")}
        onSkills={() => setOverlay("skills")} onReport={() => setOverlay("report")} />
      <main className="stage">
        {state.phase === "search" && (
          <>
            <h1 className="wordmark search-wordmark">FilingForge<span className="wm-dot">.</span></h1>
            <p className="tagline">Turn any BSE-listed company's filings into a clean, AI-ready library.</p>
            <SearchField onPick={(c) => dispatch({ type: "PICK_COMPANY", candidate: c })} />
          </>
        )}
        {state.phase === "configure" && state.company && (
          <ConfigPanel company={state.company} settings={settings} starting={starting}
            onChangeCompany={() => dispatch({ type: "CHANGE_COMPANY" })}
            onBuild={(scope) => {
              // remember this scope as next time's default (keep prior category picks when
              // the user chose "All filings", so toggling it on doesn't wipe their selection)
              const next: Settings = { ...settings, years: scope.years, everything: scope.everything,
                categories: scope.everything ? settings.categories : scope.categories };
              setSettings(next); saveSettings(next);
              build(scope);
            }} />
        )}
        {state.phase === "building" && (
          <ProgressView progress={state.progress} log={state.progressLog} stopping={stopping}
            onStop={() => { if (state.jobId) { setStopping(true); cancelBuild(state.jobId).catch(() => {}); } }}
            onBack={() => { sub.current?.close(); inFlight.current = false; setStopping(false); dispatch({ type: "BACK_TO_CONFIGURE" }); }} />
        )}
        {state.phase === "done" && state.result && state.company && (
          <DoneView ticker={tickerFor(state.company)} name={state.company.company} dest={settings.dest}
            result={state.result} breakdown={breakdown}
            onOpen={() => openFolder(`${settings.dest}/${tickerFor(state.company!)}`).catch(() => {})}
            onOpenPendingSource={(item) => openExternal(item.issuer_url || item.bse_url).catch(() => {})}
            onUsePendingPdf={completePendingDocument} importingPendingId={importingPendingId}
            pendingErrors={pendingErrors}
            onReset={() => dispatch({ type: "RESET" })} />
        )}
        {state.phase === "error" && (
          <ErrorView message={state.error || "Something went wrong."}
            onRetry={() => { if (lastScope.current) build(lastScope.current); else dispatch({ type: "RESET" }); }}
            onBack={state.company ? () => dispatch({ type: "BACK_TO_CONFIGURE" }) : undefined}
            onReport={() => setOverlay("report")} />
        )}
      </main>
      {overlay === "settings" && <SettingsOverlay settings={settings} updater={updater}
        onSave={(s) => { setSettings(s); saveSettings(s); }} onClose={() => setOverlay(null)} />}
      {overlay === "library" && <LibraryOverlay root={settings.dest}
        onOpen={(t) => openFolder(`${settings.dest}/${t}`).catch(() => {})} onClose={() => setOverlay(null)}
        onOpenReport={openReport}
        onCompletePending={async (item) => {
          setOverlay(null);
          setPendingErrors({});
          try {
            const pending = await getPending(settings.dest, item.ticker);
            if (!pending.length) { refreshLibrary(); return; }
            setBreakdown(item.counts);
            dispatch({
              type: "RESUME_PENDING",
              candidate: { scrip_code: item.ticker, company: item.ticker, is_primary: true, symbol: item.ticker },
              result: { downloaded: 0, ready: item.total, skipped: 0, failed: 0, pending },
            });
          } catch (e) { dispatch({ type: "FAIL", message: (e as Error).message }); }
        }}
        onAddCompany={() => { setOverlay(null); dispatch({ type: "RESET" }); }}
        onRefresh={async (item) => {
          setOverlay(null);
          const ticker = item.ticker;
          // Repeat what built this library: the same company (by its saved BSE code, since a
          // folder name like "MM" can match another company), the same categories, same website.
          const saved = { everything: item.everything ?? true, categories: item.categories ?? [],
                          ...(item.website ? { website: item.website } : {}) };
          try {
            let c: Candidate | undefined;
            if (item.scrip_code) {
              c = { scrip_code: item.scrip_code, company: ticker, is_primary: true, symbol: ticker };
            } else {
              const cands = await resolve(ticker);
              c = cands.find((x) => x.symbol === ticker) || cands.find((x) => x.is_primary) || cands[0];
            }
            if (!c) { dispatch({ type: "RESET" }); return; }
            dispatch({ type: "PICK_COMPANY", candidate: c });
            build({ scrip_code: c.scrip_code, ticker, dest: settings.dest, years: settings.years, ...saved });
          } catch (e) { dispatch({ type: "FAIL", message: (e as Error).message }); }
        }} />}
      {overlay === "report" && <ReportOverlay screen={state.phase} onClose={() => setOverlay(null)} />}
      {overlay === "skills" && <SkillsOverlay root={settings.dest} onClose={() => setOverlay(null)} />}
    </div>
  );
}
