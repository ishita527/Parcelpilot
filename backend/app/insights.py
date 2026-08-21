"""Problem 1: Proactive Issue Detection.

Deterministic, rule-based aggregation over tickets/orders — deliberately
not LLM-driven, so the flags themselves are reproducible and auditable.
Reuses business_rules.py so severity/SLA logic stays in one place.
"""
from __future__ import annotations

from app import business_rules, data_store
from app.config import SNAPSHOT_TIME

_KNOWN_ISSUE_KEYWORDS = {
    "KI-208": {
        "title": "Bulk Upload failures on large CSVs (Investigating)",
        "keywords": ["bulk upload", "csv"],
    },
    "KI-211": {
        "title": "SwiftShip pickup webhook delay, up to 20 minutes (Monitoring)",
        "keywords": ["swiftship", "still shows booked", "webhook", "pickup"],
    },
}

_SECURITY_KEYWORDS = ["api key", "credential", "security incident", "exposure", "exposed"]


def _text(ticket: dict) -> str:
    return f"{ticket.get('subject', '')} {ticket.get('description', '')}".lower()


def build_insights(now=SNAPSHOT_TIME) -> dict:
    accounts_by_id = {a["account_id"]: a for a in data_store.all_accounts()}
    tickets = [t for t in data_store.all_tickets() if t["status"] == "open"]

    sla_flags = []
    security_flags = []
    known_issue_clusters: dict[str, list[dict]] = {k: [] for k in _KNOWN_ISSUE_KEYWORDS}
    webhook_delay_watch = []

    for t in tickets:
        account = accounts_by_id.get(t["account_id"], {})
        status = business_rules.sla_status(
            account_id=t["account_id"],
            plan=account.get("plan", "Standard"),
            subject=t["subject"],
            description=t["description"],
            created_at=t["created_at"],
            now=now,
        )
        entry = {
            "ticket_id": t["ticket_id"],
            "account_id": t["account_id"],
            "account_name": account.get("account_name"),
            "subject": t["subject"],
            "severity": status.severity,
            "severity_rationale": status.severity_rationale,
            "sla_source": status.target.source,
            "minutes_to_deadline": round(status.minutes_to_deadline, 1),
            "breached": status.breached,
        }
        if status.breached or status.minutes_to_deadline < 60:
            sla_flags.append(entry)

        text = _text(t)
        if any(kw in text for kw in _SECURITY_KEYWORDS):
            security_flags.append({
                "ticket_id": t["ticket_id"],
                "account_id": t["account_id"],
                "account_name": account.get("account_name"),
                "subject": t["subject"],
                "rationale": "Security/credential-exposure keywords detected — treat as P1 per "
                "Support Policy v3 s2 regardless of SLA timer.",
            })

        for ki_id, meta in _KNOWN_ISSUE_KEYWORDS.items():
            if any(kw in text for kw in meta["keywords"]):
                known_issue_clusters[ki_id].append({
                    "ticket_id": t["ticket_id"],
                    "account_id": t["account_id"],
                    "account_name": account.get("account_name"),
                    "subject": t["subject"],
                })

    # KI-211 special case: a ticket referencing SwiftShip/BOOKED-after-pickup should NOT be
    # auto-treated as a new incident if it falls inside the known 20-minute webhook delay
    # window — flag it as "watch, likely known-issue" rather than an urgent anomaly.
    for entry in known_issue_clusters.get("KI-211", []):
        webhook_delay_watch.append({
            **entry,
            "note": "Matches KI-211 (SwiftShip webhook can lag up to 20 minutes). Verify carrier "
            "status before treating as a new incident; do not double-count as an SLA breach "
            "purely on this symptom.",
        })

    recurring = [
        {
            "known_issue_id": ki_id,
            "title": meta["title"],
            "affected_tickets": known_issue_clusters[ki_id],
            "affected_accounts": sorted({e["account_id"] for e in known_issue_clusters[ki_id]}),
            "cross_customer": len({e["account_id"] for e in known_issue_clusters[ki_id]}) > 1,
        }
        for ki_id, meta in _KNOWN_ISSUE_KEYWORDS.items()
        if known_issue_clusters[ki_id]
    ]

    return {
        "generated_at": now.isoformat(),
        "open_ticket_count": len(tickets),
        "sla_risk": sorted(sla_flags, key=lambda e: e["minutes_to_deadline"]),
        "security_flags": security_flags,
        "recurring_issue_clusters": recurring,
        "webhook_delay_watch": webhook_delay_watch,
    }
