import { useEffect, useState, type FormEvent } from "react";
import { toast } from "sonner";
import FeedbackMessage from "../../shared/components/FeedbackMessage";
import { Button, Card, LoadingState, SelectInput, TextInput } from "../../shared/components/ui";
import { errorText } from "../emr/api";
import { fetchSettings, saveSettings, type EmergencySettings, type TargetField } from "./api";
import { LEVELS } from "./presentation";

const field = (level: number) => `target_minutes_${level}` as TargetField;

export default function SettingsPanel() {
  const [settings, setSettings] = useState<EmergencySettings | null>(null);
  const [department, setDepartment] = useState("");
  const [targets, setTargets] = useState<Record<string, string>>({});
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(false);

  function show(data: EmergencySettings) {
    setSettings(data);
    setDepartment(data.department ? String(data.department.id) : "");
    setTargets(Object.fromEntries(LEVELS.map(({ level }) => [field(level), data[field(level)] === null ? "" : String(data[field(level)])])));
  }

  useEffect(() => {
    let active = true;
    fetchSettings().then((data) => { if (active) show(data); })
      .catch((reason) => { if (active) setProblem(errorText(reason, "Could not load the emergency setup.")); });
    return () => { active = false; };
  }, []);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    const values = Object.fromEntries(LEVELS.map(({ level }) =>
      [field(level), targets[field(level)] ? Number(targets[field(level)]) : targets[field(level)] === "0" ? 0 : null])) as Record<TargetField, number | null>;
    try { show(await saveSettings({ department_id: Number(department), ...values })); setProblem(""); toast.success("Emergency setup saved."); }
    catch (reason) { setProblem(errorText(reason, "Could not save the emergency setup.")); }
    finally { setBusy(false); }
  }

  return <Card className="er-stack">
    <h2>Department and target times</h2>
    {problem && <FeedbackMessage kind="error">{problem}</FeedbackMessage>}
    {!settings ? !problem && <LoadingState label="Loading setup…" /> : <form className="er-stack" onSubmit={(event) => void submit(event)}>
      {!settings.configured && <FeedbackMessage kind="notice">Choose the emergency department to start registering patients.</FeedbackMessage>}
      <label className="er-field">Emergency department<SelectInput required value={department} onChange={(event) => setDepartment(event.target.value)}>
        <option value="">Choose a department</option>
        {settings.departments.map((row) => <option key={row.id} value={row.id}>{row.name}</option>)}
      </SelectInput></label>
      <p className="field-help">Target minutes from arrival until a doctor takes the patient. These are your hospital's own policy: the system
        suggests none. Leave a level empty to show its waiting time without a target.</p>
      <div className="er-targets">{LEVELS.map(({ level, name }) => <label key={level}>Level {level} · {name}
        <TextInput type="number" min={0} max={1440} placeholder="No target" value={targets[field(level)] ?? ""}
          onChange={(event) => setTargets({ ...targets, [field(level)]: event.target.value })} /></label>)}</div>
      <div><Button type="submit" disabled={busy}>{busy ? "Saving…" : "Save setup"}</Button></div>
    </form>}
  </Card>;
}
