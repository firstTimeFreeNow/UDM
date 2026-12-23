import { createCalculationEngine, type CalculationDocument } from "./engine.ts";

export const CALCULATION_URL = "/UDM/talewiki-data/calc-definitions.json";
export type CalculationIdentity = Pick<CalculationDocument, "version" | "sha256">;
export function sameCalculationVersion(a: CalculationIdentity, b: CalculationIdentity): boolean {
  return a.version === b.version && a.sha256 === b.sha256;
}
export async function verifyCalculationDocument(value: unknown, expected?: CalculationIdentity): Promise<CalculationDocument> {
  if (!value || typeof value !== "object") throw Error("invalid calculation document");
  const document = value as CalculationDocument;
  if (typeof document.payload !== "string" || typeof document.version !== "string" || document.schema_version !== 1 || !/^[a-f0-9]{64}$/.test(document.sha256)) throw Error("invalid calculation document");
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(document.payload));
  const hash = [...new Uint8Array(digest)].map(v=>v.toString(16).padStart(2,"0")).join("");
  if (hash !== document.sha256 || expected && !sameCalculationVersion(document, expected)) throw Error("calculation version/hash mismatch");
  createCalculationEngine(document); // Reject malformed or non-JP declarations before use.
  return document;
}
export async function loadCalculationDocument(expected?: CalculationIdentity, request: typeof fetch = fetch): Promise<CalculationDocument | null> {
  const response = await request(CALCULATION_URL);
  if (response.status === 404) return null; // A pinned six-file release has no calculations.
  if (!response.ok) throw Error("calculation data unavailable");
  return verifyCalculationDocument(await response.json(), expected);
}
