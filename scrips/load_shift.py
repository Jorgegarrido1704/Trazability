#!/usr/bin/env python3
"""
Carga la pestaña "Sch Wk xx-xx" de un Excel (.xlsb / .xlsx) a MariaDB.

Uso:
    python load_shift.py archivo.xlsb --host localhost --user usuario --password clave
    python load_shift.py archivo.xlsb --all            # todas las pestañas "Sch Wk*"
    python load_shift.py archivo.xlsb --sheet "Sch Wk 11-23"

Conexión por argumentos o variables de entorno: DB_HOST, DB_PORT, DB_USER, DB_PASSWORD, DB_NAME
Es idempotente: si la semana/turno/línea ya existe, se reemplaza (no duplica).
Requiere: pip install pyxlsb openpyxl pymysql
"""
import argparse, datetime as dt, os, sys
import pymysql

HERE = os.path.dirname(os.path.abspath(__file__))
EPOCH = dt.date(1899, 12, 30)


def to_date(v):
    if isinstance(v, dt.datetime): return v.date()
    if isinstance(v, dt.date): return v
    if isinstance(v, (int, float)) and v > 30000: return EPOCH + dt.timedelta(days=int(v))
    return None


def num(v):
    return float(v) if isinstance(v, (int, float)) else 0.0


def txt(v):
    if v is None or v == "": return None
    if isinstance(v, float) and v.is_integer(): v = int(v)
    return str(v).strip()


def read_sheets(path, only=None, all_sheets=False):
    """Devuelve {nombre_hoja: filas(list[list])} de las hojas 'Sch Wk*'."""
    if path.lower().endswith(".xlsb"):
        from pyxlsb import open_workbook
        wb = open_workbook(path)
        names = [n for n in wb.sheets if n.strip().lower().startswith("sch wk")]
        def get(n):
            with wb.get_sheet(n) as sh:
                return [[c.v for c in r] for r in sh.rows()]
    else:
        from openpyxl import load_workbook
        wb = load_workbook(path, data_only=True, read_only=True)
        names = [n for n in wb.sheetnames if n.strip().lower().startswith("sch wk")]
        def get(n):
            return [list(r) for r in wb[n].iter_rows(values_only=True)]
    if only:
        names = [n for n in names if n.strip().lower() == only.strip().lower()]
    if not names:
        sys.exit("No encontré ninguna pestaña 'Sch Wk*' (o la indicada).")
    if not all_sheets: names = names[:1]
    return {n: get(n) for n in names}


def parse_sheet(rows):
    def label(value):
        return " ".join(str(value or "").split()).rstrip(":").casefold()

    def number(value, row, column):
        if value is None or value == "":
            return None
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            raise ValueError(
                f"Fila {row}, columna {column}: se esperaba un número ({value!r})"
            )
        return value

    head = rows[0]

    def metadata(name):
        index = next((i for i, value in enumerate(head) if label(value) == name), None)
        if index is not None:
            for value in head[index + 1:]:
                if label(value) in {"week starting", "shift", "supervisor", "line"}:
                    break
                if value not in (None, ""):
                    return value

    week = to_date(metadata("week starting"))
    if week is None:
        raise ValueError("Falta Week Starting")

    hdr = next(
        (i for i, row in enumerate(rows) if label(row[0]) == "model number"),
        None,
    )
    if hdr is None or hdr + 1 >= len(rows):
        raise ValueError("Faltan los encabezados de modelos")

    dates, sub = rows[hdr:hdr + 2]
    fixed = [
        "model number", "planning family", "standard pack qty",
        "adjusted rate (units/hr)",
    ]
    if [label(value) for value in dates[:4]] != fixed:
        raise ValueError("Las columnas A:D no corresponden a este formato")

    days = []
    for c, value in enumerate(dates[4:], 4):
        day = to_date(value)
        if day is not None:
            if [label(x) for x in sub[c:c + 2]] != ["plan", "actual"]:
                raise ValueError(
                    f"Fecha {day}, columna {c + 1}: se esperaba Plan | Actual"
                )
            days.append((c, day))
    if not days or len({day for _, day in days}) != len(days):
        raise ValueError("Faltan fechas diarias o hay fechas duplicadas")

    end = next(
        (i for i in range(hdr + 2, len(rows)) if label(rows[i][0]) == "total plan"),
        None,
    )
    if end is None:
        raise ValueError("Falta la fila Total Plan")

    lines = []
    for row_no, row in enumerate(rows[hdr + 2:end], hdr + 3):
        model = txt(row[0])
        daily = []
        for c, day in days:
            plan = number(row[c], row_no, c + 1)
            actual = number(row[c + 1], row_no, c + 2)
            if plan is not None or actual is not None:
                daily.append((day, plan, actual))

        if not model:
            if daily:
                raise ValueError(f"Fila {row_no}: hay cantidades sin número de modelo")
            continue

        lines.append((
            row_no, model, txt(row[1]),
            number(row[2], row_no, 3), number(row[3], row_no, 4),
            txt(row[18]) if len(row) > 18 else None,
            txt(row[19]) if len(row) > 19 else None,
            daily,
        ))

    if not lines:
        raise ValueError("La pestaña no contiene modelos")

    return {
        "week_start": week,
        "shift": txt(metadata("shift")) or "",
        "line": txt(metadata("line")) or "",
        "supervisor": txt(metadata("supervisor")),
        "lines": lines,
    }


def save(con, data, src_file, src_sheet):
    with con.cursor() as cur:
        cur.execute("""
            INSERT INTO schedule_header
                (week_start, shift, line, supervisor, source_file, source_sheet)
            VALUES (%s, %s, %s, %s, %s, %s)
            ON DUPLICATE KEY UPDATE
                schedule_id = LAST_INSERT_ID(schedule_id),
                supervisor = VALUES(supervisor),
                source_file = VALUES(source_file),
                source_sheet = VALUES(source_sheet),
                loaded_at = CURRENT_TIMESTAMP
        """, (
            data["week_start"], data["shift"], data["line"], data["supervisor"],
            os.path.basename(src_file), src_sheet.strip(),
        ))
        schedule_id = cur.lastrowid
        cur.execute("DELETE FROM schedule_line WHERE schedule_id = %s", (schedule_id,))

        n_daily = 0
        for *fields, daily in data["lines"]:
            cur.execute("""
                INSERT INTO schedule_line
                    (schedule_id, row_no, model_number, planning_family,
                     standard_pack_qty, adjusted_rate, work_order, impact)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """, (schedule_id, *fields))
            line_id = cur.lastrowid
            if daily:
                cur.executemany("""
                    INSERT INTO schedule_daily (line_id, work_date, plan_qty, actual_qty)
                    VALUES (%s, %s, %s, %s)
                """, [(line_id, day, plan, actual) for day, plan, actual in daily])
                n_daily += len(daily)

    return len(data["lines"]), n_daily

def main():
    e = os.environ.get
    ap = argparse.ArgumentParser()
    ap.add_argument("file")
    ap.add_argument("--sheet"); ap.add_argument("--all", action="store_true")
    ap.add_argument("--host", default=e("DB_HOST", "localhost"))
    ap.add_argument("--port", type=int, default=int(e("DB_PORT", "3306")))
    ap.add_argument("--user", default=e("DB_USER", "root"))
    ap.add_argument("--password", default=e("DB_PASSWORD", ""))
    ap.add_argument("--db", default=e("DB_NAME", "shift_schedule_db"))
    ap.add_argument("--init", action="store_true", help="ejecuta schema_mariadb.sql antes de cargar")
    a = ap.parse_args()

    con = pymysql.connect(host=a.host, port=a.port, user=a.user, password=a.password,
                          charset="utf8mb4", autocommit=False)
    cur = con.cursor()
    if a.init:
        sql = open(os.path.join(HERE, "schema_mariadb.sql"), encoding="utf-8").read()
        sql = "\n".join(l for l in sql.splitlines() if not l.strip().startswith("--"))
        for stmt in filter(None, (x.strip() for x in sql.split(";"))):
            cur.execute(stmt)
    cur.execute(f"USE `{a.db}`")
    try:
        for name, rows in read_sheets(a.file, a.sheet, a.all).items():
            data = parse_sheet(rows)
            nl, nd = save(con, data, a.file, name)
            print(f"✔ '{name.strip()}': semana {data['week_start']} turno {data['shift']} -> "
                  f"{nl} modelos, {nd} registros diarios")
        con.commit()
    except Exception:
        con.rollback(); raise
    finally:
        con.close()
    print("Cargado en MariaDB:", f"{a.host}:{a.port}/{a.db}")


if __name__ == "__main__":
    main()