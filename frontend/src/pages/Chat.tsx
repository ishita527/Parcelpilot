import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  cancelAction,
  confirmAction,
  getSession,
  sendChatMessage,
  ToolStep,
  clearSession,
} from "../lib/api";

type PendingAction = {
  id: string;
  kind: string;
  reason: string;
  proposed_action: string;
  order_id?: string;
  ticket_id?: string;
  status: "pending" | "confirmed" | "cancelled";
};

type Message = {
  role: "user" | "assistant";
  text: string;
  steps?: ToolStep[];
  pendingActions?: PendingAction[];
};

const WELCOME: Message = {
  role: "assistant",
  text:
    "Hi! I'm ParcelPilot's support assistant. Ask me about your orders, shipment " +
    "cancellations, service credits, or support SLAs.",
};

export default function ChatPage() {
  const navigate = useNavigate();
  const [accountName, setAccountName] = useState<string>("");
  const [messages, setMessages] = useState<Message[]>([WELCOME]);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const session = getSession();
    if (!session) {
      navigate("/login", { replace: true });
      return;
    }
    setAccountName(session.account_name);
  }, [navigate]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  function logout() {
    clearSession();
    navigate("/login", { replace: true });
  }

  async function handleSend() {
    const text = input.trim();
    if (!text || sending) return;
    setInput("");
    setError(null);
    setMessages((prev) => [...prev, { role: "user", text }]);
    setSending(true);
    try {
      const res = await sendChatMessage(text, conversationId);
      setConversationId(res.conversation_id);
      const pendingActions = extractPendingActions(res.steps);
      setMessages((prev) => [
        ...prev,
        { role: "assistant", text: res.reply, steps: res.steps, pendingActions },
      ]);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Something went wrong reaching the assistant. Please try again.");
    } finally {
      setSending(false);
    }
  }

  async function handleConfirm(msgIndex: number, actionId: string) {
    await confirmAction(actionId);
    updateActionStatus(msgIndex, actionId, "confirmed");
  }

  async function handleCancel(msgIndex: number, actionId: string) {
    await cancelAction(actionId);
    updateActionStatus(msgIndex, actionId, "cancelled");
  }

  function updateActionStatus(msgIndex: number, actionId: string, status: PendingAction["status"]) {
    setMessages((prev) =>
      prev.map((m, i) =>
        i !== msgIndex
          ? m
          : {
              ...m,
              pendingActions: m.pendingActions?.map((a) =>
                a.id === actionId ? { ...a, status } : a
              ),
            }
      )
    );
  }

  return (
    <div className="shell">
      <div className="topbar">
        <div className="brand">ParcelPilot <span>Support</span></div>
        <div className="topbar-right">
          <span>Signed in as {accountName}</span>
          <a href="/tickets" style={{ color: "var(--text-dim)" }}>My tickets</a>
          <button onClick={logout}>Switch account</button>
        </div>
      </div>
      <div className="container" style={{ maxWidth: 760 }}>
        <div className="chat-window">
          {messages.map((m, i) => (
            <div key={i}>
              <div className={`msg ${m.role}`}>
                <div className="bubble">{m.text}</div>
                {m.steps && m.steps.length > 0 && (
                  <div className="steps">
                    {m.steps.map((s, j) => (
                      <span key={j} className="step-badge" title={JSON.stringify(s.input)}>
                        {s.label}
                      </span>
                    ))}
                  </div>
                )}
              </div>
              {m.pendingActions?.map((a) => (
                <div key={a.id} className="action-card">
                  <h4>Proposed {a.kind === "escalation" ? "escalation" : "follow-up task"} — confirmation needed</h4>
                  <p><strong>Reason:</strong> {a.reason}</p>
                  <p><strong>Action:</strong> {a.proposed_action}</p>
                  {(a.order_id || a.ticket_id) && (
                    <p className="small">
                      {a.order_id && `Order: ${a.order_id} `}
                      {a.ticket_id && `Ticket: ${a.ticket_id}`}
                    </p>
                  )}
                  {a.status === "pending" && (
                    <div className="action-buttons">
                      <button className="primary" onClick={() => handleConfirm(i, a.id)}>Confirm</button>
                      <button className="danger" onClick={() => handleCancel(i, a.id)}>Cancel</button>
                    </div>
                  )}
                  {a.status === "confirmed" && <p className="badge-confirmed">✓ Confirmed and sent to the support team.</p>}
                  {a.status === "cancelled" && <p className="badge-cancelled">✕ Cancelled — not sent.</p>}
                </div>
              ))}
            </div>
          ))}
          {sending && <div className="msg assistant"><div className="bubble">Thinking…</div></div>}
          <div ref={bottomRef} />
        </div>
        {error && <p style={{ color: "var(--danger)" }}>{error}</p>}
        <div className="composer">
          <input
            value={input}
            placeholder="Ask about an order, cancellation, credit, or support SLA…"
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && handleSend()}
            disabled={sending}
          />
          <button className="primary" onClick={handleSend} disabled={sending}>Send</button>
        </div>
      </div>
    </div>
  );
}

function extractPendingActions(steps: ToolStep[]): PendingAction[] {
  const actions: PendingAction[] = [];
  for (const step of steps) {
    if (step.tool !== "create_escalation") continue;
    const result = step.result as { pending_action_id?: string };
    if (!result.pending_action_id) continue;
    const input = step.input as {
      kind: string;
      reason: string;
      proposed_action: string;
      order_id?: string;
      ticket_id?: string;
    };
    actions.push({
      id: result.pending_action_id,
      kind: input.kind,
      reason: input.reason,
      proposed_action: input.proposed_action,
      order_id: input.order_id,
      ticket_id: input.ticket_id,
      status: "pending",
    });
  }
  return actions;
}
