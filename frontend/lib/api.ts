const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000";

export type Account = { account_id: string; account_name: string; plan: string };

export type ToolStep = {
  tool: string;
  label: string;
  input: Record<string, unknown>;
  result: Record<string, unknown>;
};

export type ChatResponse = {
  conversation_id: string;
  reply: string;
  steps: ToolStep[];
};

function getToken(): string | null {
  if (typeof window === "undefined") return null;
  return window.localStorage.getItem("pp_token");
}

export function getSession(): { token: string; account_id: string; account_name: string } | null {
  if (typeof window === "undefined") return null;
  const raw = window.localStorage.getItem("pp_session");
  return raw ? JSON.parse(raw) : null;
}

export function clearSession() {
  window.localStorage.removeItem("pp_session");
  window.localStorage.removeItem("pp_token");
}

export async function listAccounts(): Promise<Account[]> {
  const res = await fetch(`${API_BASE}/auth/accounts`);
  if (!res.ok) throw new Error("Failed to load accounts");
  return res.json();
}

export async function login(accountId: string) {
  const res = await fetch(`${API_BASE}/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ account_id: accountId }),
  });
  if (!res.ok) throw new Error("Login failed");
  const data = await res.json();
  window.localStorage.setItem("pp_token", data.token);
  window.localStorage.setItem(
    "pp_session",
    JSON.stringify({ token: data.token, account_id: data.account_id, account_name: data.account_name })
  );
  return data;
}

export async function sendChatMessage(message: string, conversationId: string | null): Promise<ChatResponse> {
  const token = getToken();
  const res = await fetch(`${API_BASE}/chat`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${token}`,
    },
    body: JSON.stringify({ message, conversation_id: conversationId }),
  });
  if (!res.ok) {
    const body = await res.text();
    throw new Error(`Chat request failed: ${body}`);
  }
  return res.json();
}

export async function confirmAction(actionId: string) {
  const token = getToken();
  const res = await fetch(`${API_BASE}/actions/${actionId}/confirm`, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}` },
  });
  if (!res.ok) throw new Error("Failed to confirm action");
  return res.json();
}

export async function cancelAction(actionId: string) {
  const token = getToken();
  const res = await fetch(`${API_BASE}/actions/${actionId}/cancel`, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}` },
  });
  if (!res.ok) throw new Error("Failed to cancel action");
  return res.json();
}

export async function getInsights(staffToken: string) {
  const res = await fetch(`${API_BASE}/internal/insights`, {
    headers: { "X-Staff-Token": staffToken },
  });
  if (!res.ok) throw new Error("Failed to load insights (check staff token)");
  return res.json();
}
