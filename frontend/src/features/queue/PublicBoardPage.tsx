import { useEffect, useRef, useState } from "react";
import { useParams } from "react-router-dom";
import { fetchBoardData, PublicQueueError, type BoardData } from "./api";
import "./queue.css";

const HIGHLIGHT_MS = 10000;   // how long a newly called token stays highlighted

function kathmanduClock() {
  return new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Kathmandu", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(new Date());
}

/** A stable key per doctor row: the name, plus a counter when two doctors share a name. */
function rowKeys(board: BoardData): string[] {
  const seen: Record<string, number> = {};
  return board.doctors.map((row) => {
    seen[row.doctor_name] = (seen[row.doctor_name] ?? 0) + 1;
    return `${row.doctor_name}#${seen[row.doctor_name]}`;
  });
}

/** A short two-note chime made in the browser (no sound file needed). */
function chime() {
  try {
    const AudioCtx = window.AudioContext ?? (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
    const context = new AudioCtx();
    [880, 660].forEach((frequency, index) => {
      const oscillator = context.createOscillator();
      const gain = context.createGain();
      oscillator.frequency.value = frequency;
      gain.gain.setValueAtTime(0.0001, context.currentTime + index * 0.35);
      gain.gain.exponentialRampToValueAtTime(0.3, context.currentTime + index * 0.35 + 0.03);
      gain.gain.exponentialRampToValueAtTime(0.0001, context.currentTime + index * 0.35 + 0.32);
      oscillator.connect(gain).connect(context.destination);
      oscillator.start(context.currentTime + index * 0.35);
      oscillator.stop(context.currentTime + index * 0.35 + 0.33);
    });
    window.setTimeout(() => void context.close(), 1200);
  } catch { /* sound is optional */ }
}

/**
 * Waiting-hall TV screen (backend step 5). Opened by its secret link, no login.
 * Shows doctor, room, the token being seen and the next tokens; never patient names.
 * Refreshes every refresh_seconds; a newly called token is highlighted, with an
 * optional chime once someone has tapped "Turn on sound" (browsers need one tap).
 */
function BoardScreen({ code }: { code: string }) {
  const [data, setData] = useState<BoardData | null>(null);
  const [missing, setMissing] = useState(false);
  const [offline, setOffline] = useState(false);
  const [limited, setLimited] = useState(false);
  const [clock, setClock] = useState(kathmanduClock());
  const [highlighted, setHighlighted] = useState<Record<string, number>>({});
  const [sound, setSound] = useState(false);
  const previous = useRef<Record<string, string>>({});
  const soundRef = useRef(false);

  useEffect(() => { soundRef.current = sound; }, [sound]);

  useEffect(() => {
    let cancelled = false;
    let timer = 0;
    let retryAt = 0;
    let controller: AbortController | undefined;
    const load = () => {
      if (cancelled || document.hidden) return;
      if (Date.now() < retryAt) { timer = window.setTimeout(load, retryAt - Date.now()); return; }
      controller = new AbortController();
      const timeout = window.setTimeout(() => controller?.abort(), 12000);
      void fetchBoardData(code, controller.signal)
      .then((board) => {
        if (cancelled) return;
        const now = Date.now();
        const changed: Record<string, number> = {};
        rowKeys(board).forEach((key, index) => {
          const label = board.doctors[index].now_serving?.label ?? "";
          const before = previous.current[key];
          if (label && before !== undefined && before !== label) changed[key] = now;
          previous.current[key] = label;
        });
        if (Object.keys(changed).length) {
          setHighlighted((current) => ({ ...current, ...changed }));
          if (soundRef.current) chime();
        }
        setData(board); setMissing(false); setOffline(false); setLimited(false);
        timer = window.setTimeout(() => void load(), Math.max(5, board.refresh_seconds) * 1000);
      })
      .catch((reason: Error) => {
        if (cancelled) return;
        if (reason instanceof PublicQueueError && reason.status === 404) { setData(null); setMissing(true); return; }
        if (reason instanceof PublicQueueError && reason.status === 429) {
          setLimited(true);
          retryAt = Date.now() + Math.max(30000, reason.retryAfter * 1000);
          timer = window.setTimeout(load, retryAt - Date.now());
          return;
        }
        setOffline(true);
        timer = window.setTimeout(load, 30000);
      }).finally(() => { window.clearTimeout(timeout); controller = undefined; });
    };
    const resume = () => {
      if (!document.hidden && !controller) { window.clearTimeout(timer); load(); }
    };
    load();
    document.addEventListener("visibilitychange", resume);
    return () => { cancelled = true; window.clearTimeout(timer); controller?.abort();
      document.removeEventListener("visibilitychange", resume); };
  }, [code]);

  useEffect(() => {
    const tick = window.setInterval(() => {
      setClock(kathmanduClock());
      setHighlighted((current) => {
        const now = Date.now();
        const kept = Object.fromEntries(Object.entries(current).filter(([, at]) => now - at < HIGHLIGHT_MS));
        return Object.keys(kept).length === Object.keys(current).length ? current : kept;
      });
    }, 1000);
    return () => window.clearInterval(tick);
  }, []);

  if (missing) {
    return <main className="board-screen board-message"><h1>This board link is not valid</h1><p>Ask the hospital administrator for the current board link.</p></main>;
  }

  return <main className="board-screen">
    <header className="board-header">
      <div><h1>{data?.department ?? "Loading…"}</h1><p>{data ? `${data.facility} · ${data.board}` : ""}</p></div>
      <div className="board-header-right">
        {limited && <span className="board-offline">Refresh limited. Retrying shortly.</span>}
        {offline && <span className="board-offline">Reconnecting · display may be out of date</span>}
        <button type="button" className="board-sound" onClick={() => {
          if (document.fullscreenElement) void document.exitFullscreen();
          else void document.documentElement.requestFullscreen?.().catch(() => {});
        }}>Full screen</button>
        {!sound && <button type="button" className="board-sound" onClick={() => { setSound(true); chime(); }}>Turn on sound</button>}
        <span className="board-clock">{clock}</span>
      </div>
    </header>

    {data && data.doctors.length === 0 && <p className="board-empty">No doctors have a session in this department today.</p>}

    {data && data.doctors.length > 0 && <table className="board-table">
      <thead><tr><th>Doctor</th><th>Room</th><th>Now seeing</th><th>Next</th><th>Waiting</th></tr></thead>
      <tbody>{data.doctors.map((row, index) => { const key = rowKeys(data)[index]; return <tr key={key} className={highlighted[key] ? "board-row-called" : ""}>
        <td className="board-doctor">{row.doctor_name}</td>
        <td className="board-room">{row.room || "-"}</td>
        <td className="board-now">{row.now_serving ? <span className={`board-token ${row.now_serving.kind}`}>{row.now_serving.label}</span> : <span className="board-idle">-</span>}</td>
        <td className="board-next"><div className="board-next-list">{row.next_walk_in.length ? row.next_walk_in.map((token) => <span key={token}>{token}</span>) : <span className="board-idle">-</span>}</div></td>
        <td className="board-waiting">{row.walk_in_waiting + row.appointments_waiting}</td>
      </tr>; })}</tbody>
    </table>}

    <footer className="board-footer">W = walk-in token · A 09:15 = appointment time · Please wait for your token to be shown</footer>
  </main>;
}

export default function PublicBoardPage() {
  const { code = "" } = useParams();
  return <BoardScreen key={code} code={code}/>;
}
