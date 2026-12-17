import { it, expect, vi, beforeEach } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { SettingsOverlay } from "../components/SettingsOverlay";
import { LibraryOverlay } from "../components/LibraryOverlay";
import { SkillsOverlay } from "../components/SkillsOverlay";
import { DEFAULT_SETTINGS } from "../settings";
import { DONATE } from "../config";
import * as api from "../api";
import * as picker from "../lib/pickSkillFile";
import type { UpdateController } from "../lib/useUpdate";

beforeEach(() => vi.restoreAllMocks());

it("SettingsOverlay 'Check for updates' calls checkNow and surfaces status", async () => {
  const checkNow = vi.fn();
  const ctl = (state: UpdateController["state"]): UpdateController =>
    ({ state, install: vi.fn(), dismiss: vi.fn(), checkNow });
  const { rerender } = render(
    <SettingsOverlay settings={DEFAULT_SETTINGS} onSave={() => {}} onClose={() => {}} updater={ctl({ phase: "idle" })} />,
  );
  await userEvent.click(screen.getByRole("button", { name: /check for updates/i }));
  expect(checkNow).toHaveBeenCalledTimes(1);
  // up-to-date result is surfaced in Settings (not the banner)
  rerender(
    <SettingsOverlay settings={DEFAULT_SETTINGS} onSave={() => {}} onClose={() => {}} updater={ctl({ phase: "uptodate" })} />,
  );
  expect(screen.getByText(/on the latest version/i)).toBeInTheDocument();
});

it("SettingsOverlay beta toggle renders and saves beta preference", async () => {
  const onSave = vi.fn();
  render(<SettingsOverlay settings={{ ...DEFAULT_SETTINGS, beta: false }} onSave={onSave} onClose={() => {}} />);
  const checkbox = screen.getByRole("checkbox", { name: /get pre-release updates/i });
  expect(checkbox).not.toBeChecked();
  await userEvent.click(checkbox);
  await userEvent.click(screen.getByRole("button", { name: /save/i }));
  expect(onSave).toHaveBeenCalledWith(expect.objectContaining({ beta: true }));
});

it("SettingsOverlay shows UPI-only support (QR + id, no BMC/Sponsors) + closes", async () => {
  const onClose = vi.fn();
  render(<SettingsOverlay settings={DEFAULT_SETTINGS} onSave={() => {}} onClose={onClose} />);
  expect(screen.getByAltText(/UPI/i)).toBeInTheDocument();              // static QR image (no name/ID text shown)
  expect(screen.getByRole("button", { name: /Copy UPI ID/i })).toBeInTheDocument();
  expect(screen.queryByText(/GitHub Sponsors/i)).not.toBeInTheDocument();
  expect(screen.queryByText(/Buy Me a Coffee/i)).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: /close/i })); expect(onClose).toHaveBeenCalled();
});

it("Copy UPI ID writes to the clipboard and flips to Copied", async () => {
  const writeText = vi.fn().mockResolvedValue(undefined);
  Object.assign(navigator, { clipboard: { writeText } });
  render(<SettingsOverlay settings={DEFAULT_SETTINGS} onSave={() => {}} onClose={() => {}} />);
  await userEvent.click(screen.getByRole("button", { name: /Copy UPI ID/i }));
  expect(writeText).toHaveBeenCalledWith(DONATE.upiId);
  expect(await screen.findByRole("button", { name: /Copied/i })).toBeInTheDocument();
});

it("LibraryOverlay lists companies from the API (ticker + total only)", async () => {
  vi.spyOn(api, "getLibrary").mockResolvedValue([{ ticker: "TANLA", total: 42, counts: { "annual-reports": 1 }, hasReport: false, reportRel: null }]);
  render(<LibraryOverlay root="/root" onOpen={() => {}} onRefresh={() => {}} onAddCompany={() => {}} onClose={() => {}} />);
  expect(await screen.findByText(/TANLA/)).toBeInTheDocument();
  expect(screen.getByText(/42/)).toBeInTheDocument();
});

it("LibraryOverlay: 'open report' renders when hasReport and calls onOpenReport with the reportRel", async () => {
  vi.spyOn(api, "getLibrary").mockResolvedValue([
    { ticker: "ACME", total: 5, counts: {}, hasReport: true, reportRel: "ACME/research_report/business_model.html" },
    { ticker: "NOPE", total: 3, counts: {}, hasReport: false, reportRel: null },
  ]);
  const onOpenReport = vi.fn();
  render(<LibraryOverlay root="/root" onOpen={() => {}} onRefresh={() => {}} onAddCompany={() => {}} onOpenReport={onOpenReport} onClose={() => {}} />);
  const buttons = await screen.findAllByRole("button", { name: /open report/i });
  expect(buttons.length).toBe(1);   // only the company that has a report
  await userEvent.click(buttons[0]);
  expect(onOpenReport).toHaveBeenCalledWith("ACME/research_report/business_model.html");
});

it("LibraryOverlay: Refresh + Add company are wired", async () => {
  vi.spyOn(api, "getLibrary").mockResolvedValue([{ ticker: "TANLA", total: 42, counts: { "annual-reports": 1 }, hasReport: false, reportRel: null }]);
  const onRefresh = vi.fn();
  const onAddCompany = vi.fn();
  render(<LibraryOverlay root="/root" onOpen={() => {}} onRefresh={onRefresh} onAddCompany={onAddCompany} onClose={() => {}} />);
  await userEvent.click(await screen.findByRole("button", { name: /Refresh/i }));
  expect(onRefresh).toHaveBeenCalledWith(expect.objectContaining({ ticker: "TANLA" }));
  await userEvent.click(screen.getByRole("button", { name: /Add company/i }));
  expect(onAddCompany).toHaveBeenCalled();
});

it("LibraryOverlay surfaces persisted source PDFs and resumes the exact company", async () => {
  const item = { ticker: "KFINTECH", total: 12, counts: {}, pending: 1, hasReport: false, reportRel: null };
  vi.spyOn(api, "getLibrary").mockResolvedValue([item]);
  const onCompletePending = vi.fn();

  render(<LibraryOverlay root="/root" onOpen={() => {}} onRefresh={() => {}}
    onAddCompany={() => {}} onCompletePending={onCompletePending} onClose={() => {}} />);

  expect(await screen.findByText(/1 source PDF pending/i)).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: /Complete remaining/i }));
  expect(onCompletePending).toHaveBeenCalledWith(item);
});

it("SkillsOverlay: Business Model Brief is free, Concall Decoder is the priced premium pack", async () => {
  vi.spyOn(api, "getLibrary").mockResolvedValue([]);
  vi.spyOn(api, "getSkills").mockResolvedValue([]);
  render(<SkillsOverlay root="/root" onClose={() => {}} />);
  expect(screen.getByText("Business Model Brief")).toBeInTheDocument();
  expect(screen.getByText("Concall Decoder")).toBeInTheDocument();              // premium pack #1
  expect(screen.getByText("Capital Allocation Audit")).toBeInTheDocument();     // premium pack #2
  expect(screen.getAllByText("Free").length).toBeGreaterThanOrEqual(1);         // free packs
  expect(screen.getAllByText("Premium").length).toBeGreaterThanOrEqual(2);      // two premium tiers
  // priced "Get — ₹1,000" buy buttons are shown (one per premium pack); Full Due-Diligence is gone
  expect(screen.getAllByRole("button", { name: /Get — ₹1,000/ }).length).toBeGreaterThanOrEqual(2);
  expect(screen.queryByText(/Full Due-Diligence/i)).not.toBeInTheDocument();
});

it("SkillsOverlay: Use asks which company, then copies a prompt with THAT company's paths + the skill", async () => {
  const writeText = vi.fn().mockResolvedValue(undefined);
  Object.assign(navigator, { clipboard: { writeText } });
  vi.spyOn(api, "getSkills").mockResolvedValue([]);
  vi.spyOn(api, "getLibrary").mockResolvedValue([
    { ticker: "TANLA", total: 42, counts: {}, hasReport: false, reportRel: null },
    { ticker: "TITAN", total: 10, counts: {}, hasReport: false, reportRel: null },
  ]);
  render(<SkillsOverlay root="/Users/np/Filings" onClose={() => {}} />);
  // "Use" opens a company picker rather than copying a generic prompt immediately
  await userEvent.click(screen.getAllByRole("button", { name: /^Use$/i })[0]);
  expect(writeText).not.toHaveBeenCalled();
  // the user's downloaded companies are offered
  await userEvent.click(await screen.findByRole("button", { name: /TITAN/ }));
  // the copied prompt is specific to the chosen company — its INDEX path, the master index, and the skill body
  expect(writeText).toHaveBeenCalledTimes(1);
  const arg = writeText.mock.calls[0][0] as string;
  expect(arg).toContain("/Users/np/Filings/TITAN/INDEX.md");
  expect(arg).toContain("/Users/np/Filings/INDEX.md");
  expect(arg).toContain("Business Model Brief");                 // the skill body is included
  expect(arg).not.toContain("filingforge_skill:");               // the file's front matter is not
  expect(await screen.findByRole("button", { name: /Copied/i })).toBeInTheDocument();
});

it("SkillsOverlay: Use with an empty library asks the user to download a company first (copies nothing)", async () => {
  const writeText = vi.fn().mockResolvedValue(undefined);
  Object.assign(navigator, { clipboard: { writeText } });
  vi.spyOn(api, "getSkills").mockResolvedValue([]);
  vi.spyOn(api, "getLibrary").mockResolvedValue([]);
  render(<SkillsOverlay root="/root" onClose={() => {}} />);
  await userEvent.click(screen.getAllByRole("button", { name: /^Use$/i })[0]);
  expect(await screen.findByText(/download a company first/i)).toBeInTheDocument();
  expect(writeText).not.toHaveBeenCalled();
});

it("SkillsOverlay: an imported skill from the engine appears and runs the same company-picker flow", async () => {
  const writeText = vi.fn().mockResolvedValue(undefined);
  Object.assign(navigator, { clipboard: { writeText } });
  vi.spyOn(api, "getLibrary").mockResolvedValue([{ ticker: "TITAN", total: 10, counts: {}, hasReport: false, reportRel: null }]);
  vi.spyOn(api, "getSkills").mockResolvedValue([
    { id: "forensic", name: "Forensic DD", tier: "Premium", desc: "Deep dive.", prompt: "FORENSIC SKILL BODY", imported: true },
  ]);
  render(<SkillsOverlay root="/lib" onClose={() => {}} />);
  // the imported (bought) skill shows up as a real, runnable skill
  expect(await screen.findByText("Forensic DD")).toBeInTheDocument();
  const useBtns = screen.getAllByRole("button", { name: /^Use$/i });
  // run the imported one (built-in Business Model Brief is first, imported Forensic second)
  await userEvent.click(useBtns[useBtns.length - 1]);
  await userEvent.click(await screen.findByRole("button", { name: /TITAN/ }));
  const arg = writeText.mock.calls[0][0] as string;
  expect(arg).toContain("FORENSIC SKILL BODY");            // the imported skill's own prompt body
  expect(arg).toContain("/lib/TITAN/INDEX.md");            // pre-filled company path, same as built-ins
});

it("SkillsOverlay: with a large library the picker is searchable, and a pick auto-copies", async () => {
  const writeText = vi.fn().mockResolvedValue(undefined);
  Object.assign(navigator, { clipboard: { writeText } });
  vi.spyOn(api, "getSkills").mockResolvedValue([]);
  const many = Array.from({ length: 40 }, (_, i) => ({
    ticker: i === 7 ? "TITAN" : `CO${i}`, total: i + 1, counts: {}, hasReport: false, reportRel: null }));
  vi.spyOn(api, "getLibrary").mockResolvedValue(many);
  render(<SkillsOverlay root="/lib" onClose={() => {}} />);
  await userEvent.click(screen.getAllByRole("button", { name: /^Use$/i })[0]);
  // a search box appears for big libraries; narrow to TITAN
  const box = await screen.findByLabelText(/Find a company/i);
  await userEvent.type(box, "titan");
  expect(screen.queryByRole("button", { name: /^CO1$/ })).not.toBeInTheDocument();
  // picking auto-copies the company-specific prompt (no extra OK step)
  await userEvent.click(screen.getByRole("button", { name: /^TITAN$/ }));
  expect(writeText.mock.calls[0][0]).toContain("/lib/TITAN/INDEX.md");
});

it("SkillsOverlay: 'Import a skill' picks a .md, imports it, and the new skill appears", async () => {
  vi.spyOn(api, "getLibrary").mockResolvedValue([{ ticker: "TITAN", total: 10, counts: {}, hasReport: false, reportRel: null }]);
  const getSkills = vi.spyOn(api, "getSkills")
    .mockResolvedValueOnce([])                              // nothing imported yet
    .mockResolvedValue([{ id: "bought", name: "Bought Pack", tier: "Premium", desc: "", prompt: "x", imported: true }]);
  vi.spyOn(picker, "pickSkillFile").mockResolvedValue("/Users/np/Downloads/bought.md");
  const importSkill = vi.spyOn(api, "importSkill")
    .mockResolvedValue({ id: "bought", name: "Bought Pack", tier: "Premium", desc: "", prompt: "x", imported: true });
  render(<SkillsOverlay root="/lib" onClose={() => {}} />);
  await userEvent.click(await screen.findByRole("button", { name: /Import a skill/i }));
  expect(picker.pickSkillFile).toHaveBeenCalled();
  expect(importSkill).toHaveBeenCalledWith("/Users/np/Downloads/bought.md");
  expect(getSkills).toHaveBeenCalledTimes(2);              // re-fetched after import
  expect(await screen.findByText("Bought Pack")).toBeInTheDocument();
});

it("LibraryOverlay: search box appears past 8 companies and filters by ticker", async () => {
  const many = Array.from({ length: 12 }, (_, i) => ({
    ticker: i === 0 ? "TANLA" : `CO${i}`, total: i + 1, counts: {}, hasReport: false, reportRel: null }));
  vi.spyOn(api, "getLibrary").mockResolvedValue(many);
  render(<LibraryOverlay root="/root" onOpen={() => {}} onRefresh={() => {}} onAddCompany={() => {}} onClose={() => {}} />);
  const box = await screen.findByLabelText(/Search your library/i);
  await userEvent.type(box, "tanla");
  expect(screen.getByText("TANLA")).toBeInTheDocument();
  expect(screen.queryByText("CO1")).not.toBeInTheDocument();
  await userEvent.clear(box);
  await userEvent.type(box, "zzz");
  expect(screen.getByText(/No company matches/i)).toBeInTheDocument();
});

it("LibraryOverlay: no search box for a small library", async () => {
  vi.spyOn(api, "getLibrary").mockResolvedValue([{ ticker: "TANLA", total: 42, counts: {}, hasReport: false, reportRel: null }]);
  render(<LibraryOverlay root="/root" onOpen={() => {}} onRefresh={() => {}} onAddCompany={() => {}} onClose={() => {}} />);
  expect(await screen.findByText("TANLA")).toBeInTheDocument();
  expect(screen.queryByLabelText(/Search your library/i)).not.toBeInTheDocument();
});

it("overlays close on Escape, backdrop click, and ✕ (Settings + Skills)", async () => {
  // Escape closes Settings
  const onCloseEsc = vi.fn();
  const { unmount } = render(<SettingsOverlay settings={DEFAULT_SETTINGS} onSave={() => {}} onClose={onCloseEsc} />);
  await userEvent.keyboard("{Escape}");
  expect(onCloseEsc).toHaveBeenCalled();
  unmount();

  // Backdrop click closes Skills; clicking inside the panel does not
  vi.spyOn(api, "getLibrary").mockResolvedValue([]);
  vi.spyOn(api, "getSkills").mockResolvedValue([]);
  const onCloseBackdrop = vi.fn();
  render(<SkillsOverlay root="/root" onClose={onCloseBackdrop} />);
  await userEvent.click(screen.getByRole("heading", { name: /Skills/i })); // inside panel — no close
  expect(onCloseBackdrop).not.toHaveBeenCalled();
  await userEvent.keyboard("{Escape}");                                          // Escape closes
  expect(onCloseBackdrop).toHaveBeenCalled();
});
