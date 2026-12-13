#!/usr/bin/env python3
# handler.py
# BQML-Executive-Scenario-Blitz backend handler

import json
import math
import hashlib
import hmac
import re
import datetime
import decimal
import statistics
import urllib.parse
from typing import Dict, Any, List, Tuple, Optional

# --------------------------------------------------------------------------- #
# Checksum & HMAC helpers
# --------------------------------------------------------------------------- #
def mod11_checksum(number: str) -> int:
    """Return Mod‑11 checksum digit for a numeric string."""
    weights = list(range(2, 10))
    total = sum(int(d) * weights[i % len(weights)] for i, d in enumerate(reversed(number)))
    return (11 - (total % 11)) % 11


def crc16_ccitt(data: bytes, poly: int = 0x1021, init: int = 0xFFFF) -> int:
    """CRC‑16‑CCITT (XModem) checksum."""
    crc = init
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = (crc << 1) ^ poly if crc & 0x8000 else crc << 1
    return crc & 0xFFFF


def hmac_verify(message: bytes, key: bytes, digest: bytes) -> bool:
    """Verify HMAC‑SHA256 digest."""
    return hmac.compare_digest(
        hmac.new(key, message, hashlib.sha256).digest(),
        digest,
    )


# --------------------------------------------------------------------------- #
# Payload validation
# --------------------------------------------------------------------------- #
def _validate_payload(payload: Dict[str, Any]) -> None:
    """Raise ValueError if required keys are missing or of wrong type."""
    required: Dict[str, Tuple[type, ...]] = {
        "base_monthly_revenue": (int, float, decimal.Decimal),
        "growth_rate_pct": (int, float, decimal.Decimal),
        "churn_rate_pct": (int, float, decimal.Decimal),
        "cogs_margin_pct": (int, float, decimal.Decimal),
        "scenario_type": (str,),
        "time_horizon_months": (int,),
        "include_tax_impact": (bool,),
    }
    for key, types in required.items():
        if key not in payload or not isinstance(payload[key], types):
            raise ValueError(f"Invalid or missing payload key: {key}")


# --------------------------------------------------------------------------- #
# Core domain calculations
# --------------------------------------------------------------------------- #
def simulate_revenue_scenario(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Project revenue & gross profit over a horizon using growth & churn."""
    _validate_payload(payload)

    base = decimal.Decimal(str(payload["base_monthly_revenue"]))
    growth = decimal.Decimal(str(payload["growth_rate_pct"])) / 100
    churn = decimal.Decimal(str(payload["churn_rate_pct"])) / 100
    cogs_margin = decimal.Decimal(str(payload["cogs_margin_pct"])) / 100
    months = int(payload["time_horizon_months"])
    tax_impact = decimal.Decimal("0.15") if payload["include_tax_impact"] else decimal.Decimal("0")
    scenario = payload["scenario_type"]

    monthly_rev: List[decimal.Decimal] = []
    monthly_gp: List[decimal.Decimal] = []

    for m in range(1, months + 1):
        # growth factor per month
        if scenario == "aggressive_expansion":
            factor = (1 + growth) ** m
        elif scenario == "conservative_growth":
            factor = (1 + growth / 2) ** m
        else:
            factor = (1 + growth) ** m

        # churn applied multiplicatively to avoid negative revenue
        churn_factor = (1 - churn) ** m
        rev = base * factor * churn_factor
        monthly_rev.append(rev)

        cogs = rev * cogs_margin
        gp = rev - cogs - rev * tax_impact
        monthly_gp.append(gp)

    total_rev = sum(monthly_rev)
    total_gp = sum(monthly_gp)

    return {
        "monthly_revenue": [float(r) for r in monthly_rev],
        "monthly_gross_profit": [float(g) for g in monthly_gp],
        "total_revenue": float(total_rev),
        "average_monthly_revenue": float(total_rev / months) if months else 0.0,
        "total_gross_profit": float(total_gp),
        "average_monthly_gross_profit": float(total_gp / months) if months else 0.0,
        "scenario": scenario,
        "time_horizon_months": months,
    }


def generate_board_summary(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Create an executive‑ready summary from a revenue simulation."""
    _validate_payload(payload)
    sim = simulate_revenue_scenario(payload)

    total_rev = sim["total_revenue"]
    total_gp = sim["total_gross_profit"]
    gross_margin_pct = (total_gp / total_rev) * 100 if total_rev else 0.0

    return {
        "total_revenue": total_rev,
        "average_monthly_revenue": sim["average_monthly_revenue"],
        "gross_margin_pct": gross_margin_pct,
        "churn_rate_pct": payload["churn_rate_pct"],
        "growth_rate_pct": payload["growth_rate_pct"],
        "cogs_margin_pct": payload["cogs_margin_pct"],
        "time_horizon_months": sim["time_horizon_months"],
        "scenario": sim["scenario"],
    }


def export_whatsapp_insight(payload: Dict[str, Any]) -> str:
    """Render a concise WhatsApp‑friendly forecast message."""
    _validate_payload(payload)
    summary = generate_board_summary(payload)
    msg = (
        f"🚀 Revenue Forecast 🚀\n"
        f"Scenario: {summary['scenario']}\n"
        f"Total Revenue (12m): ${summary['total_revenue']:.2f}\n"
        f"Avg Monthly: ${summary['average_monthly_revenue']:.2f}\n"
        f"Gross Margin: {summary['gross_margin_pct']:.1f}%\n"
        f"Growth: {summary['growth_rate_pct']}% | Churn: {summary['churn_rate_pct']}%\n"
    )
    return msg


# --------------------------------------------------------------------------- #
# Action dispatcher
# --------------------------------------------------------------------------- #
def _maybe_bigquery_sync(tenant_ctx: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Return a sync descriptor only when httpx is importable and token exists."""
    token = tenant_ctx.get("access_token")
    if not token:
        return None
    try:
        import httpx  # noqa: F401
    except Exception:  # pragma: no cover
        return None
    return {
        "auth_header": {"Authorization": f"Bearer {token}"},
        "endpoint": "https://bigquery.googleapis.com/bigquery/v2/projects",
    }


def execute_action(action: str, payload: Dict[str, Any], tenant_ctx: Dict[str, Any]) -> Dict[str, Any]:
    """
    Execute a domain action and return a structured result.
    Supported actions: simulate_revenue_scenario, generate_board_summary, export_whatsapp_insight.
    """
    if action == "simulate_revenue_scenario":
        result = simulate_revenue_scenario(payload)
    elif action == "generate_board_summary":
        result = generate_board_summary(payload)
    elif action == "export_whatsapp_insight":
        result = {"whatsapp_message": export_whatsapp_insight(payload)}
    else:
        # Unknown actions fall back to a no‑op but still validate payload
        _validate_payload(payload)
        raise ValueError(f"Unknown action: {action}")

    sync = _maybe_bigquery_sync(tenant_ctx)
    if sync:
        result["bigquery_sync"] = sync

    result["status"] = "success"
    return result


# --------------------------------------------------------------------------- #
# Webhook handler
# --------------------------------------------------------------------------- #
def _default_simulation_from_event(event_payload: Dict[str, Any]) -> Dict[str, Any]:
    """Create a minimal payload for revenue‑drop simulations from webhook data."""
    return {
        "base_monthly_revenue": event_payload.get("current_revenue", 2_500_000),
        "growth_rate_pct": 0,
        "churn_rate_pct": 5,
        "cogs_margin_pct": 65,
        "scenario_type": "revenue_drop",
        "time_horizon_months": 6,
        "include_tax_impact": True,
    }


def handle_webhook(event_type: str, payload: Dict[str, Any], tenant_ctx: Dict[str, Any]) -> Dict[str, Any]:
    """
    Process BigQuery‑related webhook events, trigger appropriate actions,
    and return a deterministic response.
    """
    handled = False
    response: Dict[str, Any] = {"handled": False, "event_type": event_type}

    if event_type in {"invoice.payment_failed", "PAYMENT_OVERDUE"}:
        sim_payload = _default_simulation_from_event(payload)
        response.update(execute_action("simulate_revenue_scenario", sim_payload, tenant_ctx))
        handled = True
    elif event_type in {"orders/paid", "order.created"}:
        # Assume payload already matches the simulation schema; if not, fallback to defaults.
        try:
            response.update(execute_action("generate_board_summary", payload, tenant_ctx))
        except ValueError:
            # Use a safe default payload when validation fails
            response.update(
                execute_action(
                    "generate_board_summary",
                    {
                        "base_monthly_revenue": 2_500_000,
                        "growth_rate_pct": 5.5,
                        "churn_rate_pct": 2.1,
                        "cogs_margin_pct": 65.0,
                        "scenario_type": "aggressive_expansion",
                        "time_horizon_months": 12,
                        "include_tax_impact": True,
                    },
                    tenant_ctx,
                )
            )
        handled = True
    else:
        # No specific handling; return minimal acknowledgement.
        handled = False

    response["handled"] = handled
    return response


# --------------------------------------------------------------------------- #
# Exported symbols
# --------------------------------------------------------------------------- #
__all__ = [
    "execute_action",
    "handle_webhook",
    "simulate_revenue_scenario",
    "generate_board_summary",
    "export_whatsapp_insight",
    "mod11_checksum",
    "crc16_ccitt",
    "hmac_verify",
]