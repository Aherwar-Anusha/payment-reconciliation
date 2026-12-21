"""One function per exception type. Each takes cleaned tables (money in paise) and
returns rows with the columns: issue_type, order_id, payment_id, amount, explanation.
Amounts are converted to rupees only when the CSV is written (see reconcile.py)."""
import pandas as pd

COLUMNS = ["issue_type", "order_id", "payment_id", "amount", "explanation"]


def _rows(df, issue_type, order_id, payment_id, amount, explanation):
    """Small helper so every check builds its output the same way."""
    out = pd.DataFrame({
        "issue_type": issue_type,
        "order_id": order_id,
        "payment_id": payment_id,
        "amount": amount,
        "explanation": explanation,
    }, index=df.index)
    return out[COLUMNS]


def _in_period(payments, period_end):
    """Payments inside the month being reconciled (IST). The Razorpay export is cut in UTC,
    so it spills a few hours into the next IST month; those belong to next month's run."""
    return payments[payments["paid_at"] < period_end]


def find_duplicate_payments(payments, period_end):
    ok = _in_period(payments, period_end)
    ok = ok[ok["status"] == "success"].sort_values("paid_at")
    ok = ok.assign(nth=ok.groupby("order_id").cumcount())      # 0 = first charge, 1+ = repeats
    extra = ok[ok["nth"] >= 1]
    return _rows(extra, "DUPLICATE_PAYMENT", extra["order_id"], extra["payment_id"], extra["amount"],
                 "Order was charged more than once; this is a repeat charge on " + extra["gateway"] + ".")


def find_paid_without_payment(orders, payments):
    ok_ids = set(payments.loc[payments["status"] == "success", "order_id"])
    paid = orders[(orders["payment_method"] == "prepaid") &
                  (orders["financial_status"].isin(["paid", "partially_refunded", "refunded"]))]
    bad = paid[~paid["order_id"].isin(ok_ids)]
    return _rows(bad, "PAID_WITHOUT_PAYMENT", bad["order_id"], "", bad["total"],
                 "Store marks this prepaid order as paid but no successful gateway payment exists.")


def find_payment_without_order(orders, payments, period_end):
    ok = _in_period(payments, period_end)
    ok = ok[(ok["status"] == "success") & (~ok["order_id"].isin(orders["order_id"]))]
    return _rows(ok, "PAYMENT_WITHOUT_ORDER", ok["order_id"], ok["payment_id"], ok["amount"],
                 "A successful " + ok["gateway"] + " payment refers to an order that is not in the store.")


def find_amount_mismatch(orders, payments, period_end):
    ok = _in_period(payments, period_end)
    ok = ok[ok["status"] == "success"].sort_values("paid_at").drop_duplicates("order_id")  # first payment only
    m = ok.merge(orders[["order_id", "total"]], on="order_id")
    bad = m[m["amount"] != m["total"]]
    diff = (bad["amount"] - bad["total"]).abs()
    return _rows(bad, "AMOUNT_MISMATCH", bad["order_id"], bad["payment_id"], diff,
                 "Customer paid a different amount than the order total (difference shown).")


def find_not_settled(payments, settlements, period_end):
    ok = _in_period(payments, period_end)
    ok = ok[ok["status"] == "success"]
    settled_ids = set(settlements.loc[settlements["kind"] == "payment", "entity_id"])
    bad = ok[~ok["payment_id"].isin(settled_ids)]
    return _rows(bad, "PAYMENT_NOT_SETTLED", bad["order_id"], bad["payment_id"], bad["amount"],
                 "Payment was captured but never appeared in any " + bad["gateway"] + " settlement.")


def find_failed_refunds(refunds):
    bad = refunds[refunds["status"] == "failed"]
    return _rows(bad, "REFUND_FAILED", bad["order_id"], bad["payment_id"], bad["amount"],
                 "Refund " + bad["refund_id"] + " failed, so the customer has not been paid back.")


def _batches(settlements):
    """One row per payout batch (one bank transfer): the net amount we expect in the bank."""
    return settlements.groupby("utr").agg(net=("net", "sum"), gateway=("gateway", "first"),
                                          settlement_id=("settlement_id", "first")).reset_index()


def find_bank_problems(settlements, bank):
    credits = bank[bank["credit"] > 0].groupby("ref")["credit"].sum()
    b = _batches(settlements)
    b = b[b["net"] > 0]                      # a batch with nothing to pay out has no bank transfer
    b["bank"] = b["utr"].map(credits)
    missing = b[b["bank"].isna()]
    short = b[b["bank"].notna() & (b["bank"] != b["net"])]
    out1 = _rows(missing, "SETTLEMENT_NOT_IN_BANK", "", missing["settlement_id"], missing["net"],
                 missing["gateway"].str.capitalize() + " settlement " + missing["utr"] + " has no matching credit in the bank statement.")
    diff = (short["net"] - short["bank"]).abs()
    out2 = _rows(short, "BANK_CREDIT_MISMATCH", "", short["settlement_id"], diff,
                 "Bank credited a different amount than the settlement batch " + short["utr"] + " (difference shown).")
    return pd.concat([out1, out2])


def find_cod_short(cod):
    bad = cod[cod["remitted_amount"] < cod["cod_collected"]]
    diff = bad["cod_collected"] - bad["remitted_amount"]
    return _rows(bad, "COD_SHORT_REMITTANCE", bad["order_id"], bad["awb"], diff,
                 bad["courier"] + " remitted less cash than it collected (shortfall shown).")


def find_cod_overdue(orders, cod, as_of):
    delivered = orders[(orders["payment_method"] == "cod") & (orders["delivery_status"] == "delivered")]
    never = delivered[~delivered["order_id"].isin(cod["order_id"])]
    due = never["delivered_at"].dt.tz_localize(None) + pd.Timedelta(days=10)
    late = never[due < as_of]
    return _rows(late, "COD_NOT_REMITTED", late["order_id"], "", late["total"],
                 "COD order was delivered over 10 days ago but no courier remittance has arrived.")
