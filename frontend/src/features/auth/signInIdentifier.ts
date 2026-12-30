export type IdentifierKind = "mobile" | "incomplete-mobile" | "username";

/** ASCII digits for Devanagari input, so ९८... works like 98... (the server accepts both). */
function asciiDigits(value: string): string {
  return value.replace(/[०-९]/g, digit => String(digit.charCodeAt(0) - 0x0966));
}

/**
 * Decide the next sign-in step from what was typed, never from whether an account exists.
 * Nepal mobiles go to the patient SMS code; anything else is a staff username.
 */
export function identifierKind(value: string): IdentifierKind {
  const text = asciiDigits(value.trim());
  if (!/^\+?[\d\s().-]+$/.test(text)) return "username";
  const digits = text.replace(/\D/g, "");
  if (/^(?:00977|977)?9[78]\d{8}$/.test(digits)) return "mobile";
  return text.startsWith("+") || (/^(?:977)?9[78]/.test(digits) && digits.length >= 6) ? "incomplete-mobile" : "username";
}

export function signInErrorMessage(reason: unknown): string {
  const message = reason instanceof Error ? reason.message : "";
  if (/No active account found|Invalid account or credentials/i.test(message)) {
    return "That username or password isn’t right. Check both and try again.";
  }
  return message || "Could not sign in. Please try again.";
}
