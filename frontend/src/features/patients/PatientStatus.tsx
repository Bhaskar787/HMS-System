export function PatientStatus({ status }: { status: string }) {
  const labels: Record<string, string> = {
    active: "Active",
    unknown: "Unknown",
    deceased: "Deceased",
    merged: "Merged",
  };
  const tone = Object.hasOwn(labels, status) ? status : "other";
  return <span className={`patient-status patient-status-${tone}`}><span aria-hidden="true" />{labels[status] ?? status}</span>;
}
