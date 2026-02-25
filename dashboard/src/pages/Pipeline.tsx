import { useEffect, useState } from "react";
import BusinessTable from "../components/BusinessTable";
import { adminFetch } from "../api";

type BusinessesResponse = {
  businesses: Array<{
    id: string;
    name: string;
    status: string;
    category?: string;
    city?: string;
    state?: string;
    outreach_channel?: string;
    outreach_count?: number;
    payment_status?: string;
    demo_site_slug?: string;
    demo_site_url?: string;
    demo_html_available?: boolean;
    website_score?: number;
    site_quality_score?: number;
    signal_quality_score?: number;
    last_outreach_excerpt?: string;
    last_outreach_at?: string;
  }>;
};

export default function PipelinePage() {
  const [status, setStatus] = useState("");
  const [city, setCity] = useState("");
  const [data, setData] = useState<BusinessesResponse["businesses"]>([]);
  const [error, setError] = useState("");

  async function load() {
    const query = new URLSearchParams();
    query.set("limit", "200");
    if (status) query.set("status", status);
    if (city) query.set("city", city);
    const qs = query.toString();

    try {
      const response = await adminFetch<BusinessesResponse>(`/admin/businesses${qs ? `?${qs}` : ""}`);
      setData(response.businesses);
      setError("");
    } catch (err) {
      setError((err as Error).message);
    }
  }

  useEffect(() => {
    load();
  }, []);

  return (
    <section className="page">
      <h1>Pipeline</h1>
      <div className="row">
        <select value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">All statuses</option>
          <option value="discovered">Discovered</option>
          <option value="enriched">Enriched</option>
          <option value="site_built">Site Built</option>
          <option value="contacted">Contacted</option>
          <option value="in_negotiation">In Negotiation</option>
          <option value="closed_won">Closed Won</option>
          <option value="closed_lost">Closed Lost</option>
        </select>
        <input placeholder="City" value={city} onChange={(e) => setCity(e.target.value)} />
        <button onClick={load}>Apply</button>
      </div>
      {error && <p className="status-pill status-bad">{error}</p>}
      <BusinessTable businesses={data} />
    </section>
  );
}
