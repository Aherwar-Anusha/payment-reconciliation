"""Run every check on the files in DATA_DIR and produce the exceptions table."""
import pandas as pd
from app import loaders as L
from app import exceptions as X


def run_all():
    orders, payments = L.load_orders(), L.load_payments()
    settlements, refunds = L.load_settlements(), L.load_refunds()
    cod, bank = L.load_cod(), L.load_bank()

    # The month being reconciled ends where the last order was placed (works for any month's files)
    period_end = orders["created_at"].max().normalize() + pd.Timedelta(days=1)
    as_of = bank["date"].max()                  # "today" for overdue checks = latest date in the files

    parts = [
        X.find_duplicate_payments(payments, period_end),
        X.find_paid_without_payment(orders, payments),
        X.find_payment_without_order(orders, payments, period_end),
        X.find_amount_mismatch(orders, payments, period_end),
        X.find_not_settled(payments, settlements, period_end),
        X.find_failed_refunds(refunds),
        X.find_bank_problems(settlements, bank),
        X.find_cod_short(cod),
        X.find_cod_overdue(orders, cod, as_of),
    ]
    result = pd.concat(parts, ignore_index=True)
    result["amount"] = (result["amount"] / 100).round(2)          # paise -> rupees for the report
    return result.sort_values("amount", ascending=False, ignore_index=True)   # biggest money first


if __name__ == "__main__":
    import os
    result = run_all()
    os.makedirs("output", exist_ok=True)
    result.to_csv("output/exceptions.csv", index=False)
    print(result.groupby("issue_type")["amount"].agg(["count", "sum"]))
    print("total rows:", len(result))
