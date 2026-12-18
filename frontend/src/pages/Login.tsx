import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Account, listAccounts, login } from "../lib/api";

// Built in so the page is usable straight away, even while the API is waking up.
// Keep in sync with the accounts sheet in backend/data/ParcelPilot_Data.xlsx.
const DEMO_ACCOUNTS: Account[] = [
  { account_id: "ACCT-001", account_name: "Northstar Logistics", plan: "Enterprise" },
  { account_id: "ACCT-002", account_name: "LumenWorks", plan: "Growth" },
  { account_id: "ACCT-003", account_name: "Beacon Retail", plan: "Standard" },
  { account_id: "ACCT-004", account_name: "Axis Labs", plan: "Enterprise" },
];

export default function LoginPage() {
  const navigate = useNavigate();
  const [accounts, setAccounts] = useState<Account[]>(DEMO_ACCOUNTS);
  const [error, setError] = useState<string | null>(null);
  const [loadingId, setLoadingId] = useState<string | null>(null);

  useEffect(() => {
    // Refreshes the list and wakes the API early. A failure here is fine: the
    // built-in list still works, and login reports its own errors.
    listAccounts().then(setAccounts).catch(() => {});
  }, []);

  async function handleLogin(accountId: string) {
    setError(null);
    setLoadingId(accountId);
    try {
      await login(accountId);
      navigate("/chat");
    } catch {
      setError("Couldn't sign in. The demo server may be restarting, so please try again in a minute.");
    } finally {
      setLoadingId(null);
    }
  }

  return (
    <div className="shell">
      <div className="topbar">
        <div className="brand">ParcelPilot <span>Support</span></div>
      </div>
      <div className="container">
        <div className="card">
          <h2 style={{ marginTop: 0 }}>Mock customer login</h2>
          <p className="small">
            This demo mocks authentication — pick which customer account you&apos;re
            signed in as. The session token issued after picking is what actually scopes every
            chatbot tool call to this account; the picker itself is just a stand-in for a real
            login flow.
          </p>
          {error && <p style={{ color: "var(--danger)" }}>{error}</p>}
          {loadingId && (
            <p className="small" role="status">
              Signing in. This can take up to a minute if the demo server has been idle.
            </p>
          )}
          <div className="account-grid">
            {accounts.map((a) => (
              <button
                key={a.account_id}
                className="account-btn"
                disabled={loadingId !== null}
                onClick={() => handleLogin(a.account_id)}
              >
                <div className="name">{a.account_name}</div>
                <div className="plan">{a.plan} plan · {a.account_id}</div>
              </button>
            ))}
          </div>
          <p className="small" style={{ marginTop: 20 }}>
            Looking for the internal operations view?{" "}
            <a href="/internal" style={{ color: "var(--accent)" }}>Go to Internal issue detection</a>
          </p>
        </div>
      </div>
    </div>
  );
}
