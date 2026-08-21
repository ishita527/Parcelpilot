"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Account, listAccounts, login } from "@/lib/api";

export default function LoginPage() {
  const router = useRouter();
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loadingId, setLoadingId] = useState<string | null>(null);

  useEffect(() => {
    listAccounts()
      .then(setAccounts)
      .catch(() => setError("Couldn't reach the ParcelPilot API. Is the backend running?"));
  }, []);

  async function handleLogin(accountId: string) {
    setLoadingId(accountId);
    try {
      await login(accountId);
      router.push("/chat");
    } catch {
      setError("Login failed.");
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
            This assessment mocks authentication — pick which customer account you&apos;re
            signed in as. The session token issued after picking is what actually scopes every
            chatbot tool call to this account; the picker itself is just a stand-in for a real
            login flow.
          </p>
          {error && <p style={{ color: "var(--danger)" }}>{error}</p>}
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
            <a href="/internal" style={{ color: "var(--accent)" }}>Go to Proactive Issue Detection</a>
          </p>
        </div>
      </div>
    </div>
  );
}
