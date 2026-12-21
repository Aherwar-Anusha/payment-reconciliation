# BUILD_LOG: Payment reconciliation (Track 02)

## The problem, in my words
Finance has to prove that every order was paid, every rupee reached the bank, and every refund reached
the customer. Today they check by hand at month end, so problems surface weeks late. I designed for a
finance person who wants (a) a ranked list of exceptions with a reason, and (b) real-time webhook events
folded in, so they do not wait for month end.

## How the system works
```
 CSV files (9)  ->  loaders.py  ->  exceptions.py (9 checks)  ->  reconcile.py  ->  output/exceptions.csv
 (orders, 2 gateways,   clean to      one function per           runs all checks,     + /exceptions.csv, /summary
  settlements, refunds,  paise + IST   exception type             rupees, sorted
  COD, bank)                                                      by amount

 Gateway --POST--> /webhooks/payments --verify HMAC--> SQLite (event_id = primary key) --> /webhooks/state
```
- FastAPI app deployed on Render. Pandas for the reconciliation. SQLite for webhook events.
- Everything is read from DATA_DIR, so a different month's files work without code changes.

## Key decisions
- **Money as integer paise.** Floats drift by fractions of a paisa; totals must tie to the rupee. Converted to rupees only when writing the CSV.
- **Everything converted to IST.** Razorpay is Unix UTC seconds, Cashfree is IST text, orders are ISO with +05:30.
- **Month boundary.** The Razorpay export is cut at UTC midnight, so it spills ~5 hours into the next IST month. Payments after the end of the last order's day are treated as next month's, not exceptions. (Without this, payments for December orders showed up as "payment without order".) The month end is derived from the orders file, so it adapts to other months.
- **Settlement batches with a negative or zero net** (refund/dispute deductions only) are not expected to appear as a bank credit, so they are not flagged.
- **Webhook idempotency by database constraint**: `event_id` is the primary key, `INSERT OR IGNORE`, so duplicates cannot be stored twice, and a duplicate still gets a 2xx. Current state is decided by the event's own `created_at`, because events arrive out of order.
- **Signature check on the raw body** with a constant-time compare; a bad signature gets 401 and is never stored. 2xx is returned only after the commit.

## Cases handled (exception types)
DUPLICATE_PAYMENT, PAID_WITHOUT_PAYMENT, PAYMENT_WITHOUT_ORDER, AMOUNT_MISMATCH, PAYMENT_NOT_SETTLED,
REFUND_FAILED, SETTLEMENT_NOT_IN_BANK, BANK_CREDIT_MISMATCH, COD_SHORT_REMITTANCE, COD_NOT_REMITTED
(delivered over 10 days before the latest date in the files).
On the November data this finds 74 exceptions. Webhook replay: 3,740 requests sent, the forged one rejected,
duplicates ignored, 3,619 unique events stored (matches the source file).

## What didn't work / where I corrected the AI
- (Write 2 or 3 true sentences here in your own words about what went wrong while building and how you fixed it.)

## What's missing or fragile
- No full tie-out yet (expected = received + in transit + explained exceptions); only the exceptions list and counts.
- No dashboard page; the API returns CSV and JSON summaries.
- Webhook events are in SQLite on Render's free disk, which is wiped on redeploy. Next step: Postgres.
- Webhook state is stored but not yet joined into the reconciliation (e.g. flagging a captured webhook with no file row).
- Refund and chargeback deductions are not separately reconciled against settlements.

## Running cost
Rs 0. Free Render plan, no paid APIs, no LLM calls.
