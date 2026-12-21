import io
from fastapi import FastAPI, Request, Response, HTTPException
from app import reconcile, webhooks

app = FastAPI(title="Payment reconciliation")


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/exceptions.csv")
def exceptions_csv():
    """Run every check on the files in DATA_DIR and download the result."""
    buf = io.StringIO()
    reconcile.run_all().to_csv(buf, index=False)
    return Response(buf.getvalue(), media_type="text/csv")


@app.get("/summary")
def summary():
    df = reconcile.run_all()
    by_type = df.groupby("issue_type")["amount"].agg(["count", "sum"]).round(2)
    return {"total_exceptions": len(df), "rupees_at_stake": round(float(df["amount"].sum()), 2),
            "by_type": by_type.reset_index().to_dict(orient="records")}


@app.post("/webhooks/payments")
async def receive_webhook(request: Request):
    raw = await request.body()                      # the RAW bytes: the signature is computed on these
    if not webhooks.signature_ok(raw, request.headers.get("X-Signature")):
        raise HTTPException(status_code=401, detail="bad signature")
    try:
        new = webhooks.store_event(raw)
    except Exception:
        raise HTTPException(status_code=500, detail="could not store event")   # non-2xx so the sender retries
    return {"status": "stored" if new else "duplicate_ignored"}


@app.get("/webhooks/state")
def webhook_state():
    return webhooks.current_state()
