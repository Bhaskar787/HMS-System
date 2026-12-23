const sensitiveFields = new Set(["name", "name_local", "sex", "dob", "dob_is_estimated", "contact", "identifier"]);
export const correctionNeedsPassword = (changes: Record<string, unknown>) =>
  Object.keys(changes).some(key => sensitiveFields.has(key));
