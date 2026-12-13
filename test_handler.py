"""test_handler.py – pytest suite for handler.py"""
import decimal
import math
import pytest
from handler import execute_action, handle_webhook

# --------------------------------------------------------------------------- #
# Fixtures
# --------------------------------------------------------------------------- #
DEFAULT_PAYLOAD = {
    "base_monthly_revenue": 2_500_000,
    "growth_rate_pct": 5.5,
    "churn_rate_pct": 2.1,
    "cogs_margin_pct": 65.0,
    "scenario_type": "aggressive_expansion",
    "time_horizon_months": 12,
    "include_tax_impact": True,
}

TENANT_CTX = {"access_token": None}


# --------------------------------------------------------------------------- #
# 1) Primary action – simulate_revenue_scenario with default payload
# --------------------------------------------------------------------------- #
def test_simulate_revenue_scenario_default_payload():
    result = execute_action("simulate_revenue_scenario", DEFAULT_PAYLOAD, TENANT_CTX)

    assert result["status"] == "success"
    assert result["scenario"] == "aggressive_expansion"
    assert result["time_horizon_months"] == 12
    assert len(result["monthly_revenue"]) == 12
    assert len(result["monthly_gross_profit"]) == 12

    # Verify numeric invariants
    base = decimal.Decimal("2500000")
    growth = decimal.Decimal("5.5") / 100
    churn = decimal.Decimal("2.1") / 100
    cogs = decimal.Decimal("65.0") / 100
    tax = decimal.Decimal("0.15")

    expected_rev = []
    expected_gp = []
    for m in range(1, 13):
        factor = (1 + growth) ** m
        churn_factor = (1 - churn) ** m
        rev = base * factor * churn_factor
        expected_rev.append(float(rev))
        gp = rev - rev * cogs - rev * tax
        expected_gp.append(float(gp))

    for i in range(12):
        assert math.isclose(result["monthly_revenue"][i], expected_rev[i], rel_tol=1e-9)
        assert math.isclose(result["monthly_gross_profit"][i], expected_gp[i], rel_tol=1e-9)

    total_rev = sum(expected_rev)
    total_gp = sum(expected_gp)
    assert math.isclose(result["total_revenue"], total_rev, rel_tol=1e-9)
    assert math.isclose(result["total_gross_profit"], total_gp, rel_tol=1e-9)
    assert math.isclose(result["average_monthly_revenue"], total_rev / 12, rel_tol=1e-9)
    assert math.isclose(result["average_monthly_gross_profit"], total_gp / 12, rel_tol=1e-9)


# --------------------------------------------------------------------------- #
# 2) Secondary actions – generate_board_summary & export_whatsapp_insight
# --------------------------------------------------------------------------- #
def test_secondary_actions_edge_case_values():
    edge_payload = {
        "base_monthly_revenue": 100_000,
        "growth_rate_pct": 0.0,
        "churn_rate_pct": 10.0,
        "cogs_margin_pct": 80.0,
        "scenario_type": "conservative_growth",
        "time_horizon_months": 3,
        "include_tax_impact": False,
    }

    # generate_board_summary
    summary = execute_action("generate_board_summary", edge_payload, TENANT_CTX)
    assert summary["status"] == "success"
    assert summary["scenario"] == "conservative_growth"
    assert summary["time_horizon_months"] == 3
    assert summary["churn_rate_pct"] == 10.0
    assert summary["growth_rate_pct"] == 0.0
    assert summary["cogs_margin_pct"] == 80.0
    assert summary["total_revenue"] > 0
    assert summary["gross_margin_pct"] > 0
    assert summary["gross_margin_pct"] < 100

    # export_whatsapp_insight
    insight = execute_action("export_whatsapp_insight", edge_payload, TENANT_CTX)
    assert insight["status"] == "success"
    msg = insight["whatsapp_message"]
    assert "Revenue Forecast" in msg
    assert "conservative_growth" in msg
    assert "Growth: 0.0%" in msg
    assert "Churn: 10.0%" in msg


# --------------------------------------------------------------------------- #
# 3) handle_webhook – realistic BigQuery data event
# --------------------------------------------------------------------------- #
def test_handle_webhook_bigquery_data_event():
    event_type = "invoice.payment_failed"
    webhook_payload = {
        "current_revenue": 1_800_000,
        "invoice_id": "INV-2024-0042",
        "amount_due": 45_000.00,
        "currency": "USD",
    }
    tenant_ctx = {"access_token": None}

    response = handle_webhook(event_type, webhook_payload, tenant_ctx)

    assert response["handled"] is True
    assert response["event_type"] == event_type
    assert response["status"] == "success"
    assert response["scenario"] == "revenue_drop"
    assert response["time_horizon_months"] == 6
    assert len(response["monthly_revenue"]) == 6
    assert response["total_revenue"] > 0
    assert response["average_monthly_revenue"] > 0


# --------------------------------------------------------------------------- #
# 4) Boundary / zero / invalid value resilience
# --------------------------------------------------------------------------- #
def test_boundary_and_invalid_values():
    # Zero revenue
    zero_payload = {
        "base_monthly_revenue": 0,
        "growth_rate_pct": 5.0,
        "churn_rate_pct": 0.0,
        "cogs_margin_pct": 50.0,
        "scenario_type": "aggressive_expansion",
        "time_horizon_months": 6,
        "include_tax_impact": False,
    }
    result = execute_action("simulate_revenue_scenario", zero_payload, TENANT_CTX)
    assert result["status"] == "success"
    assert result["total_revenue"] == 0.0
    assert result["average_monthly_revenue"] == 0.0

    # Missing required key
    missing_key_payload = {k: v for k, v in DEFAULT_PAYLOAD.items() if k != "scenario_type"}
    with pytest.raises(ValueError, match="Invalid or missing payload key: scenario_type"):
        execute_action("simulate_revenue_scenario", missing_key_payload, TENANT_CTX)

    # Wrong type for time_horizon_months
    wrong_type_payload = dict(DEFAULT_PAYLOAD)
    wrong_type_payload["time_horizon_months"] = "twelve"
    with pytest.raises(ValueError, match="Invalid or missing payload key: time_horizon_months"):
        execute_action("simulate_revenue_scenario", wrong_type_payload, TENANT_CTX)

    # Unknown action
    with pytest.raises(ValueError, match="Unknown action: bogus_action"):
        execute_action("bogus_action", DEFAULT_PAYLOAD, TENANT_CTX)

    # Webhook with unhandled event type
    resp = handle_webhook("unknown.event", {}, TENANT_CTX)
    assert resp["handled"] is False
    assert resp["event_type"] == "unknown.event"

    # Webhook orders/paid with invalid payload falls back to defaults
    bad_order_payload = {"foo": "bar"}
    resp2 = handle_webhook("orders/paid", bad_order_payload, TENANT_CTX)
    assert resp2["handled"] is True
    assert resp2["status"] == "success"
    assert resp2["scenario"] == "aggressive_expansion"
    assert resp2["time_horizon_months"] == 12