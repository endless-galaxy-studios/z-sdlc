// Types for evidence_helper.mjs, beside it. Structural on purpose: this file imports nothing, so it type-checks
// wherever a project's TypeScript finds it, whether or not @playwright/test resolves from .github/factory/.

type Env = Readonly<Record<string, string | undefined>>;

/** What the helper needs of a Playwright page. */
interface PageLike {
  screenshot(options: { path: string }): Promise<unknown>;
  video?(): { saveAs(path: string): Promise<void> } | null;
}

/** What the helper needs of a Playwright browser context. */
interface ContextLike {
  on(event: string, listener: (arg: any) => void): unknown;
  pages?(): any[];
  close(options?: any): Promise<void>;
  tracing: { start(options: any): Promise<void>; stop(options: { path: string }): Promise<void> };
}

export interface ManifestEntry {
  readonly file: string;
  readonly step: number;
  readonly shows: string;
  readonly bug: boolean;
}

/** A claimed recording: open the context with contextOptions, then attach it, or abandon the claim. */
export interface RecordingClaim {
  readonly contextOptions: { recordVideo?: { dir: string; size: { width: number; height: number } } };
  attach(context: ContextLike): Promise<void>;
  abandon(): void;
}

export const EVIDENCE_REL_DIR: ".factory/evidence";
export const WORK_REL_DIR: ".factory/evidence-work";
export const VIDEO_SIZE: Readonly<{ width: number; height: number }>;
export const LIMITS: Readonly<{
  entries: number;
  screenshots: number;
  screenshotBytes: number;
  videoBytes: number;
  traceBytes: number;
  totalBytes: number;
  shows: number;
}>;
export const MAX_FAILED_REQUESTS: number;
export const VIDEO_SAVE_TIMEOUT_MS: number;

export function firstLine(error: unknown): string;
export function isFactoryRun(env?: Env): boolean;
export function wantsVideo(env?: Env): boolean;
export function wantsFilm(env?: Env): boolean;
export function firstAttempt(info: { readonly repeatEachIndex: number; readonly retry?: number }): boolean;
export class EvidenceCallError extends Error {}
export function manifestEntryProblem(entry: ManifestEntry): string | null;
export function fitShows(shows: string, suffix: string): string;
export function fileProblem(kind: "png" | "webm" | "zip", data: Uint8Array): string | null;
export function evidencePaths(env?: Env, root?: string): { evidence: string; work: string } | null;
export function resetEvidenceFolders(env?: Env, root?: string): void;
export default function globalSetup(): Promise<void>;

export class EvidenceSession {
  constructor(options?: { env?: () => Env; root?: string; videoSaveTimeoutMs?: number });
  beginTest(first: boolean, film: unknown): void;
  describeRun(options: { shows: string; bug: boolean }): void;
  screenshot(page: PageLike, options: { step: number; shows: string; bug: boolean }): Promise<string | null>;
  claimRecording(env?: Env): RecordingClaim | null;
  finish(): Promise<void>;
  watchFailedRequests(context: ContextLike): void;
  failedRequests(): string[];
  reportFailedRequests(): void;
}

export const runEvidence: EvidenceSession;
export function recordEvidenceScreenshot(page: PageLike, options: { step: number; shows: string; bug: boolean }): Promise<string | null>;
export function describeRunEvidence(options: { shows: string; bug: boolean }): void;
export function claimRecording(): RecordingClaim | null;
export function watchFailedRequests(context: ContextLike): void;
export function finishEvidence(): Promise<void>;
export function loadFilm(env?: Env, importer?: (url: string) => Promise<unknown>): Promise<unknown>;
export function gesture<T>(page: unknown, label: string, fn: () => Promise<T>): Promise<T>;
export function withEvidence<T extends { extend(fixtures: any): any }>(
  base: T,
  options?: { context?: boolean; captionAt?: "bottom" | "top"; env?: Env },
): T;
