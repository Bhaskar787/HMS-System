import { useCallback, useEffect, useState } from "react";
import FeedbackMessage from "../../shared/components/FeedbackMessage";
import { errorText } from "../emr/api";

/** Load once and again on `reload()`; with `poll`, also every 15 seconds while the page is visible. */
export function useLoad<T>(fetcher: () => Promise<T>, failure: string, poll = false) {
  const [data, setData] = useState<T | null>(null);
  const [problem, setProblem] = useState("");
  const [turn, setTurn] = useState(0);
  useEffect(() => {
    let active = true;
    const load = () => fetcher()
      .then((next) => { if (active) { setData(next); setProblem(""); } })
      .catch((reason) => { if (active) setProblem(errorText(reason, failure)); });
    void load();
    const timer = poll ? window.setInterval(() => { if (!document.hidden) void load(); }, 15_000) : undefined;
    return () => { active = false; window.clearInterval(timer); };
  }, [fetcher, failure, poll, turn]);
  const reload = useCallback(() => setTurn((value) => value + 1), []);
  return { data, setData, problem, reload };
}

/** Run one save, keeping its error next to the form that caused it. */
export function useSave() {
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  async function save(task: () => Promise<unknown>): Promise<boolean> {
    setBusy(true); setProblem("");
    try { await task(); return true; }
    catch (reason) { setProblem(errorText(reason, "Could not save.")); return false; }
    finally { setBusy(false); }
  }
  return { busy, save, error: problem && <FeedbackMessage kind="error">{problem}</FeedbackMessage> };
}
