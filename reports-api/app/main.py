import csv
import io

from fastapi import Depends, FastAPI, HTTPException, Response

from .auth import AuthenticatedUser, require_prothetic_user
from .mart import get_report_row

app = FastAPI(title="reports-api")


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

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["field", "value"])
    writer.writerow(["Пользователь", row["keycloak_username"]])
    writer.writerow(["Имя", row["name"]])
    writer.writerow(["Страна", row["country"]])
    writer.writerow(["Тип протеза", row["prosthesis_type"]])
    writer.writerow(["Число сессий", row["sessions_count"]])
    writer.writerow(["Средняя частота сигнала (Гц)", round(row["avg_signal_frequency"], 2)])
    writer.writerow(["Средняя амплитуда сигнала", round(row["avg_signal_amplitude"], 2)])
    writer.writerow(["Суммарная длительность сигналов (мс)", row["total_signal_duration"]])
    writer.writerow(["Последний сигнал", row["last_signal_time"]])
    writer.writerow(["Отчёт сформирован", row["generated_at"]])

    filename = f"report_{user.username}.csv"
    return Response(
        content=buffer.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
