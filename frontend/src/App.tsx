// NEXORA CRM — React + TypeScript starter shell wired to the real Django API (/api/v1/).
// Starter only: dashboard list + leads list. Full React SPA is a follow-on build.
import { useEffect, useState } from "react";
const API = import.meta.env.VITE_API_URL ?? "http://127.0.0.1:8000/api/v1";
type Lead = { id: number; name: string; email: string; status: string; score: number };
export default function App() {
  const [token, setToken] = useState("");
  const [leads, setLeads] = useState<Lead[]>([]);
  const [error, setError] = useState("");
  async function load(t: string) {
    const r = await fetch(`${API}/leads/`, { headers: { Authorization: `Token ${t}` } });
    if (!r.ok) { setError(`API ${r.status} — get a token at POST ${API}/token/`); return; }
    const j = await r.json(); setLeads(j.results ?? j);
  }
  useEffect(() => { if (token) load(token); }, [token]);
  return (<div style={{ fontFamily: "system-ui", padding: 24, background: "#0B1220", color: "#e8eefc", minHeight: "100vh" }}>
    <h1>NEXORA CRM — React starter</h1>
    <input placeholder="Paste API token (POST /api/v1/token/)" value={token} onChange={e => setToken(e.target.value)} style={{ width: 420, padding: 8 }} />
    <button onClick={() => load(token)}>Load leads</button>
    {error && <p>{error}</p>}
    <ul>{leads.map(l => <li key={l.id}>{l.name} — {l.email} — {l.status} ({l.score})</li>)}</ul>
    <p>Run: npm install &amp;&amp; npm run dev (needs Django running on 127.0.0.1:8000).</p>
  </div>);
}
