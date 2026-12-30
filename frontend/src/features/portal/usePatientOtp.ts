import { useEffect, useRef, useState } from "react";
import { ApiError } from "../../shared/api/session";
import { requestPortalOtp, verifyPortalOtp, type OtpPurpose, type PortalTokens } from "./api";
import { otpTiming, timedChallenge, type TimedChallenge } from "./otpPresentation";

type OtpRequest = { purpose: OtpPurpose; data: Record<string, unknown> };

/** One SMS-code exchange: send, resend after the server's wait, expire, verify. */
export function usePatientOtp(onVerified: (tokens: PortalTokens) => void) {
  const [request, setRequest] = useState<OtpRequest | null>(null);
  const [challenge, setChallenge] = useState<TimedChallenge | null>(null);
  const [code, setCode] = useState("");
  const [now, setNow] = useState(Date.now);
  const [retryAt, setRetryAt] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const inFlight = useRef(false);
  const mounted = useRef(false);

  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);
  useEffect(() => {
    if (!challenge && !retryAt) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [challenge, retryAt]);

  async function send(purpose: OtpPurpose, data: Record<string, unknown>) {
    if (inFlight.current || Date.now() < retryAt) return;
    inFlight.current = true;
    setBusy(true); setError("");
    try {
      const result = await requestPortalOtp(purpose, data);
      if (!mounted.current) return;
      const time = Date.now();
      setRetryAt(0); setNow(time); setCode("");
      setRequest({ purpose, data });
      setChallenge(timedChallenge(result, time));
    } catch (reason) {
      if (!mounted.current) return;
      if (reason instanceof ApiError && reason.retryAfter) {
        setNow(Date.now()); setRetryAt(Date.now() + reason.retryAfter * 1000);
      }
      setError(reason instanceof Error ? reason.message : "Could not send a code.");
    } finally { inFlight.current = false; setBusy(false); }
  }

  async function verify() {
    if (inFlight.current || !challenge || !request) return;
    if (Date.now() >= challenge.expiresAt) { setError("This code has expired. Request another code."); return; }
    inFlight.current = true;
    setBusy(true); setError("");
    try {
      const tokens = await verifyPortalOtp(request.purpose, challenge.challenge_id, code);
      if (mounted.current) onVerified(tokens);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not verify the code.");
    } finally { inFlight.current = false; setBusy(false); }
  }

  function reset() { setChallenge(null); setRequest(null); setCode(""); setError(""); }

  const { remaining, expired } = otpTiming(challenge, now);
  const retrySeconds = Math.max(0, Math.ceil((retryAt - now) / 1000));
  return {
    purpose: request?.purpose ?? null, phone: String(request?.data.phone ?? ""),
    active: Boolean(challenge), code, setCode, busy, error, expired, retrySeconds,
    resendSeconds: Math.max(remaining, retrySeconds),
    send, resend: () => request ? send(request.purpose, request.data) : Promise.resolve(), verify, reset,
  };
}
export type PatientOtp = ReturnType<typeof usePatientOtp>;
