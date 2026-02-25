import { FormEvent, useState } from "react";
import { getAdminToken, getApiBase, sanitizeApiBase, setApiConfig } from "../api";

export default function SettingsPage() {
  const [apiBase, setApiBaseState] = useState(getApiBase());
  const [token, setToken] = useState(getAdminToken());
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState("");

  function onSubmit(event: FormEvent) {
    event.preventDefault();
    const normalizedBase = sanitizeApiBase(apiBase);
    if (!normalizedBase) {
      setError("API Base URL is invalid. Example: https://api.openclaw.fueki-tech.com");
      return;
    }
    setError("");
    setApiConfig(normalizedBase, token.trim());
    setApiBaseState(normalizedBase);
    setToken(token.trim());
    setSaved(true);
    setTimeout(() => setSaved(false), 1500);
  }

  return (
    <section className="page">
      <h1>Settings</h1>
      <form onSubmit={onSubmit} className="card" style={{ maxWidth: "680px", display: "grid", gap: "0.8rem" }}>
        <label>
          API Base URL
          <input
            value={apiBase}
            onChange={(e) => setApiBaseState(e.target.value)}
            placeholder="http://localhost:8000"
            style={{ width: "100%" }}
          />
        </label>
        <label>
          Admin Bearer Token
          <input
            value={token}
            onChange={(e) => setToken(e.target.value)}
            placeholder="admin token"
            style={{ width: "100%" }}
          />
        </label>
        <div className="row">
          <button type="submit">Save</button>
          {saved && <span className="status-pill status-ok">Saved</span>}
          {error && <span className="status-pill status-bad">{error}</span>}
        </div>
      </form>
    </section>
  );
}
