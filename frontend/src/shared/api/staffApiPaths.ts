export function isStaffApiPath(path: string): boolean {
  if (!path.startsWith("/api/v1/portal/")) return true;
  return /^\/api\/v1\/portal\/recovery\/[0-9a-f-]+\/$/i.test(path) ||
    /^\/api\/v1\/portal\/patients\/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\/(account-status|consents)\/$/i.test(path) ||
    /^\/api\/v1\/portal\/accounts\/[0-9]+\/lifecycle\/(suspend|restore)\/$/.test(path) ||
    /^\/api\/v1\/portal\/consents\/[0-9]+\/withdraw\/$/.test(path);
}
