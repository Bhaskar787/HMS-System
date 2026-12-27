import { useEffect, useState } from "react";
import QRCode from "qrcode";
import { toast } from "sonner";
import { Button } from "../../shared/components/ui";
import { fetchTicketPrint, ticketStatusUrl, type TicketPrint } from "./api";

/**
 * The printed walk-in slip (decision 13): token, doctor, room, date, approximate time,
 * UHID, fee and a QR that opens the patient's live ticket page. Printed with the
 * browser's print; queue.css keeps only the slip on paper (80 mm receipt width).
 */
export default function TicketSlipDialog({ ticketId, onClose }: { ticketId: number; onClose: () => void }) {
  const [slip, setSlip] = useState<TicketPrint | null>(null);
  const [qr, setQr] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    let cancelled = false;
    void fetchTicketPrint(ticketId)
      .then(async (data) => {
        const image = await QRCode.toDataURL(ticketStatusUrl(data.public_code), { margin: 4, width: 256, errorCorrectionLevel: "M" });
        if (!cancelled) { setSlip(data); setQr(image); }
      })
      .catch((reason: Error) => { if (!cancelled) setError(reason.message || "Could not load the ticket"); });
    return () => { cancelled = true; };
  }, [ticketId]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => { if (event.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return <div className="dialog-backdrop" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }}>
    <section className="dialog ticket-slip-dialog" role="dialog" aria-modal="true" aria-labelledby="ticket-slip-title">
      <h2 id="ticket-slip-title">Walk-in ticket</h2>
      {error && <p className="field-help">{error}</p>}
      {!slip && !error && <p className="field-help" role="status">Preparing the ticket…</p>}
      {slip && <TicketSlip slip={slip} qr={qr} />}
      <div className="dialog-actions">
        <Button variant="secondary" type="button" onClick={onClose}>Close</Button>
        <Button type="button" disabled={!slip} onClick={() => {
          try { window.print(); } catch { toast.error("Printing is not available in this browser."); }
        }}>Print ticket</Button>
      </div>
    </section>
  </div>;
}

export function TicketSlip({ slip, qr }: { slip: TicketPrint; qr: string }) {
  return <article className="ticket-slip" aria-label={`Ticket ${slip.token}`}>
    <header>
      <strong>{slip.hospital}</strong>
      <span>{slip.department_name} · Walk-in</span>
    </header>
    <p className="ticket-slip-token">{slip.token}</p>
    <dl>
      <div><dt>Doctor</dt><dd>{slip.doctor_name}</dd></div>
      <div><dt>Room</dt><dd>{slip.room || "Ask at the desk"}</dd></div>
      <div><dt>Date</dt><dd>{slip.session_date}</dd></div>
      <div><dt>Session</dt><dd>{slip.session_time}</dd></div>
      <div><dt>Approx. time</dt><dd>{slip.approx_time}</dd></div>
      <div><dt>Patient</dt><dd>{slip.patient_name}</dd></div>
      <div><dt>UHID</dt><dd>{slip.uhid}</dd></div>
      {slip.priority !== "None" && <div><dt>Priority</dt><dd>{slip.priority}</dd></div>}
      <div><dt>Fee</dt><dd>NPR {slip.fee_npr} · {slip.payment}</dd></div>
    </dl>
    {qr && <figure><img src={qr} alt="QR code for live ticket status" width={130} height={130} /><figcaption>Scan to see your place in the queue</figcaption></figure>}
    <p className="ticket-slip-note">{slip.note}</p>
    <footer>Issued {slip.issued_at}</footer>
  </article>;
}
