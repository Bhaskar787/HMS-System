export function PermissionsOverview({ permissions }: { permissions: string[] }) {
  const action = (code: string) => code.endsWith(".approve") ? "A" : code.endsWith(".write") ? "W" : code.endsWith(".read") ? "R" : "";
  return <section className="card"><p className="lead">Effective permissions at this facility after role assignment and module switches. Disabled modules do not appear here even if the role would normally grant them.</p><ul className="perms">{permissions.length === 0 && <li>No module permissions in this facility.</li>}{permissions.map((code) => <li key={code}><span className="badge">{action(code)}</span>{code}</li>)}</ul></section>;
}
