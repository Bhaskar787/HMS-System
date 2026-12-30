import { useCallback, useEffect, useState, type FormEvent, type ReactNode } from "react";
import { useAuth } from "../auth/AuthProvider";
import { hasPermission } from "../auth/access";
import { Button, Card, LoadingState } from "../../shared/components/ui";
import { addSafetyRule, fetchSafetyRules, retireSafetyRule, type RuleKind, type SafetyRules } from "./api";
import { errorText } from "./helpers";
import RetireButton from "./RetireButton";
import { CheckLine, Messages } from "./shared";

export default function SafetyRulesTab() {
  const { user } = useAuth();
  const canEdit = hasPermission(user, "pharmacy.configure_safety");
  const [rules, setRules] = useState<SafetyRules | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    let active = true;
    fetchSafetyRules().then((next) => { if (active) setRules(next); }).catch((reason) => { if (active) setError(errorText(reason)); });
    return () => { active = false; };
  }, []);
  useEffect(load, [load]);

  async function change(task: () => Promise<unknown>): Promise<boolean> {
    setError(null);
    try { await task(); load(); return true; } catch (reason) { setError(errorText(reason)); return false; }
  }
  const retire = (kind: RuleKind, id: string) => canEdit && <RetireButton label="Remove" onRetire={(reason) => change(() => retireSafetyRule(kind, id, reason))} />;

  if (!rules) return <Card>{error ? <Messages error={error} /> : <LoadingState label="Loading safety rules…" />}</Card>;
  return <>
    <Card>
      <h2>What is checked before dispensing</h2>
      <p className="hint">This system comes with no medical rules. Your pharmacy enters them from a source it trusts. Medicines are matched by name, so write names as they appear in the catalogue.</p>
      <ul className="rx-checks"><CheckLine label="Interactions" check={rules.checks.interactions} /><CheckLine label="Children's dose" check={rules.checks.paediatric_dose} /></ul>
    </Card>
    <Messages error={error} />
    <Card>
      <h2>Interactions</h2>
      <ul className="rx-list">{rules.interactions.map((row) => <li key={row.id}><strong>{row.substance_a} with {row.substance_b}</strong><small>{row.message} · Source: {row.source}</small>{retire("interactions", row.id)}</li>)}</ul>
      {canEdit && <RuleForm button="Add interaction" onAdd={(data) => change(() => addSafetyRule("interactions", data))}>
        <label>First medicine or group<input name="substance_a" required maxLength={120} /></label>
        <label>Second medicine or group<input name="substance_b" required maxLength={120} /></label>
        <label>What the pharmacist should know<input name="message" required maxLength={250} /></label>
        <label>Source<input name="source" required maxLength={160} /></label>
      </RuleForm>}
    </Card>
    <Card>
      <h2>Children's dose limits</h2>
      <ul className="rx-list">{rules.dose_limits.map((row) => <li key={row.id}><strong>{row.substance}, under {row.under_age_years} years</strong>
        <small>{[row.max_single_dose && `one dose up to ${Number(row.max_single_dose)} ${row.unit}${row.per_kg ? "/kg" : ""}`, row.max_daily_dose && `one day up to ${Number(row.max_daily_dose)} ${row.unit}${row.per_kg ? "/kg" : ""}`].filter(Boolean).join(", ")} · Source: {row.source}</small>{retire("dose-limits", row.id)}</li>)}</ul>
      {canEdit && <RuleForm button="Add dose limit" onAdd={(data) => change(() => addSafetyRule("dose-limits", {
        ...data, per_kg: data.per_kg === "yes", max_single_dose: data.max_single_dose || null, max_daily_dose: data.max_daily_dose || null,
      }))}>
        <label>Medicine or group<input name="substance" required maxLength={120} /></label>
        <label>For patients under (years)<input name="under_age_years" type="number" required min="1" max="18" /></label>
        <label>Unit<input name="unit" required maxLength={20} placeholder="mg" /></label>
        <label>Largest single dose<input name="max_single_dose" type="number" min="0" step="0.001" /></label>
        <label>Largest dose in one day<input name="max_daily_dose" type="number" min="0" step="0.001" /></label>
        <label>Limits are<select name="per_kg"><option value="no">per patient</option><option value="yes">per kg of body weight</option></select></label>
        <label>Source<input name="source" required maxLength={160} /></label>
      </RuleForm>}
    </Card>
    <Card>
      <h2>Medicine groups</h2>
      <p className="hint">Put medicines into a group so that one allergy or rule on the group covers them all.</p>
      <ul className="rx-list">{rules.groups.map((row) => <li key={row.id}><strong>{row.group_name}</strong><small>includes {row.substance}</small>{retire("groups", row.id)}</li>)}</ul>
      {canEdit && <RuleForm button="Add to group" onAdd={(data) => change(() => addSafetyRule("groups", data))}>
        <label>Group name<input name="group_name" required maxLength={120} /></label>
        <label>Medicine<input name="substance" required maxLength={120} /></label>
      </RuleForm>}
    </Card>
  </>;
}

function RuleForm({ button, onAdd, children }: { button: string; onAdd: (data: Record<string, string>) => Promise<boolean>; children: ReactNode }) {
  return <form className="rx-form" onSubmit={(event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = event.currentTarget;
    void onAdd(Object.fromEntries([...new FormData(form)].map(([key, value]) => [key, String(value)]))).then((ok) => { if (ok) form.reset(); });
  }}><div className="form-grid">{children}</div><div className="rx-actions"><Button type="submit" variant="secondary">{button}</Button></div></form>;
}
