type AgentHealth = {
  last_activity?: string | null;
  last_status: string;
  errors_last_hour: number;
  healthy: boolean;
  degraded_reason?: string | null;
};

type AgentHealthCardProps = {
  name: string;
  health: AgentHealth;
};

export default function AgentHealthCard({ name, health }: AgentHealthCardProps) {
  return (
    <article className="card">
      <div className="row" style={{ justifyContent: "space-between" }}>
        <h3 style={{ margin: 0 }}>{name}</h3>
        <span className={health.healthy ? "status-pill status-ok" : "status-pill status-bad"}>
          {health.healthy ? "healthy" : "degraded"}
        </span>
      </div>
      <p style={{ marginBottom: "0.3rem" }}>Last status: <strong>{health.last_status}</strong></p>
      <p style={{ marginBottom: "0.3rem" }}>Errors (1h): <strong>{health.errors_last_hour}</strong></p>
      <p style={{ marginBottom: 0, color: "#5a6887" }}>Last activity: {health.last_activity || "n/a"}</p>
      {!health.healthy && health.degraded_reason ? (
        <p style={{ marginTop: "0.4rem", marginBottom: 0, color: "#8c5700" }}>
          {health.degraded_reason}
        </p>
      ) : null}
    </article>
  );
}
