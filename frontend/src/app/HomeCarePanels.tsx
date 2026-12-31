import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { fetchBoard as fetchEmergencyBoard, type Board } from "../features/emergency/api";
import { fetchBoard as fetchBedBoard, type BoardBed } from "../features/ipd/api";
import { LoadingState } from "../shared/components/ui";
import { routes } from "./routePaths";

function useOnce<T>(load: () => Promise<T>) {
  const [revision, setRevision] = useState(0);
  const [result, setResult] = useState<{ revision: number; data?: T; failed?: boolean } | null>(null);
  useEffect(() => {
    let current = true;
    load().then(data => { if (current) setResult({ revision, data }); })
      .catch(() => { if (current) setResult({ revision, failed: true }); });
    return () => { current = false; };
  }, [load, revision]);
  const fresh = result?.revision === revision ? result : null;
  return { data: fresh?.data, failed: Boolean(fresh?.failed), retry: () => setRevision(n => n + 1) };
}

function Failed({ what, retry }: { what: string; retry: () => void }) {
  return <p className="home-note" role="alert">{what} could not be loaded.{" "}
    <button type="button" className="home-link" onClick={retry}>Try again</button></p>;
}

export function EmergencyNow() {
  const { data, failed, retry } = useOnce<Board>(fetchEmergencyBoard);
  return <section className="home-panel" aria-labelledby="home-emergency">
    <header><h2 id="home-emergency">Emergency now</h2><Link to={routes.emergency}>Open board</Link></header>
    {failed ? <Failed what="The emergency board" retry={retry} /> : !data ? <LoadingState label="Loading emergency…" /> : <dl className="home-counts">
      <div><dt>In the ER</dt><dd>{data.visits.length + data.hidden_count}</dd></div>
      <div><dt>Not triaged</dt><dd>{data.untriaged}</dd></div>
      <div className={data.breached > 0 ? "is-late" : ""}><dt>Over target</dt><dd>{data.breached}</dd></div>
    </dl>}
  </section>;
}

export function BedsNow() {
  const { data, failed, retry } = useOnce<BoardBed[]>(fetchBedBoard);
  const beds = data?.filter(bed => bed.is_active) ?? [];
  const count = (status: BoardBed["status"]) => beds.filter(bed => bed.status === status).length;
  const occupied = count("occupied");
  return <section className="home-panel" aria-labelledby="home-beds">
    <header><h2 id="home-beds">Beds now</h2><Link to={routes.inpatients}>Open bed board</Link></header>
    {failed ? <Failed what="The bed board" retry={retry} /> : !data ? <LoadingState label="Loading beds…" />
      : beds.length === 0 ? <p className="home-note">No beds are set up yet.</p> : <>
        <dl className="home-counts">
          <div><dt>Free</dt><dd>{count("available")}</dd></div>
          <div><dt>Occupied</dt><dd>{occupied}</dd></div>
          <div><dt>Needs cleaning</dt><dd>{count("vacated")}</dd></div>
        </dl>
        <div className="home-meter" role="img" aria-label={`${occupied} of ${beds.length} beds occupied`}><span style={{ width: `${(occupied / beds.length) * 100}%` }} /></div>
        <p className="home-note">{occupied} of {beds.length} beds occupied</p>
      </>}
  </section>;
}
