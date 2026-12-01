// Durable submission identities for order-placing requests: a retried action
// reuses its saved request_id so the backend can deduplicate it.
import { BASE_URL, getJson } from "./http";
import type { SubmissionStatus } from "./types";

export class SubmissionPendingError extends Error {
  requestId: string;
  constructor(requestId: string) {
    super(`Checking order status (reference ${requestId}). The outcome is not confirmed; this retry has not sent another exchange order. Close this ticket to view Order submissions.`);
    this.requestId = requestId;
  }
}

const SUBMISSION_STORAGE = "trading-console-submissions-v1";
type StoredSubmissions = Record<string, { requestId: string; createdAt: string }>;

function storedSubmissions(): StoredSubmissions {
  const raw = localStorage.getItem(SUBMISSION_STORAGE);
  if (!raw) return {};
  const parsed = JSON.parse(raw);
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error("Invalid saved submission references");
  return parsed as StoredSubmissions;
}

function saveSubmission(key: string, entry: StoredSubmissions[string] | null) {
  const values = storedSubmissions();
  if (entry) values[key] = entry; else delete values[key];
  localStorage.setItem(SUBMISSION_STORAGE, JSON.stringify(values));
}

function newSubmissionId(): string {
  // randomUUID is restricted to secure contexts; LAN HTTP still supports
  // cryptographically secure getRandomValues.
  if (typeof crypto.randomUUID === "function") return crypto.randomUUID();
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = [...bytes].map((value) => value.toString(16).padStart(2, "0")).join("");
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

export async function sendOrderJson<T>(path: string, method: string, body: object): Promise<T> {
  const signature = JSON.stringify([BASE_URL, method, path, body]);
  let entry: StoredSubmissions[string] | undefined;
  try {
    entry = storedSubmissions()[signature];
  } catch {
    throw new Error("Cannot read saved submission references. No order was sent; restore browser storage before submitting.");
  }
  if (entry) {
    try {
      const saved = await getJson<SubmissionStatus>(`/api/submissions/${encodeURIComponent(entry.requestId)}`);
      if (saved.status === "REJECTED") entry = undefined;
      else if (saved.status !== "COMPLETED") throw new SubmissionPendingError(entry.requestId);
    } catch (error) {
      if (error instanceof SubmissionPendingError) throw error;
      // If lookup fails, retry only the same backend identity. Its durable
      // guard either returns the saved result or leaves the outcome uncertain.
    }
  }
  if (!entry) {
    try {
      entry = { requestId: newSubmissionId(), createdAt: new Date().toISOString() };
      saveSubmission(signature, entry);
    } catch {
      throw new Error("Cannot save the submission reference. No order was sent; enable browser storage first.");
    }
  }
  let response: Response;
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 30_000);
  try {
    response = await fetch(`${BASE_URL}${path}`, {
      method, headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...body, request_id: entry.requestId }), signal: controller.signal,
    });
  } catch {
    throw new SubmissionPendingError(entry.requestId);
  } finally { clearTimeout(timeout); }
  if (response.status >= 500) throw new SubmissionPendingError(entry.requestId);
  const result = await response.json().catch(() => null);
  if (!result) throw new SubmissionPendingError(entry.requestId);
  if (response.status === 202 || result.submission_status === "CHECKING") throw new SubmissionPendingError(entry.requestId);
  if (!response.ok) {
    // Validation/permission failures cannot place an order; retain conflicts
    // because that identity may refer to an earlier unresolved request.
    if ([400, 401, 403, 404, 422].includes(response.status)) {
      try { saveSubmission(signature, null); } catch { /* Keep the safe original identity if storage is unavailable. */ }
    }
    throw new Error(result.detail ?? `Submission failed: ${response.status}`);
  }
  try { saveSubmission(signature, null); } catch { /* Reusing a completed identity is safe. */ }
  return result as T;
}

export function savedSubmissionReferences(): SubmissionStatus[] {
  try {
    return Object.entries(storedSubmissions()).flatMap(([signature, entry]) => {
      const [baseUrl, , path, body] = JSON.parse(signature);
      if (baseUrl !== BASE_URL || !entry.requestId) return [];
      return [{ request_id: entry.requestId, operation: path, status: "CHECKING" as const,
        message: "No server confirmation is available yet. This saved reference will be reused if you retry the same action.",
        error: null, exchange_order_id: null, question: body?.question ?? null, side: body?.side ?? null,
        created_at: entry.createdAt, updated_at: entry.createdAt }];
    });
  } catch { return []; }
}
