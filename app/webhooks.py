"""Webhook receiver: verify the signature, ignore duplicates, store the event.

Rules:
  1. Verify HMAC-SHA256(secret, RAW body) against X-Signature BEFORE trusting anything.
  2. Idempotent: the same event id arriving twice is stored once and still answered 2xx.
  3. Reply 2xx only after the event is safely committed to the database, so the gateway retries otherwise.
  4. Events can arrive out of order, so current state is decided by the event's own created_at, not arrival time.
"""
import hashlib
import hmac
import json
import os
import sqlite3

DB_PATH = os.environ.get("DB_PATH", "webhooks.db")


def get_db():
    db = sqlite3.connect(DB_PATH)
    db.execute("""CREATE TABLE IF NOT EXISTS webhook_events (
        event_id   TEXT PRIMARY KEY,   -- PRIMARY KEY is what makes duplicates impossible
        type       TEXT NOT NULL,
        created_at TEXT NOT NULL,
        gateway    TEXT, payment_id TEXT, order_id TEXT, refund_id TEXT, amount REAL,
        raw        TEXT NOT NULL,
        received_at TEXT DEFAULT CURRENT_TIMESTAMP)""")
    return db


def signature_ok(raw_body: bytes, header_sig: str) -> bool:
    secret = os.environ.get("WEBHOOK_SECRET", "")
    expected = hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
    # compare_digest takes the same time however many characters match (stops timing attacks)
    return bool(secret) and hmac.compare_digest(expected, header_sig or "")


def store_event(raw_body: bytes) -> bool:
    """Returns True if this event was new, False if it was a duplicate."""
    evt = json.loads(raw_body)
    d = evt.get("data", {})
    db = get_db()
    cur = db.execute(
        "INSERT OR IGNORE INTO webhook_events (event_id, type, created_at, gateway, payment_id, order_id, refund_id, amount, raw) "
        "VALUES (?,?,?,?,?,?,?,?,?)",
        (evt["id"], evt["type"], evt["created_at"], d.get("gateway"), d.get("payment_id"),
         d.get("order_id"), d.get("refund_id"), d.get("amount"), raw_body.decode()))
    db.commit()
    new = cur.rowcount == 1
    db.close()
    return new


def current_state():
    """Latest known status of every payment and refund, decided by event time."""
    db = get_db()
    pay = db.execute("""SELECT payment_id, order_id, gateway, type, amount, MAX(created_at)
                        FROM webhook_events WHERE type LIKE 'payment.%' GROUP BY payment_id""").fetchall()
    ref = db.execute("""SELECT refund_id, order_id, gateway, type, amount, MAX(created_at)
                        FROM webhook_events WHERE type LIKE 'refund.%' GROUP BY refund_id""").fetchall()
    total = db.execute("SELECT COUNT(*) FROM webhook_events").fetchone()[0]
    db.close()
    payments = [{"payment_id": r[0], "order_id": r[1], "gateway": r[2], "status": r[3].split(".")[1], "amount": r[4], "as_of": r[5]} for r in pay]
    refunds = [{"refund_id": r[0], "order_id": r[1], "gateway": r[2], "status": r[3].split(".")[1], "amount": r[4], "as_of": r[5]} for r in ref]
    return {"events_stored": total, "payments": payments, "refunds": refunds}
