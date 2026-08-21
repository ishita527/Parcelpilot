"""Loads the supplied structured data pack (accounts/orders/tickets) once at
startup into read-only in-memory pandas DataFrames. This is the single
source of truth the tool layer queries against — nothing here is mutable
except the separate pending-actions store in actions_store.py.
"""
import os

import pandas as pd

from app.config import DATA_DIR, IST

_XLSX_PATH = os.path.join(DATA_DIR, "ParcelPilot_Assessment_Data.xlsx")

_DATETIME_COLUMNS = {
    "orders": [
        "booked_at",
        "pickup_window_start",
        "pickup_window_end",
        "pickup_actual_at",
        "cancellation_requested_at",
    ],
    "tickets": ["created_at", "last_customer_message_at"],
}


def _localize(series: pd.Series) -> pd.Series:
    dt = pd.to_datetime(series, errors="coerce")
    return dt.dt.tz_localize(IST)


def _load() -> dict[str, pd.DataFrame]:
    sheets = pd.read_excel(_XLSX_PATH, sheet_name=None)
    accounts = sheets["accounts"]
    orders = sheets["orders"]
    tickets = sheets["tickets"]

    for col in _DATETIME_COLUMNS["orders"]:
        orders[col] = _localize(orders[col])
    for col in _DATETIME_COLUMNS["tickets"]:
        tickets[col] = _localize(tickets[col])

    return {"accounts": accounts, "orders": orders, "tickets": tickets}


_TABLES = _load()

accounts_df: pd.DataFrame = _TABLES["accounts"]
orders_df: pd.DataFrame = _TABLES["orders"]
tickets_df: pd.DataFrame = _TABLES["tickets"]


def get_account(account_id: str) -> dict | None:
    rows = accounts_df[accounts_df["account_id"] == account_id]
    if rows.empty:
        return None
    return rows.iloc[0].to_dict()


def get_order(order_id: str) -> dict | None:
    rows = orders_df[orders_df["order_id"] == order_id]
    if rows.empty:
        return None
    return rows.iloc[0].to_dict()


def get_ticket(ticket_id: str) -> dict | None:
    rows = tickets_df[tickets_df["ticket_id"] == ticket_id]
    if rows.empty:
        return None
    return rows.iloc[0].to_dict()


def orders_for_account(account_id: str) -> list[dict]:
    rows = orders_df[orders_df["account_id"] == account_id]
    return rows.to_dict(orient="records")


def tickets_for_account(account_id: str) -> list[dict]:
    rows = tickets_df[tickets_df["account_id"] == account_id]
    return rows.to_dict(orient="records")


def all_accounts() -> list[dict]:
    return accounts_df.to_dict(orient="records")


def all_orders() -> list[dict]:
    return orders_df.to_dict(orient="records")


def all_tickets() -> list[dict]:
    return tickets_df.to_dict(orient="records")
