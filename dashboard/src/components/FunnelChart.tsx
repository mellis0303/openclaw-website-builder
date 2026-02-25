type FunnelChartProps = {
  pipeline: Record<string, number>;
};

const stages = [
  "discovered",
  "enriched",
  "site_built",
  "contacted",
  "in_negotiation",
  "closed_won",
];

export default function FunnelChart({ pipeline }: FunnelChartProps) {
  const max = Math.max(...stages.map((stage) => pipeline[stage] || 0), 1);

  return (
    <div className="card">
      <h3>Pipeline Funnel</h3>
      <div style={{ display: "grid", gap: "0.55rem" }}>
        {stages.map((stage) => {
          const value = pipeline[stage] || 0;
          const width = `${Math.max(8, (value / max) * 100)}%`;
          return (
            <div key={stage}>
              <div className="row" style={{ justifyContent: "space-between" }}>
                <strong>{stage.replaceAll("_", " ")}</strong>
                <span>{value}</span>
              </div>
              <div style={{ height: "10px", background: "#ecf1fb", borderRadius: "999px" }}>
                <div
                  style={{
                    width,
                    height: "10px",
                    background: "linear-gradient(90deg, #1061db, #31a4f6)",
                    borderRadius: "999px",
                  }}
                />
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
