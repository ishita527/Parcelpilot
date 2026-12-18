const API_BASE = import.meta.env.VITE_API_BASE_URL || "http://localhost:8000";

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

export type Ticket = {
  ticket_id: string;
  account_id: string;
  created_at: string;
  status: string;
  subject: string;
  description: string;
  channel: string;
  assigned_to: string | null;
  last_customer_message_at: string | null;
  historical_resolution: string | null;
};

export type CustomerAction = {
  id: string;
  account_id: string;
  kind: string;
  order_id: string | null;
  ticket_id: string | null;
  reason: string;
  proposed_action: string;
  status: "pending" | "confirmed" | "cancelled";
  created_at: number;
  confirmed_at: number | null;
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

const CHAT_TIMEOUT_MS = 60_000;

export async function sendChatMessage(message: string, conversationId: string | null): Promise<ChatResponse> {
  const token = getToken();
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), CHAT_TIMEOUT_MS);
  let res: Response;
  try {
    res = await fetch(`${API_BASE}/chat`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${token}`,
      },
      body: JSON.stringify({ message, conversation_id: conversationId }),
      signal: controller.signal,
    });
  } catch (e) {
    if (e instanceof DOMException && e.name === "AbortError") {
      throw new Error(
        "The assistant is taking too long to respond (over 60s) — it may be working through a rate " +
          "limit. Please try again in a moment."
      );
    }
    throw new Error("Couldn't reach the ParcelPilot API. Is the backend running?");
  } finally {
    clearTimeout(timeout);
  }
  if (!res.ok) {
    let message = `Request failed (${res.status}).`;
    try {
      const body = await res.json();
      message = body.detail || body.error || message;
    } catch {
      // response body wasn't JSON — keep the generic status-based message
    }
    throw new Error(message);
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

export async function getMyTickets(): Promise<Ticket[]> {
  const token = getToken();
  const res = await fetch(`${API_BASE}/account/tickets`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  if (!res.ok) throw new Error("Failed to load tickets.");
  return res.json();
}

export async function getMyActions(): Promise<CustomerAction[]> {
  const token = getToken();
  const res = await fetch(`${API_BASE}/actions`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  if (!res.ok) throw new Error("Failed to load requests.");
  return res.json();
}

export async function getInsights(staffToken: string) {
  const res = await fetch(`${API_BASE}/internal/insights`, {
    headers: { "X-Staff-Token": staffToken },
  });
  if (!res.ok) throw new Error("Failed to load insights (check staff token)");
  return res.json();
}

export async function getPrompt(staffToken: string): Promise<string> {
  const res = await fetch(`${API_BASE}/internal/prompt`, {
    headers: { "X-Staff-Token": staffToken },
  });
  if (!res.ok) throw new Error("Failed to load the prompt (check staff token)");
  const data = await res.json();
  return data.prompt;
}

export async function savePrompt(staffToken: string, prompt: string): Promise<string> {
  const res = await fetch(`${API_BASE}/internal/prompt`, {
    method: "PUT",
    headers: { "Content-Type": "application/json", "X-Staff-Token": staffToken },
    body: JSON.stringify({ prompt }),
  });
  if (!res.ok) {
    let message = "Failed to save the prompt.";
    try {
      const body = await res.json();
      message = body.detail || message;
    } catch {
      // ignore non-JSON error body
    }
    throw new Error(message);
  }
  const data = await res.json();
  return data.prompt;
}
