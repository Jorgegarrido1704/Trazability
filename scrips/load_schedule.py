#!/usr/bin/env python3
"""
Carga la pestaña "Sch Wk xx-xx" de un Excel (.xlsb / .xlsx) a MariaDB.

Uso:
    python load_schedule.py archivo.xlsb --host localhost --user usuario --password clave
    python load_schedule.py archivo.xlsb --all            # todas las pestañas "Sch Wk*"
    python load_schedule.py archivo.xlsb --sheet "Sch Wk 11-23"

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
    # Encabezado: Week Starting / Shift / Supervisor / Line (fila 1)
    head = rows[0]
    def after(label):
        for i, v in enumerate(head):
            if isinstance(v, str) and v.strip().lower().startswith(label):
                for x in head[i + 1:]:
                    if x not in (None, ""): return x
        return None
    week_start = to_date(after("week starting"))
    shift = txt(after("shift")) or ""
    supervisor = txt(after("supervisor"))
    line = txt(after("line")) or ""
    if not week_start: sys.exit("No encontré 'Week Starting' en la hoja.")

    # Fila de fechas (donde aparece 'Model Number') y columnas de cada día
    hdr = next(i for i, r in enumerate(rows) if r and r[0] == "Model Number")
    day_cols = [(c, to_date(v)) for c, v in enumerate(rows[hdr]) if c >= 5 and to_date(v)]
    sub = rows[hdr + 1]
    for c, d in day_cols:  # validación: Plan | Sales Plan | Actual | Sales Actual
        assert [sub[c + k] for k in range(4)] == ["Plan", "Sales Plan", "Actual", "Sales Actual"], \
            f"Estructura inesperada en columna {c}"

    lines = []
    for i in range(hdr + 2, len(rows)):
        r = rows[i]
        a = r[0] if r else None
        if isinstance(a, str) and a.strip().lower().startswith("total"): break
        model = txt(a)
        if not model or model == "0": continue
        daily = []
        for c, d in day_cols:
            p, sp, ac, sa = (num(r[c + k]) if c + k < len(r) else 0.0 for k in range(4))
            if p or sp or ac or sa: daily.append((d, p, sp, ac, sa))
        lines.append(dict(row_no=i + 1, model=model, customer=txt(r[1]), family=txt(r[2]),
                          price=num(r[3]), rate=num(r[4]), daily=daily))
    return dict(week_start=week_start, shift=shift, line=line, supervisor=supervisor, lines=lines)


def save(con, data, src_file, src_sheet):
    cur = con.cursor()
    cur.execute("DELETE FROM schedule_header WHERE week_start=%s AND shift=%s AND line=%s",
                (data["week_start"], data["shift"], data["line"]))  # CASCADE limpia hijos
    cur.execute("""INSERT INTO schedule_header(week_start,shift,line,supervisor,source_file,source_sheet)
                   VALUES (%s,%s,%s,%s,%s,%s)""",
                (data["week_start"], data["shift"], data["line"], data["supervisor"],
                 os.path.basename(src_file), src_sheet.strip()))
    sid = cur.lastrowid
    n_daily = 0
    for L in data["lines"]:
        cur.execute("""INSERT INTO schedule_line(schedule_id,row_no,model_number,customer,planning_family,
                       sales_price,adjusted_rate) VALUES (%s,%s,%s,%s,%s,%s,%s)""",
                    (sid, L["row_no"], L["model"], L["customer"], L["family"], L["price"], L["rate"]))
        lid = cur.lastrowid
        if L["daily"]:
            cur.executemany("INSERT INTO schedule_daily VALUES (%s,%s,%s,%s,%s,%s)",
                            [(lid, d, p, sp, ac, sa) for d, p, sp, ac, sa in L["daily"]])
            n_daily += len(L["daily"])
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
    ap.add_argument("--db", default=e("DB_NAME", "schedule_db"))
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