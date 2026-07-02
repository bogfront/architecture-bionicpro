from fastapi import Depends, FastAPI, HTTPException

from . import cache
from .auth import AuthenticatedUser, require_prothetic_user
from .mart import get_report_row, render_csv

app = FastAPI(title="reports-api")


@app.on_event("startup")
async def on_startup() -> None:
    cache.ensure_bucket()


@app.get("/healthz")
async def healthz() -> dict:
    return {"status": "ok"}


@app.get("/reports")
async def get_report(user: AuthenticatedUser = Depends(require_prothetic_user)):
    row = get_report_row(user.username)
    if row is None:
        # Either this user has no CRM record with a linked portal account,
        # or Airflow hasn't produced a mart row for them yet.
        raise HTTPException(status_code=404, detail="report_not_ready")

    mart_version = str(row["generated_at"])
    object_key = cache.object_key_for(user.username, mart_version)

    if not cache.exists(object_key):
        cache.put_report(object_key, render_csv(row))

    return {"report_url": cache.cdn_url_for(object_key)}
