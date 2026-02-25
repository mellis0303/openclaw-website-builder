import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import ConversationThread from "../components/ConversationThread";
import { adminFetch } from "../api";

type BusinessDetail = {
  id: string;
  name: string;
  status: string;
  category?: string | null;
  city?: string | null;
  state?: string | null;
  address?: string | null;
  phone?: string | null;
  owner_name?: string | null;
  owner_email?: string | null;
  outreach_channel?: string | null;
  outreach_count?: number;
  demo_site_slug?: string | null;
  demo_site_url?: string | null;
  demo_html_available?: boolean;
  demo_preview_url?: string | null;
  demo_site_screenshot_url?: string | null;
  production_domain?: string | null;
  payment_status?: string | null;
  website_score?: number | null;
  site_quality_score?: number | null;
  site_quality_gaps?: string[] | null;
  signal_quality_score?: number | null;
  signal_quality_grade?: string | null;
  signal_quality_missing?: string[] | null;
  monthly_payment_link?: string | null;
  one_time_payment_link?: string | null;
  first_contacted_at?: string | null;
  last_contacted_at?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
};

type BusinessDetailResponse = {
  business: BusinessDetail;
};

type ConversationResponse = {
  messages: Array<{
    id: string;
    direction: "inbound" | "outbound";
    channel: string;
    subject?: string | null;
    body: string;
    classification?: string | null;
    created_at?: string | null;
  }>;
};

export default function BusinessDetailPage() {
  const { id } = useParams();
  const [business, setBusiness] = useState<BusinessDetail | null>(null);
  const [messages, setMessages] = useState<ConversationResponse["messages"]>([]);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!id) return;
    Promise.all([
      adminFetch<BusinessDetailResponse>(`/admin/businesses/${id}`),
      adminFetch<ConversationResponse>(`/admin/businesses/${id}/conversation`),
    ])
      .then(([businessRes, conversationRes]) => {
        setBusiness(businessRes.business);
        setMessages(conversationRes.messages);
        setError("");
      })
      .catch((err: Error) => setError(err.message));
  }, [id]);

  const rawWebsiteUrl = business?.production_domain || business?.demo_site_url || "";
  const websiteUrl = rawWebsiteUrl
    ? (rawWebsiteUrl.startsWith("http://") || rawWebsiteUrl.startsWith("https://")
      ? rawWebsiteUrl
      : `https://${rawWebsiteUrl}`)
    : "";
  const previewUrl = business?.demo_preview_url || "";
  const previewUrlIsEmbeddable = previewUrl.startsWith("http://") || previewUrl.startsWith("https://");
  const screenshotUrl = business?.demo_site_screenshot_url || "";
  const screenshotIsEmbeddable = screenshotUrl.startsWith("http://") || screenshotUrl.startsWith("https://");

  return (
    <section className="page">
      <h1>Business Detail</h1>
      {error && <p className="status-pill status-bad">{error}</p>}
      {business ? (
        <>
          <div className="grid">
            <div className="card">
              <h3 style={{ marginTop: 0 }}>{business.name}</h3>
              <p style={{ marginTop: 0, color: "#5a6887" }}>
                {business.category || "Unknown category"} · {business.city || "-"}, {business.state || "-"}
              </p>
              <div className="row">
                <span className="status-pill status-warn">{business.status}</span>
                {business.payment_status ? <span className="status-pill status-ok">{business.payment_status}</span> : null}
              </div>
              <ul className="detail-list">
                <li><strong>Owner:</strong> {business.owner_name || "-"}</li>
                <li><strong>Email:</strong> {business.owner_email || "-"}</li>
                <li><strong>Phone:</strong> {business.phone || "-"}</li>
                <li><strong>Address:</strong> {business.address || "-"}</li>
                <li><strong>Outreach:</strong> {business.outreach_channel || "-"} ({business.outreach_count || 0} touches)</li>
                <li><strong>Signal Quality:</strong> {business.signal_quality_score ?? "-"} ({business.signal_quality_grade || "-"})</li>
                <li><strong>Site Quality:</strong> {business.site_quality_score ?? "-"} (website score {business.website_score ?? "-"})</li>
                <li><strong>Demo Slug:</strong> {business.demo_site_slug || "-"}</li>
                <li><strong>Demo HTML:</strong> {business.demo_html_available ? "available" : "not available"}</li>
                <li><strong>First Contact:</strong> {business.first_contacted_at ? new Date(business.first_contacted_at).toLocaleString() : "-"}</li>
                <li><strong>Last Contact:</strong> {business.last_contacted_at ? new Date(business.last_contacted_at).toLocaleString() : "-"}</li>
              </ul>
              {business.site_quality_gaps?.length ? (
                <p style={{ marginTop: "0.8rem", color: "#8c5700" }}>
                  <strong>Quality gaps:</strong> {business.site_quality_gaps.join(", ")}
                </p>
              ) : null}
              {business.signal_quality_missing?.length ? (
                <p style={{ marginTop: "0.4rem", color: "#8c5700" }}>
                  <strong>Missing intel signals:</strong> {business.signal_quality_missing.join(", ")}
                </p>
              ) : null}
              <div className="row" style={{ marginTop: "0.6rem" }}>
                {business.monthly_payment_link ? (
                  <a className="btn-link" href={business.monthly_payment_link} target="_blank" rel="noreferrer">
                    Monthly Offer Link
                  </a>
                ) : null}
                {business.one_time_payment_link ? (
                  <a className="btn-link" href={business.one_time_payment_link} target="_blank" rel="noreferrer">
                    One-Time Offer Link
                  </a>
                ) : null}
              </div>
              <div className="row">
                {websiteUrl ? (
                  <a className="btn-link" href={websiteUrl} target="_blank" rel="noreferrer">
                    Open Website
                  </a>
                ) : (
                  <span style={{ color: "#5a6887" }}>Website not generated yet</span>
                )}
                {previewUrlIsEmbeddable ? (
                  <a className="btn-link" href={previewUrl} target="_blank" rel="noreferrer">
                    Open Preview URL
                  </a>
                ) : null}
              </div>
            </div>
            <div className="card">
              <h3 style={{ marginTop: 0 }}>Website Preview</h3>
              {websiteUrl ? (
                <iframe
                  title={`${business.name} preview`}
                  src={websiteUrl}
                  className="site-preview-frame"
                />
              ) : screenshotIsEmbeddable ? (
                <img src={screenshotUrl} alt={`${business.name} preview`} className="site-preview-frame" />
              ) : (
                <p style={{ color: "#5a6887", margin: 0 }}>No preview available yet.</p>
              )}
            </div>
          </div>
        </>
      ) : (
        <p style={{ color: "#5a6887" }}>Loading business details...</p>
      )}
      <ConversationThread messages={messages} />
    </section>
  );
}
