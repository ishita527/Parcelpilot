"use client";

import { useState } from "react";
import { getInsights } from "@/lib/api";

type SlaFlag = {
  ticket_id: string;
  account_id: string;
  account_name: string;
  subject: string;
  severity: "P1" | "P2" | "P3";
  severity_rationale: string;
  sla_source: string;
  minutes_to_deadline: number;
  breached: boolean;
};

type SecurityFlag = {
  ticket_id: string;
  account_id: string;
  account_name: string;
  subject: string;
  rationale: string;
};

type Cluster = {
  known_issue_id: string;
  title: string;
  affected_tickets: { ticket_id: string; account_id: string; account_name: string; subject: string }[];
  affected_accounts: string[];
  cross_customer: boolean;
};

type WebhookWatch = { ticket_id: string; account_id: string; account_name: string; subject: string; note: string };

type Insights = {
  generated_at: string;
  open_ticket_count: number;
  sla_risk: SlaFlag[];
  security_flags: SecurityFlag[];
  recurring_issue_clusters: Cluster[];
  webhook_delay_watch: WebhookWatch[];
};

export default function InternalPage() {
  const [staffToken, setStaffToken] = useState("");
  const [data, setData] = useState<Insights | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  async function load() {
    setLoading(true);
    setError(null);
    try {
      const res = await getInsights(staffToken);
      setData(res);
    } catch {
      setError("Couldn't load insights — check the staff access token and that the API is running.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="shell">
      <div className="topbar">
        <div className="brand">ParcelPilot <span>Ops Insights</span></div>
        <div className="topbar-right"><a href="/login" style={{ color: "var(--text-dim)" }}>Back to customer login</a></div>
      </div>
      <div className="container">
        <div className="card" style={{ marginBottom: 20 }}>
          <h2 style={{ marginTop: 0 }}>Proactive Issue Detection</h2>
          <p className="small">
            Internal, staff-only view. Rule-based (not LLM-generated) so every flag below is
            reproducible and traceable to the underlying policy/SLA logic — see the Architecture
            Note for why detection stays deterministic here.
          </p>
          <div style={{ display: "flex", gap: 10, marginTop: 12 }}>
            <input
              placeholder="Staff access token"
              value={staffToken}
              onChange={(e) => setStaffToken(e.target.value)}
              style={{
                flex: 1,
                background: "var(--panel-2)",
                border: "1px solid var(--border)",
                borderRadius: 8,
                padding: "10px 12px",
                color: "var(--text)",
              }}
            />
            <button className="primary" onClick={load} disabled={loading || !staffToken}>
              {loading ? "Loading…" : "Load insights"}
            </button>
          </div>
          {error && <p style={{ color: "var(--danger)" }}>{error}</p>}
        </div>

        {data && (
          <>
            <p className="small">
              Generated at {data.generated_at} · {data.open_ticket_count} open tickets scanned
            </p>

            <Section title={`SLA risk (${data.sla_risk.length})`}>
              {data.sla_risk.length === 0 && <Empty text="No open tickets are breached or within an hour of their SLA deadline." />}
              {data.sla_risk.map((f) => (
                <div key={f.ticket_id} className="insight-row">
                  <span className={`severity-${f.severity}`}>{f.severity}</span> — {f.ticket_id} · {f.account_name} — {f.subject}
                  <div className="meta">
                    {f.breached
                      ? `Breached by ${Math.abs(f.minutes_to_deadline).toFixed(0)} min`
                      : `${f.minutes_to_deadline.toFixed(0)} min to deadline`} · target from {f.sla_source} · {f.severity_rationale}
                  </div>
                </div>
              ))}
            </Section>

            <Section title={`Security flags (${data.security_flags.length})`}>
              {data.security_flags.length === 0 && <Empty text="No security/credential-exposure keywords detected." />}
              {data.security_flags.map((f) => (
                <div key={f.ticket_id} className="insight-row">
                  <span className="severity-P1">P1</span> — {f.ticket_id} · {f.account_name} — {f.subject}
                  <div className="meta">{f.rationale}</div>
                </div>
              ))}
            </Section>

            <Section title={`Recurring / cross-customer issue clusters (${data.recurring_issue_clusters.length})`}>
              {data.recurring_issue_clusters.length === 0 && <Empty text="No tickets currently cluster to a known issue." />}
              {data.recurring_issue_clusters.map((c) => (
                <div key={c.known_issue_id} className="insight-row">
                  <strong>{c.known_issue_id}</strong> — {c.title}
                  {c.cross_customer && <span style={{ color: "var(--warn)" }}> · affects multiple customers</span>}
                  <div className="meta">
                    {c.affected_tickets.map((t) => `${t.ticket_id} (${t.account_name})`).join(", ")}
                  </div>
                </div>
              ))}
            </Section>

            <Section title={`Webhook-delay watch — verify before treating as new incident (${data.webhook_delay_watch.length})`}>
              {data.webhook_delay_watch.length === 0 && <Empty text="No tickets currently match the known SwiftShip webhook delay pattern." />}
              {data.webhook_delay_watch.map((w) => (
                <div key={w.ticket_id} className="insight-row">
                  {w.ticket_id} · {w.account_name} — {w.subject}
                  <div className="meta">{w.note}</div>
                </div>
              ))}
            </Section>
          </>
        )}
      </div>
    </div>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="insights-section">
      <h3>{title}</h3>
      {children}
    </div>
  );
}

function Empty({ text }: { text: string }) {
  return <p className="small">{text}</p>;
}
