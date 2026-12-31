/* Wording and small rules for culture and histopathology. Nothing here interprets a result. */

export type Category = "S" | "I" | "R";
export type Specialty = "culture" | "histopathology";
export type Finding = {
  kind: Specialty; stage: "preliminary" | "final"; amendment_reason: string; follow_up?: string;
  growth?: "growth" | "no_growth"; comment?: string;
  isolates?: { organism_id: string; organism: string; quantity: string; susceptibilities: { antibiotic_id: string; antibiotic: string; result: Category }[] }[];
  gross?: string; microscopy?: string; diagnosis?: string; reported_by_id?: number; reported_by?: string;
  blocks?: { number: string; slides: string }[];
};

export const CATEGORIES: Record<Category, string> = { S: "Susceptible", I: "Intermediate", R: "Resistant" };
export const SPECIALTIES: Record<Specialty, string> = { culture: "Culture", histopathology: "Histopathology" };

/** The first line of a result: what kind of answer it is. */
export function headline(finding: Finding): string {
  const amended = finding.amendment_reason ? "Amended " : "";
  if (finding.kind === "histopathology") return amended ? "Amended histopathology report" : "Histopathology report";
  const stage = finding.stage === "preliminary" ? "Preliminary result" : amended ? "Amended final result" : "Final result";
  const growth = finding.growth === "no_growth" ? "no growth"
    : finding.isolates?.length ? "growth" : "growth, organism not yet identified";
  return `${stage}: ${growth}`;
}

type Version = { state: string; invalidated_by_id: string | null; finding: Finding | null };

/** What may be started after the newest version, or null while one is still being worked on. */
export function nextStart(latest: Version | undefined): string | null {
  if (!latest) return "Enter result";
  if (latest.invalidated_by_id) return "Enter result for the new specimen";
  if (latest.state === "returned") return "Correct the returned result";
  if (latest.state !== "authorized") return null;
  return latest.finding?.stage === "preliminary" ? "Enter the next reading" : "Amend the final result";
}

export type IsolateDraft = { organism_id: string; quantity: string; results: Record<string, Category | ""> };
export type CultureDraft = {
  stage: "preliminary" | "final"; growth: "growth" | "no_growth"; comment: string; amendment_reason: string; isolates: IsolateDraft[];
};

/** Start from what was last saved or, for a follow-up, from the version before it. */
export function cultureDraft(saved: Finding | null, followUp: string): CultureDraft {
  return {
    stage: followUp ? "final" : saved?.stage ?? "preliminary", growth: saved?.growth ?? "no_growth",
    comment: saved?.comment ?? "", amendment_reason: followUp === "amendment" ? saved?.amendment_reason ?? "" : "",
    isolates: (saved?.isolates ?? []).map((row) => ({
      organism_id: row.organism_id, quantity: row.quantity,
      results: Object.fromEntries(row.susceptibilities.map((item) => [item.antibiotic_id, item.result])),
    })),
  };
}

export function cultureBody(draft: CultureDraft) {
  return {
    ...draft,
    isolates: draft.growth === "no_growth" ? [] : draft.isolates.map(({ results, ...row }) => ({
      ...row, susceptibilities: Object.entries(results).flatMap(([antibiotic_id, result]) => result ? [{ antibiotic_id, result }] : []),
    })),
  };
}

/** The list to choose from: current entries, plus retired ones this result already uses. */
export function choices<T extends { id: string; is_active: boolean }>(entries: T[], used: string[]): T[] {
  return entries.filter((entry) => entry.is_active || used.includes(entry.id));
}
