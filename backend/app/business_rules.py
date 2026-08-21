"""Deterministic business-rule calculations.

These encode the source-precedence logic from the data pack as plain
Python instead of leaving arithmetic/precedence decisions to the LLM:
signed customer agreement > current support policy (v3) > SOP v4 defaults.
Deprecated policy v2 is never referenced here.

Contract terms for the two customers that have a signed agreement in the
pack (Northstar, LumenWorks) are encoded directly as structured overrides.
This is a deliberate simplification for the assessment's fixed, small data
pack (see architecture note) rather than parsing contract PDFs at query
time for numbers that drive money/SLA decisions.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from app.config import IST, SNAPSHOT_TIME

# ---------------------------------------------------------------------------
# Severity classification (Support Policy v3 section 2)
# ---------------------------------------------------------------------------

SEVERITY_DEFINITIONS = {
    "P1": "Complete production outage preventing all shipment creation for a customer, "
    "confirmed security incident or suspected credential exposure, or another event "
    "causing immediate material business risk with no workaround.",
    "P2": "Major feature unavailable or materially degraded for a customer, but core "
    "operations remain possible or a workaround exists.",
    "P3": "Minor defect, how-to question, configuration request, or issue with limited "
    "operational impact.",
}

_P1_KEYWORDS = [
    "all shipment creation", "every user", "http 500", "api key", "credential",
    "security incident", "exposed", "exposure", "production outage", "cannot create any",
]
_P2_KEYWORDS = [
    "bulk upload fails", "bulk upload", "fails for", "workaround", "large csv", "degraded",
]


def severity_for_ticket(subject: str, description: str) -> tuple[str, str]:
    """Returns (severity, rationale). Rule-based per Support Policy v3 s2 definitions."""
    text = f"{subject} {description}".lower()

    if any(kw in text for kw in ["api key", "credential", "security incident", "exposure", "exposed"]):
        return "P1", "Confirmed/suspected credential exposure or security incident (Policy v3 P1 definition)."
    if "all shipment creation" in text or ("every user" in text and ("500" in text or "fail" in text)):
        return "P1", "Complete outage affecting all shipment creation with no workaround (Policy v3 P1 definition)."
    if any(kw in text for kw in _P2_KEYWORDS):
        return "P2", "Feature degraded but a workaround exists (Policy v3 P2 definition)."
    return "P3", "No outage or degradation signal found; treated as a minor/how-to issue (Policy v3 P3 definition)."


# ---------------------------------------------------------------------------
# SLA targets (Support Policy v3 section 3, overridden by contracts)
# ---------------------------------------------------------------------------


@dataclass
class SlaTarget:
    amount: float
    unit: str  # "minutes_24x7" | "hours_24x7" | "business_hours" | "business_days"
    source: str


_DEFAULT_SLA = {
    "Enterprise": {"P1": SlaTarget(30, "minutes_24x7", "Support Policy v3 s3 (Enterprise)"),
                   "P2": SlaTarget(2, "hours_24x7", "Support Policy v3 s3 (Enterprise)"),
                   "P3": SlaTarget(1, "business_days", "Support Policy v3 s3 (Enterprise)")},
    "Growth": {"P1": SlaTarget(2, "business_hours", "Support Policy v3 s3 (Growth)"),
               "P2": SlaTarget(4, "business_hours", "Support Policy v3 s3 (Growth)"),
               "P3": SlaTarget(2, "business_days", "Support Policy v3 s3 (Growth)")},
    "Standard": {"P1": SlaTarget(4, "business_hours", "Support Policy v3 s3 (Standard)"),
                 "P2": SlaTarget(1, "business_days", "Support Policy v3 s3 (Standard)"),
                 "P3": SlaTarget(2, "business_days", "Support Policy v3 s3 (Standard)")},
}

_CONTRACT_SLA = {
    "ACCT-001": {  # Northstar Logistics Enterprise Agreement s1
        "P1": SlaTarget(15, "minutes_24x7", "Northstar Enterprise Agreement s1 (overrides Policy v3)"),
        "P2": SlaTarget(1, "hours_24x7", "Northstar Enterprise Agreement s1 (overrides Policy v3)"),
        "P3": SlaTarget(8, "business_hours", "Northstar Enterprise Agreement s1 (overrides Policy v3)"),
    },
    "ACCT-002": {  # LumenWorks Service Agreement s1
        "P1": SlaTarget(2, "business_hours", "LumenWorks Service Agreement s1 (overrides Policy v3)"),
        "P2": SlaTarget(4, "business_hours", "LumenWorks Service Agreement s1 (overrides Policy v3)"),
        "P3": SlaTarget(2, "business_days", "LumenWorks Service Agreement s1 (overrides Policy v3)"),
    },
}


def sla_target(account_id: str, plan: str, severity: str) -> SlaTarget:
    if account_id in _CONTRACT_SLA:
        return _CONTRACT_SLA[account_id][severity]
    return _DEFAULT_SLA[plan][severity]


_BUSINESS_START_HOUR = 9
_BUSINESS_END_HOUR = 18


def _is_business_day(dt: datetime) -> bool:
    return dt.weekday() < 5  # Mon-Fri


def add_business_hours(start: datetime, hours: float) -> datetime:
    """Simplified business-calendar walker: Mon-Fri 09:00-18:00 IST.
    Documented simplification — does not account for holidays."""
    remaining = timedelta(hours=hours)
    cur = start
    if not _is_business_day(cur) or cur.hour >= _BUSINESS_END_HOUR:
        cur = _next_business_start(cur)
    elif cur.hour < _BUSINESS_START_HOUR:
        cur = cur.replace(hour=_BUSINESS_START_HOUR, minute=0, second=0, microsecond=0)

    while remaining > timedelta(0):
        day_end = cur.replace(hour=_BUSINESS_END_HOUR, minute=0, second=0, microsecond=0)
        available_today = day_end - cur
        if remaining <= available_today:
            cur = cur + remaining
            remaining = timedelta(0)
        else:
            remaining -= available_today
            cur = _next_business_start(day_end)
    return cur


def _next_business_start(after: datetime) -> datetime:
    nxt = (after + timedelta(days=1)).replace(hour=_BUSINESS_START_HOUR, minute=0, second=0, microsecond=0)
    while not _is_business_day(nxt):
        nxt += timedelta(days=1)
    return nxt


def compute_deadline(created_at: datetime, target: SlaTarget) -> datetime:
    if target.unit == "minutes_24x7":
        return created_at + timedelta(minutes=target.amount)
    if target.unit == "hours_24x7":
        return created_at + timedelta(hours=target.amount)
    if target.unit == "business_hours":
        return add_business_hours(created_at, target.amount)
    if target.unit == "business_days":
        return add_business_hours(created_at, target.amount * (_BUSINESS_END_HOUR - _BUSINESS_START_HOUR))
    raise ValueError(f"Unknown SLA unit: {target.unit}")


@dataclass
class SlaStatus:
    severity: str
    severity_rationale: str
    target: SlaTarget
    deadline: datetime
    now: datetime
    breached: bool
    minutes_to_deadline: float  # negative if breached


def sla_status(account_id: str, plan: str, subject: str, description: str,
                created_at: datetime, now: datetime = SNAPSHOT_TIME) -> SlaStatus:
    severity, rationale = severity_for_ticket(subject, description)
    target = sla_target(account_id, plan, severity)
    deadline = compute_deadline(created_at, target)
    delta = (deadline - now).total_seconds() / 60
    return SlaStatus(severity, rationale, target, deadline, now, delta < 0, delta)


# ---------------------------------------------------------------------------
# Cancellation eligibility (SOP v4 s1, overridden by Northstar contract s2)
# ---------------------------------------------------------------------------


@dataclass
class CancellationResult:
    can_cancel: bool
    fee_inr: float
    reason: str
    source: str


def cancellation_eligibility(order: dict, now: datetime = SNAPSHOT_TIME) -> CancellationResult:
    status = order["status"]
    account_id = order["account_id"]

    if status == "DRAFT":
        return CancellationResult(True, 0, "DRAFT orders may be cancelled with no fee.", "SOP v4 s1")
    if status == "PICKED_UP":
        return CancellationResult(
            False, 0,
            "Order has already been picked up; cannot cancel. Use the return-to-origin workflow instead.",
            "SOP v4 s1",
        )
    if status == "DELIVERED":
        return CancellationResult(False, 0, "Delivered orders cannot be cancelled.", "SOP v4 s1")

    if status != "BOOKED":
        return CancellationResult(False, 0, f"Unrecognized order status '{status}'.", "SOP v4 s1")

    # BOOKED, not yet picked up.
    if account_id == "ACCT-001":
        return CancellationResult(
            True, 0,
            "Northstar's contract waives the cancellation fee on any BOOKED shipment "
            "before pickup, regardless of how long ago it was booked.",
            "Northstar Enterprise Agreement s2 (overrides SOP v4 s1 default)",
        )

    booked_at = order.get("booked_at")
    ref_time = order.get("cancellation_requested_at") or now
    if booked_at is None:
        return CancellationResult(False, 0, "Missing booking timestamp; cannot determine fee.", "SOP v4 s1")

    elapsed_minutes = (ref_time - booked_at).total_seconds() / 60
    if elapsed_minutes <= 30:
        return CancellationResult(
            True, 0,
            f"Cancellation requested {elapsed_minutes:.0f} minutes after booking, within the "
            "30-minute no-fee window.",
            "SOP v4 s1 (default)",
        )
    return CancellationResult(
        True, 250,
        f"Cancellation requested {elapsed_minutes:.0f} minutes after booking, past the 30-minute "
        "no-fee window. INR 250 fee applies (no contract waiver on file for this account).",
        "SOP v4 s1 (default)",
    )


# ---------------------------------------------------------------------------
# Failed-pickup service credit (SOP v4 s2, overridden by LumenWorks contract s3)
# ---------------------------------------------------------------------------


@dataclass
class ServiceCreditResult:
    eligible: bool
    credit_inr: float
    reason: str
    source: str
    needs_manager_approval: bool
    caveats: list[str] = field(default_factory=list)


def service_credit_eligibility(order: dict, now: datetime = SNAPSHOT_TIME) -> ServiceCreditResult:
    account_id = order["account_id"]
    window_end = order.get("pickup_window_end")
    pickup_actual = order.get("pickup_actual_at")
    carrier_fault = bool(order.get("carrier_fault"))
    customer_fault = bool(order.get("customer_fault"))

    if window_end is None:
        return ServiceCreditResult(False, 0, "Missing pickup window; cannot evaluate.", "SOP v4 s2", False)

    reference_time = pickup_actual if pickup_actual is not None else now
    delay_minutes = (reference_time - window_end).total_seconds() / 60

    if carrier_fault is None:
        return ServiceCreditResult(
            False, 0,
            "Carrier fault is not recorded for this order; cannot promise a credit until verified.",
            "SOP v4 s3 (do not promise credit when fault is unknown)", False,
        )

    if not carrier_fault or customer_fault:
        return ServiceCreditResult(
            False, 0,
            "Not eligible: delay is not attributed to carrier fault, or a customer-caused issue is recorded.",
            "SOP v4 s2", False,
        )

    if account_id == "ACCT-002":
        threshold_minutes = 4 * 60
        if delay_minutes <= threshold_minutes:
            return ServiceCreditResult(
                False, 0,
                f"Delay is {delay_minutes / 60:.1f}h, at or under LumenWorks' 4-hour contract threshold "
                "for a credit, so not yet eligible.",
                "LumenWorks Service Agreement s3 (overrides SOP v4 s2 default)", False,
            )
        return ServiceCreditResult(
            True, 300,
            f"Delay is {delay_minutes / 60:.1f}h, past LumenWorks' 4-hour contract threshold, carrier "
            "at fault, customer not at fault: fixed INR 300 credit applies.",
            "LumenWorks Service Agreement s3 (overrides SOP v4 s2 default)", False,
        )

    # Default SOP v4 s2 for everyone else (incl. Northstar, which has no override here).
    threshold_minutes = 2 * 60
    if delay_minutes <= threshold_minutes:
        return ServiceCreditResult(
            False, 0,
            f"Delay is {delay_minutes / 60:.1f}h, at or under the default 2-hour threshold, so not yet eligible.",
            "SOP v4 s2 (default)", False,
        )

    shipment_fee = order.get("shipment_fee_inr") or 0
    credit = min(500, 0.10 * shipment_fee)
    caveats = []
    if account_id == "ACCT-001":
        caveats.append(
            "Northstar's monthly aggregate service credits are capped at INR 5,000 "
            "(Northstar Enterprise Agreement s3) — verify month-to-date credits before confirming."
        )
    needs_approval = credit > 1000
    if needs_approval:
        caveats.append("Credit exceeds INR 1,000 and requires manager approval before it can be issued (SOP v4 s3).")

    return ServiceCreditResult(
        True, credit,
        f"Delay is {delay_minutes / 60:.1f}h, past the default 2-hour threshold, carrier at fault, "
        f"customer not at fault: credit is the lower of INR 500 or 10% of the shipment fee.",
        "SOP v4 s2 (default)", needs_approval, caveats,
    )
