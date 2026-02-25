import { Link } from "react-router-dom";

type BusinessRow = {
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
};

type BusinessTableProps = {
  businesses: BusinessRow[];
};

function statusClass(status: string): string {
  if (["closed_won", "active"].includes(status)) return "status-pill status-ok";
  if (["closed_lost", "unresponsive", "past_due", "cancelled"].includes(status)) return "status-pill status-bad";
  return "status-pill status-warn";
}

export default function BusinessTable({ businesses }: BusinessTableProps) {
  return (
    <div className="card" style={{ overflowX: "auto" }}>
      <table className="table">
        <thead>
          <tr>
            <th>Business</th>
            <th>Status</th>
            <th>Category</th>
            <th>Location</th>
            <th>Channel</th>
            <th>Touches</th>
            <th>Payment</th>
            <th>Quality</th>
            <th>Latest Outreach</th>
            <th>Actions</th>
          </tr>
        </thead>
        <tbody>
          {businesses.map((business) => (
            <tr key={business.id}>
              <td><Link to={`/business/${business.id}`}>{business.name}</Link></td>
              <td><span className={statusClass(business.status)}>{business.status}</span></td>
              <td>{business.category || "-"}</td>
              <td>{business.city}, {business.state}</td>
              <td>{business.outreach_channel || "-"}</td>
              <td>{business.outreach_count || 0}</td>
              <td>{business.payment_status || "-"}</td>
              <td>
                {business.signal_quality_score ?? "-"} / {business.site_quality_score ?? "-"}
                <div style={{ color: "#5a6887", fontSize: "0.8rem" }}>web {business.website_score ?? "-"}</div>
              </td>
              <td>
                {business.last_outreach_excerpt ? (
                  <>
                    <div style={{ maxWidth: "280px", whiteSpace: "normal" }}>{business.last_outreach_excerpt}</div>
                    <div style={{ color: "#5a6887", fontSize: "0.8rem" }}>
                      {business.last_outreach_at ? new Date(business.last_outreach_at).toLocaleString() : ""}
                    </div>
                  </>
                ) : (
                  <span style={{ color: "#5a6887" }}>No outreach yet</span>
                )}
              </td>
              <td>
                <div className="row">
                  <Link to={`/business/${business.id}`}>Messages</Link>
                  {business.demo_site_url ? (
                    <>
                      <a href={business.demo_site_url} target="_blank" rel="noreferrer">Website</a>
                      <span
                        className={business.demo_html_available ? "status-pill status-ok" : "status-pill status-warn"}
                        title={business.demo_html_available ? "HTML demo is available" : "Demo record exists but no HTML page yet"}
                      >
                        {business.demo_html_available ? "live" : "queued"}
                      </span>
                    </>
                  ) : (
                    <span style={{ color: "#5a6887" }}>No site yet</span>
                  )}
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
