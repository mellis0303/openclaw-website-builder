import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import FunnelChart from "../components/FunnelChart";
import AgentHealthCard from "../components/AgentHealthCard";
import { adminFetch } from "../api";

type PipelineResponse = { pipeline: Record<string, number> };
type RevenueResponse = {
  active_subscribers: number;
  mrr: number;
  new_this_month: number;
  one_time_customers: number;
  one_time_revenue_month: number;
};
type HealthResponse = {
  agents: Record<
    string,
    {
      last_activity?: string;
      last_status: string;
      errors_last_hour: number;
      healthy: boolean;
      degraded_reason?: string | null;
    }
  >;
};

type InsightsResponse = {
  websites: {
    site_built_status_count: number;
    demo_rows: number;
    demo_rows_with_html: number;
    businesses_with_demo_link: number;
  };
  outreach: {
    ever_contacted: number;
    outbound_total: number;
    outbound_email: number;
    outbound_sms: number;
    inbound_total: number;
    latest_outbound_at?: string | null;
  };
  recent_messages: Array<{
    id: string;
    business_id: string;
    business_name: string;
    direction: string;
    channel: string;
    subject?: string | null;
    body_excerpt: string;
    created_at?: string | null;
  }>;
  recent_agent_actions: Array<{
    id: string;
    agent_name: string;
    action: string;
    status: string;
    error_message?: string | null;
    business_id?: string | null;
    created_at?: string | null;
  }>;
};

function statusClass(status: string): string {
  return status === "success" ? "status-pill status-ok" : "status-pill status-bad";
}

export default function DashboardPage() {
  const [pipeline, setPipeline] = useState<Record<string, number>>({});
  const [revenue, setRevenue] = useState<RevenueResponse>({
    active_subscribers: 0,
    mrr: 0,
    new_this_month: 0,
    one_time_customers: 0,
    one_time_revenue_month: 0,
  });
  const [health, setHealth] = useState<HealthResponse["agents"]>({});
  const [insights, setInsights] = useState<InsightsResponse>({
    websites: {
      site_built_status_count: 0,
      demo_rows: 0,
      demo_rows_with_html: 0,
      businesses_with_demo_link: 0,
    },
    outreach: {
      ever_contacted: 0,
      outbound_total: 0,
      outbound_email: 0,
      outbound_sms: 0,
      inbound_total: 0,
      latest_outbound_at: null,
    },
    recent_messages: [],
    recent_agent_actions: [],
  });
  const [error, setError] = useState<string>("");

  useEffect(() => {
    Promise.all([
      adminFetch<PipelineResponse>("/admin/pipeline"),
      adminFetch<RevenueResponse>("/admin/revenue"),
      adminFetch<HealthResponse>("/admin/agents/health"),
      adminFetch<InsightsResponse>("/admin/insights"),
    ])
      .then(([pipelineRes, revenueRes, healthRes, insightsRes]) => {
        setPipeline(pipelineRes.pipeline);
        setRevenue(revenueRes);
        setHealth(healthRes.agents);
        setInsights(insightsRes);
      })
      .catch((err: Error) => setError(err.message));
  }, []);

  return (
    <section className="page">
      <h1>Dashboard</h1>
      {error && <p className="status-pill status-bad">{error}</p>}
      <div className="grid">
        <div className="card">
          <p>Active Subscribers</p>
          <div className="metric">{revenue.active_subscribers}</div>
        </div>
        <div className="card">
          <p>MRR</p>
          <div className="metric">${revenue.mrr.toFixed(2)}</div>
        </div>
        <div className="card">
          <p>New This Month</p>
          <div className="metric">{revenue.new_this_month}</div>
        </div>
        <div className="card">
          <p>One-Time Customers</p>
          <div className="metric">{revenue.one_time_customers}</div>
        </div>
        <div className="card">
          <p>One-Time Revenue (Month)</p>
          <div className="metric">${revenue.one_time_revenue_month.toFixed(2)}</div>
        </div>
        <div className="card">
          <p>Websites Built (status)</p>
          <div className="metric">{insights.websites.site_built_status_count}</div>
        </div>
        <div className="card">
          <p>Demo HTML Pages</p>
          <div className="metric">{insights.websites.demo_rows_with_html} / {insights.websites.demo_rows}</div>
        </div>
        <div className="card">
          <p>Businesses With Demo Link</p>
          <div className="metric">{insights.websites.businesses_with_demo_link}</div>
        </div>
        <div className="card">
          <p>Ever Contacted</p>
          <div className="metric">{insights.outreach.ever_contacted}</div>
        </div>
        <div className="card">
          <p>Outbound Messages</p>
          <div className="metric">{insights.outreach.outbound_total}</div>
          <div style={{ color: "#5a6887", fontSize: "0.88rem" }}>
            email {insights.outreach.outbound_email} · sms {insights.outreach.outbound_sms}
          </div>
        </div>
      </div>
      <div className="grid" style={{ marginTop: "1rem" }}>
        <FunnelChart pipeline={pipeline} />
        <div className="card">
          <h3>Pipeline Snapshot</h3>
          <ul>
            {Object.entries(pipeline).map(([stage, value]) => (
              <li key={stage}>{stage}: {value}</li>
            ))}
          </ul>
        </div>
      </div>
      <h2 style={{ marginTop: "1.1rem" }}>Agent Health</h2>
      <div className="grid">
        {Object.entries(health).map(([name, info]) => (
          <AgentHealthCard key={name} name={name} health={info} />
        ))}
      </div>
      <div className="grid" style={{ marginTop: "1rem" }}>
        <div className="card">
          <h3>Recent Messages</h3>
          {insights.recent_messages.length ? (
            <div style={{ display: "grid", gap: "0.55rem" }}>
              {insights.recent_messages.map((message) => (
                <div key={message.id} style={{ border: "1px solid var(--line)", borderRadius: "10px", padding: "0.55rem" }}>
                  <div style={{ color: "#5a6887", fontSize: "0.78rem" }}>
                    {message.created_at ? new Date(message.created_at).toLocaleString() : "-"} · {message.direction} · {message.channel}
                  </div>
                  <div style={{ fontWeight: 700 }}>
                    <Link to={`/business/${message.business_id}`}>{message.business_name}</Link>
                  </div>
                  {message.subject ? <div style={{ fontWeight: 600 }}>{message.subject}</div> : null}
                  <div>{message.body_excerpt}</div>
                </div>
              ))}
            </div>
          ) : (
            <p style={{ color: "#5a6887", margin: 0 }}>No messages logged yet.</p>
          )}
        </div>
        <div className="card">
          <h3>Recent Agent Actions</h3>
          {insights.recent_agent_actions.length ? (
            <div style={{ display: "grid", gap: "0.45rem" }}>
              {insights.recent_agent_actions.map((action) => (
                <div key={action.id} style={{ border: "1px solid var(--line)", borderRadius: "10px", padding: "0.5rem" }}>
                  <div style={{ color: "#5a6887", fontSize: "0.78rem" }}>
                    {action.created_at ? new Date(action.created_at).toLocaleString() : "-"} · {action.agent_name}
                  </div>
                  <div className="row" style={{ justifyContent: "space-between" }}>
                    <div style={{ fontWeight: 700 }}>{action.action}</div>
                    <span className={statusClass(action.status)}>{action.status}</span>
                  </div>
                  {action.business_id ? (
                    <div style={{ fontSize: "0.85rem" }}>
                      <Link to={`/business/${action.business_id}`}>Open business</Link>
                    </div>
                  ) : null}
                  {action.error_message ? (
                    <div style={{ color: "#8f2f39", fontSize: "0.85rem", marginTop: "0.2rem" }}>{action.error_message}</div>
                  ) : null}
                </div>
              ))}
            </div>
          ) : (
            <p style={{ color: "#5a6887", margin: 0 }}>No agent activity logged yet.</p>
          )}
        </div>
      </div>
    </section>
  );
}
