export function PermissionsOverview({ permissions }: { permissions: string[] }) {
  const action = (code: string) => {
    if (code.endsWith(".approve")) return "Approve";
    if (code.endsWith(".write")) return "Write";
    if (code.endsWith(".read")) return "Read";
    const suffix = code.split(".")[1] ?? "Access";
    return suffix.replaceAll("_", " ").replace(/^./, (c) => c.toUpperCase());
  };
  const labelFor = (code: string) => {
    const [mod, act] = code.split(".");
    const moduleLabel = (mod ?? "").replaceAll("_", " ").replace(/^./, (c) => c.toUpperCase());
    return act ? `${moduleLabel} — ${act.replaceAll("_", " ")}` : code;
  };
  return <section className="card"><p className="lead">Effective permissions at this facility after role assignment and module switches. Disabled modules do not appear here even if the role would normally grant them.</p><ul className="perms">{permissions.length === 0 && <li>No module permissions in this facility.</li>}{permissions.map((code) => <li key={code}><span className="badge">{action(code)}</span><span>{labelFor(code)} <small className="meta">({code})</small></span></li>)}</ul></section>;
}
