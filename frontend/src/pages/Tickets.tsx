import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { CustomerAction, Ticket, getMyActions, getMyTickets, getSession } from "../lib/api";

export default function TicketsPage() {
  const navigate = useNavigate();
  const [accountName, setAccountName] = useState("");
  const [tickets, setTickets] = useState<Ticket[] | null>(null);
  const [requests, setRequests] = useState<CustomerAction[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const session = getSession();
    if (!session) {
      navigate("/login", { replace: true });
      return;
    }
    setAccountName(session.account_name);
    load();
  }, [navigate]);

  async function load() {
    setLoading(true);
    setError(null);
    try {
      const [t, r] = await Promise.all([getMyTickets(), getMyActions()]);
      setTickets(t);
      setRequests(r);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load your tickets and requests.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="shell">
      <div className="topbar">
        <div className="brand">ParcelPilot <span>Support</span></div>
        <div className="topbar-right">
          <span>Signed in as {accountName}</span>
          <a href="/chat" style={{ color: "var(--text-dim)" }}>Back to chat</a>
        </div>
      </div>
      <div className="container">
        <div className="card" style={{ marginBottom: 20 }}>
          <h2 style={{ marginTop: 0 }}>My tickets &amp; requests</h2>
          <p className="small">
            Support tickets on your account, plus anything you've asked the assistant to escalate or
            follow up on — including ones still waiting on your confirmation.
          </p>
          <button className="primary" onClick={load} disabled={loading} style={{ marginTop: 8 }}>
            {loading ? "Refreshing…" : "Refresh"}
          </button>
          {error && <p style={{ color: "var(--danger)" }}>{error}</p>}
        </div>

        <div className="insights-section">
          <h3>Support tickets ({tickets?.length ?? 0})</h3>
          {tickets && tickets.length === 0 && <p className="small">No tickets on file for your account.</p>}
          {tickets?.map((t) => (
            <div key={t.ticket_id} className="insight-row">
              <span className={t.status === "open" ? "badge-pending" : "badge-confirmed"}>
                {t.status}
              </span>{" "}
              — {t.ticket_id} — {t.subject}
              <div className="meta">
                Opened {formatDate(t.created_at)} via {t.channel}
                {t.assigned_to && ` · assigned to ${t.assigned_to}`}
              </div>
            </div>
          ))}
        </div>

        <div className="insights-section">
          <h3>Requests you've submitted ({requests?.length ?? 0})</h3>
          {requests && requests.length === 0 && (
            <p className="small">
              Nothing yet — when you ask the assistant to escalate something or create a follow-up
              task, it'll show up here once proposed.
            </p>
          )}
          {requests?.map((r) => (
            <div key={r.id} className="insight-row">
              <span className={statusClass(r.status)}>{r.status}</span> —{" "}
              {r.kind === "escalation" ? "Escalation" : "Follow-up task"}
              {r.order_id && ` · Order ${r.order_id}`}
              {r.ticket_id && ` · Ticket ${r.ticket_id}`}
              <div className="meta">{r.proposed_action}</div>
              <div className="meta">Reason: {r.reason}</div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

function statusClass(status: string): string {
  if (status === "confirmed") return "badge-confirmed";
  if (status === "cancelled") return "badge-cancelled";
  return "badge-pending";
}

function formatDate(iso: string): string {
  try {
    return new Date(iso).toLocaleString();
  } catch {
    return iso;
  }
}
