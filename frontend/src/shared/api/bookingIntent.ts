// A tab-scoped retry key survives reloads without storing patient details.
const memory = new Map<string, string>();

async function fingerprint(scope: string, payload: unknown): Promise<string> {
  const bytes = new TextEncoder().encode(JSON.stringify([scope, payload]));
  const digest = await crypto.subtle.digest("SHA-256", bytes);
  return "hms:booking:" + Array.from(new Uint8Array(digest), b => b.toString(16).padStart(2, "0")).join("");
}

export async function bookingKey(scope: string, payload: unknown): Promise<string> {
  const id = await fingerprint(scope, payload);
  let key = memory.get(id);
  try { key ||= sessionStorage.getItem(id) || undefined; } catch { /* storage unavailable */ }
  if (!key) key = crypto.randomUUID();
  memory.set(id, key);
  try { sessionStorage.setItem(id, key); } catch { /* retain in memory */ }
  return key;
}

export async function clearBookingKey(scope: string, payload: unknown): Promise<void> {
  const id = await fingerprint(scope, payload);
  memory.delete(id);
  try { sessionStorage.removeItem(id); } catch { /* storage unavailable */ }
}
