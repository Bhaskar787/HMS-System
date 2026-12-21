import { useCallback, useState } from "react";
import { useAuth } from "../../auth/AuthProvider";
import PatientRegistrationForm from "../PatientRegistrationForm";
import FeedbackMessage from "../../../shared/components/FeedbackMessage";
import { PageHeader } from "../../../shared/components/ui";
export default function PatientRegistrationPage() { const { user, facility } = useAuth(); const [error, setError] = useState<string | null>(null); const [notice, setNotice] = useState<string | null>(null); const handleError = useCallback((message: string | null) => setError(message), []); const handleNotice = useCallback((message: string | null) => setNotice(message), []); return <div className="page-stack"><PageHeader eyebrow="Patient access" title="Register a patient" description="Create a secure patient record for the selected facility."/>{error && <FeedbackMessage kind="error">{error}</FeedbackMessage>}{notice && <FeedbackMessage kind="notice">{notice}</FeedbackMessage>}<PatientRegistrationForm facility={user?.facility ?? facility} onError={handleError} onNotice={handleNotice} /></div>; }
