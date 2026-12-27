import { useState } from "react";
import PatientSearchPanel from "../PatientSearchPanel";
import FeedbackMessage from "../../../shared/components/FeedbackMessage";
import { PageHeader } from "../../../shared/components/ui";
export default function PatientSearchPage() { const [error, setError] = useState<string | null>(null); return <div className="page-stack"><PageHeader eyebrow="Patient access" title="Patient search" description="Find an authorized patient record by UHID, name, or phone number."/>{error && <FeedbackMessage kind="error">{error}</FeedbackMessage>}<PatientSearchPanel onError={setError} /></div>; }
