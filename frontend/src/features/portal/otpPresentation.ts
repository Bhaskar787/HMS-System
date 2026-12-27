import type { OtpChallenge, OtpPurpose } from "./api";

export type TimedChallenge = OtpChallenge & { expiresAt: number; resendAt: number };

export function timedChallenge(challenge: OtpChallenge, now: number): TimedChallenge {
  return { ...challenge, expiresAt: now + challenge.expires_in * 1000, resendAt: now + challenge.resend_after * 1000 };
}

export function otpTiming(challenge: TimedChallenge | null, now: number) {
  return {
    remaining: challenge ? Math.max(0, Math.ceil((challenge.resendAt - now) / 1000)) : 0,
    expired: challenge ? now >= challenge.expiresAt : false,
  };
}

export function otpPayload(mode: OtpPurpose, values: {
  phone: string; name: string; sex: string; dob: string; uhid: string; ticket: string; consent: boolean;
}) {
  const { phone, name, sex, dob, uhid, ticket, consent } = values;
  if (mode === "register") return { phone, name, sex, dob, consent };
  if (mode === "link") return { phone, uhid, consent, ...(ticket ? { recovery_ticket: ticket } : {}) };
  return { phone };
}
