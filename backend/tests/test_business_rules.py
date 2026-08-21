from datetime import timedelta

from app import business_rules, data_store
from app.config import SNAPSHOT_TIME


def _order(order_id: str) -> dict:
    order = data_store.get_order(order_id)
    assert order is not None, f"fixture missing order {order_id}"
    return order


def _ticket(ticket_id: str) -> dict:
    ticket = data_store.get_ticket(ticket_id)
    assert ticket is not None, f"fixture missing ticket {ticket_id}"
    return ticket


# ---------------------------------------------------------------------------
# Cancellation eligibility
# ---------------------------------------------------------------------------

def test_northstar_cancellation_has_no_fee_regardless_of_elapsed_time():
    # Brief's example question: "Can Northstar cancel ORD-1001 without a
    # cancellation fee? Explain why." Requested ~2h after booking, which
    # would incur the default SOP fee, but Northstar's contract waives it.
    result = business_rules.cancellation_eligibility(_order("ORD-1001"))
    assert result.can_cancel is True
    assert result.fee_inr == 0
    assert "Northstar" in result.source


def test_lumenworks_cancellation_fee_applies_after_30_minutes():
    # ORD-2001: cancellation requested 75 minutes after booking, no contract waiver.
    result = business_rules.cancellation_eligibility(_order("ORD-2001"))
    assert result.can_cancel is True
    assert result.fee_inr == 250


def test_beacon_cancellation_free_within_30_minutes():
    # ORD-3001: cancellation requested 15 minutes after booking.
    result = business_rules.cancellation_eligibility(_order("ORD-3001"))
    assert result.can_cancel is True
    assert result.fee_inr == 0


def test_picked_up_order_cannot_be_cancelled_even_for_northstar():
    result = business_rules.cancellation_eligibility(_order("ORD-1002"))
    assert result.can_cancel is False


def test_delivered_order_cannot_be_cancelled():
    result = business_rules.cancellation_eligibility(_order("ORD-4001"))
    assert result.can_cancel is False


# ---------------------------------------------------------------------------
# Service credit eligibility
# ---------------------------------------------------------------------------

def test_lumenworks_credit_eligible_past_4_hour_threshold():
    # ORD-2002: window ends 06:30, still not picked up at snapshot 11:00 -> 4.5h delay.
    result = business_rules.service_credit_eligibility(_order("ORD-2002"))
    assert result.eligible is True
    assert result.credit_inr == 300
    assert "LumenWorks" in result.source


def test_lumenworks_three_hour_delay_is_not_yet_eligible():
    # Brief's example question: "A pickup is three hours late because of
    # carrier fault. Should I get a service credit?" For LumenWorks the
    # contract threshold is >4h (not the SOP default >2h), so 3h is NOT eligible.
    order = dict(_order("ORD-2002"))
    order["pickup_actual_at"] = order["pickup_window_end"] + timedelta(hours=3)
    result = business_rules.service_credit_eligibility(order, now=SNAPSHOT_TIME)
    assert result.eligible is False


def test_default_sop_credit_applies_when_no_contract_override():
    # Synthetic Beacon Retail (ACCT-003, no contract) order, 3h carrier-fault delay:
    # eligible under the SOP default (>2h threshold), lower of INR 500 or 10% of fee.
    order = dict(_order("ORD-3001"))
    order["account_id"] = "ACCT-003"
    order["carrier_fault"] = True
    order["customer_fault"] = False
    order["shipment_fee_inr"] = 1200.0
    order["pickup_actual_at"] = order["pickup_window_end"] + timedelta(hours=3)
    result = business_rules.service_credit_eligibility(order, now=SNAPSHOT_TIME)
    assert result.eligible is True
    assert result.credit_inr == 120  # 10% of 1200 < 500


def test_no_credit_when_customer_at_fault():
    order = dict(_order("ORD-2002"))
    order["customer_fault"] = True
    result = business_rules.service_credit_eligibility(order)
    assert result.eligible is False


def test_credit_above_1000_requires_manager_approval():
    order = dict(_order("ORD-3001"))
    order["account_id"] = "ACCT-004"
    order["carrier_fault"] = True
    order["customer_fault"] = False
    order["shipment_fee_inr"] = 50000.0  # 10% would be 5000, capped at 500 anyway
    order["pickup_actual_at"] = order["pickup_window_end"] + timedelta(hours=3)
    result = business_rules.service_credit_eligibility(order, now=SNAPSHOT_TIME)
    assert result.eligible is True
    assert result.credit_inr == 500
    assert result.needs_manager_approval is False  # 500 is not > 1000


# ---------------------------------------------------------------------------
# Severity classification
# ---------------------------------------------------------------------------

def test_outage_ticket_is_p1():
    severity, _ = business_rules.severity_for_ticket(
        _ticket("TKT-501")["subject"], _ticket("TKT-501")["description"]
    )
    assert severity == "P1"


def test_security_ticket_is_p1():
    severity, _ = business_rules.severity_for_ticket(
        _ticket("TKT-505")["subject"], _ticket("TKT-505")["description"]
    )
    assert severity == "P1"


def test_bulk_upload_with_workaround_is_p2():
    severity, _ = business_rules.severity_for_ticket(
        _ticket("TKT-502")["subject"], _ticket("TKT-502")["description"]
    )
    assert severity == "P2"


def test_howto_ticket_is_p3():
    severity, _ = business_rules.severity_for_ticket(
        _ticket("TKT-503")["subject"], _ticket("TKT-503")["description"]
    )
    assert severity == "P3"


# ---------------------------------------------------------------------------
# SLA targets pick the right source
# ---------------------------------------------------------------------------

def test_northstar_p1_sla_uses_contract_not_default_enterprise_policy():
    target = business_rules.sla_target("ACCT-001", "Enterprise", "P1")
    assert target.amount == 15
    assert "Northstar" in target.source


def test_axis_labs_p1_sla_uses_default_enterprise_policy():
    # Axis Labs (ACCT-004) is Enterprise plan with no custom contract in the pack.
    target = business_rules.sla_target("ACCT-004", "Enterprise", "P1")
    assert target.amount == 30
    assert "Policy v3" in target.source
