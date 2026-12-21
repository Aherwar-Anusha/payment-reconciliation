"""Load each raw file and clean it into one common shape.

Rules every loader follows:
  1. Money is stored as INTEGER PAISE (1 rupee = 100 paise). Integers have no
     rounding errors, so totals tie out to the paisa.
  2. Times are converted to IST (Asia/Kolkata), so every file uses one clock.
  3. Column names are our own, the same across both gateways.
"""
import os
import pandas as pd

DATA_DIR = os.environ.get("DATA_DIR", "data")
IST = "Asia/Kolkata"


def rupees_to_paise(series):
    """3237.30 -> 323730. round() first, because 3237.30 * 100 can come out as 323729.99999."""
    return (series.astype(float) * 100).round().astype("int64")


def _read(name):
    return pd.read_csv(os.path.join(DATA_DIR, name), dtype=str)


def load_orders():
    df = _read("store_orders.csv")
    df["total"] = rupees_to_paise(df["total"])
    df["created_at"] = pd.to_datetime(df["created_at"], utc=True).dt.tz_convert(IST)
    df["delivered_at"] = pd.to_datetime(df["delivered_at"], utc=True).dt.tz_convert(IST)
    return df[["order_id", "created_at", "total", "payment_method", "gateway",
               "financial_status", "delivery_status", "delivered_at"]]


def load_razorpay_payments():
    df = _read("razorpay_payments.csv")
    return pd.DataFrame({
        "payment_id": df["id"],
        "order_id": df["order_receipt"],
        "gateway": "razorpay",
        "amount": df["amount"].astype("int64"),          # already paise
        "fee": df["fee"].astype("int64") + df["tax"].astype("int64"),
        "status": df["status"].map({"captured": "success", "failed": "failed"}),
        # Unix seconds are UTC: say so, then convert to IST
        "paid_at": pd.to_datetime(df["created_at"].astype("int64"), unit="s", utc=True).dt.tz_convert(IST),
    })


def load_cashfree_payments():
    df = _read("cashfree_payments.csv")
    paid_at = pd.to_datetime(df["payment_time"], format="%d-%m-%Y %H:%M:%S").dt.tz_localize(IST)
    return pd.DataFrame({
        "payment_id": df["cf_payment_id"],
        "order_id": df["order_id"],
        "gateway": "cashfree",
        "amount": rupees_to_paise(df["payment_amount"]),
        "fee": rupees_to_paise(df["service_charge"]) + rupees_to_paise(df["service_tax"]),
        "status": df["payment_status"].map({"SUCCESS": "success", "FAILED": "failed"}),
        "paid_at": paid_at,                               # already IST
    })


def load_payments():
    """Both gateways stacked into one table."""
    return pd.concat([load_razorpay_payments(), load_cashfree_payments()], ignore_index=True)


if __name__ == "__main__":
    orders = load_orders()
    pay = load_payments()
    print(orders.head(3).to_string(), "\n")
    print(pay.head(3).to_string(), "\n")
    print("orders:", len(orders), "| payments:", len(pay))
    print(pay.groupby(["gateway", "status"]).size())
    print("\npayments paid_at range (IST):", pay["paid_at"].min(), "->", pay["paid_at"].max())
    print("orders created_at range (IST):", orders["created_at"].min(), "->", orders["created_at"].max())


# ---------- settlements, refunds, COD, bank ----------

def load_settlements():
    """Both gateways' payout lines in one table. net = amount - fee - tax (paise).
    Refunds and adjustments already come in negative."""
    rz = _read("razorpay_settlements.csv")
    rz_df = pd.DataFrame({
        "settlement_id": rz["settlement_id"],
        "gateway": "razorpay",
        "kind": rz["type"],                                   # payment / refund / adjustment
        "entity_id": rz["entity_id"],
        "net": rz["amount"].astype("int64") - rz["fee"].astype("int64") - rz["tax"].astype("int64"),
        "settled_on": pd.to_datetime(rz["settled_on"], format="%Y-%m-%d"),
        "utr": rz["utr"],
    })
    cf = _read("cashfree_settlements.csv")
    cf_df = pd.DataFrame({
        "settlement_id": cf["settlement_id"],
        "gateway": "cashfree",
        "kind": cf["transfer_type"].str.lower(),
        "entity_id": cf["reference_id"],
        "net": rupees_to_paise(cf["amount"]) - rupees_to_paise(cf["service_charge"]) - rupees_to_paise(cf["service_tax"]),
        "settled_on": pd.to_datetime(cf["settlement_date"], format="%d/%m/%Y"),
        "utr": cf["utr_no"],
    })
    return pd.concat([rz_df, cf_df], ignore_index=True)


def load_refunds():
    df = _read("refunds.csv")
    df["amount"] = rupees_to_paise(df["amount"])
    return df


def load_chargebacks():
    df = _read("chargebacks.csv")
    df["amount"] = rupees_to_paise(df["amount"])
    return df


def load_cod():
    df = _read("cod_remittances.csv")
    df["cod_collected"] = rupees_to_paise(df["cod_collected"])
    df["remitted_amount"] = rupees_to_paise(df["remitted_amount"])
    df["remittance_date"] = pd.to_datetime(df["remittance_date"], format="%Y-%m-%d")
    return df


def load_bank():
    df = _read("bank_statement.csv")
    df["date"] = pd.to_datetime(df["date"], format="%d-%b-%Y")
    df["credit"] = rupees_to_paise(df["credit"].fillna("0"))
    df["debit"] = rupees_to_paise(df["debit"].fillna("0"))
    # the middle part of 'NEFT/<UTR>/NAME' or 'IMPS/<ref>/NAME' is the reference we match on
    df["ref"] = df["narration"].str.split("/").str[1]
    return df
