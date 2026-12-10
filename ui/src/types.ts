export interface Candidate { scrip_code: string; company: string; is_primary: boolean; isin?: string | null; symbol?: string | null; }
export interface BuildScope { scrip_code: string; ticker: string; dest: string; years: number; everything: boolean; categories: string[]; website?: string; }
export interface ProgressEvent { stage: string; current: number; total: number; message: string; percent: number; }
export interface PendingDocument {
  news_id: string;
  date: string;
  headline: string;
  folder: string;
  category: string;
  expected_type: string;
  expected_period: string | null;
  bse_url: string;
  issuer_url: string | null;
  reason: string;
}
export interface BuildResult { downloaded: number; ready?: number; skipped: number; failed: number; pending: PendingDocument[]; cancelled?: boolean; website?: WebsiteResult | null; }
export interface WebsiteResult { status: "done" | "refused" | "unreachable" | "cancelled" | "invalid" | "failed"; saved: number; reason: string; }
export interface PendingImportResult { news_id: string; destination: string; pending: PendingDocument[]; }
export interface JobStatus { job_id: string; status: "queued" | "running" | "done" | "cancelled" | "error"; progress: ProgressEvent | null; result: BuildResult | null; error: string | null; }
export interface PreviewCategory { label: string; count: number; }
export interface PreviewResult { total: number; new: number; have: number; by_category: PreviewCategory[]; }
export interface LibraryItem { ticker: string; total: number; counts: Record<string, number>; pending?: number; hasReport: boolean; reportRel: string | null;
  scrip_code?: string | null; categories?: string[] | null; everything?: boolean; website?: string | null; }
export interface ImportedSkill { id: string; name: string; tier: "Free" | "Premium"; desc: string; prompt: string; imported: true; }
export interface Settings { dest: string; years: number; everything: boolean; categories: string[]; openWhenDone: boolean; beta: boolean; }
export interface CategoryDef { key: string; label: string; sublabel: string; }
