import { useEffect, useState } from "react";

const API_URL = import.meta.env.VITE_API_URL ?? "http://127.0.0.1:8001";

type Health = { status: string; service: string };

export default function App() {
  const [health, setHealth] = useState<Health | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetch(`${API_URL}/api/v1/health/`)
      .then((r) => {
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        return r.json();
      })
      .then(setHealth)
      .catch((e: Error) => setError(e.message));
  }, []);

  return (
    <main style={{ fontFamily: "sans-serif", padding: 32 }}>
      <h1>Hospital Management System</h1>
      <h2>Backend connection</h2>
      {health && (
        <p style={{ color: "green" }}>
          Connected: {health.service} ({health.status})
        </p>
      )}
      {error && <p style={{ color: "crimson" }}>Failed: {error}</p>}
      {!health && !error && <p>Checking...</p>}
    </main>
  );
}
