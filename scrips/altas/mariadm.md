-- =====================================================================
--  Schedule Plan vs Actual (ASSY) - MariaDB 10.4+ (probado en 10.11)
-- =====================================================================
CREATE DATABASE IF NOT EXISTS schedule_db CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE schedule_db;

-- Una fila por semana + turno + línea (equivale a una pestaña "Sch Wk xx-xx")
CREATE TABLE IF NOT EXISTS schedule_header (
    schedule_id   INT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    week_start    DATE         NOT NULL COMMENT 'Lunes de la semana',
    shift         VARCHAR(10)  NOT NULL COMMENT '1st / 2nd',
    line          VARCHAR(50)  NOT NULL DEFAULT '',
    supervisor    VARCHAR(100) NULL,
    source_file   VARCHAR(255) NULL,
    source_sheet  VARCHAR(100) NULL,
    loaded_at     TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uq_week_shift_line (week_start, shift, line)
) ENGINE=InnoDB;

-- Una fila por modelo dentro de un schedule (columnas A:E de la hoja)
CREATE TABLE IF NOT EXISTS schedule_line (
    line_id          INT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    schedule_id      INT UNSIGNED NOT NULL,
    row_no           SMALLINT UNSIGNED NOT NULL COMMENT 'fila original en Excel',
    model_number     VARCHAR(50)  NOT NULL,
    customer         VARCHAR(150) NULL,
    planning_family  VARCHAR(50)  NULL,
    sales_price      DECIMAL(12,2) NULL,
    adjusted_rate    DECIMAL(10,2) NULL COMMENT 'unidades / hora',
    UNIQUE KEY uq_sched_model_row (schedule_id, model_number, row_no),
    KEY ix_model (model_number),
    CONSTRAINT fk_line_header FOREIGN KEY (schedule_id)
        REFERENCES schedule_header(schedule_id) ON DELETE CASCADE
) ENGINE=InnoDB;

-- Una fila por modelo y día (Plan | Sales Plan | Actual | Sales Actual)
CREATE TABLE IF NOT EXISTS schedule_daily (
    line_id        INT UNSIGNED NOT NULL,
    work_date      DATE         NOT NULL,
    plan_qty       DECIMAL(12,2) NOT NULL DEFAULT 0,
    sales_plan     DECIMAL(14,2) NOT NULL DEFAULT 0,
    actual_qty     DECIMAL(12,2) NOT NULL DEFAULT 0,
    sales_actual   DECIMAL(14,2) NOT NULL DEFAULT 0,
    PRIMARY KEY (line_id, work_date),
    KEY ix_daily_date (work_date),
    CONSTRAINT fk_daily_line FOREIGN KEY (line_id)
        REFERENCES schedule_line(line_id) ON DELETE CASCADE
) ENGINE=InnoDB;

-- =====================================================================
--  VISTAS
-- =====================================================================

-- 1) Detalle plano: lista para Power BI / Excel / Tableau
CREATE OR REPLACE VIEW vw_schedule_detail AS
SELECT h.week_start, h.shift, h.line, h.supervisor,
       l.model_number, l.customer, l.planning_family,
       l.sales_price, l.adjusted_rate,
       d.work_date,
       d.plan_qty, d.actual_qty,
       d.actual_qty - d.plan_qty                    AS variance_qty,
       LEAST(d.actual_qty, d.plan_qty)              AS units_on_schedule,
       d.sales_plan, d.sales_actual,
       CASE WHEN l.adjusted_rate > 0 THEN d.plan_qty   / l.adjusted_rate END AS hours_required,
       CASE WHEN l.adjusted_rate > 0 THEN d.actual_qty / l.adjusted_rate END AS hours_earned
FROM schedule_daily d
JOIN schedule_line   l ON l.line_id = d.line_id
JOIN schedule_header h ON h.schedule_id = l.schedule_id;

-- 2) KPI por día (replica las filas calculadas del Excel)
CREATE OR REPLACE VIEW vw_schedule_day_kpi AS
SELECT week_start, shift, line, work_date,
       SUM(plan_qty)                                         AS total_plan,
       SUM(actual_qty)                                       AS total_actual,
       SUM(sales_plan)                                       AS total_sales_plan,
       SUM(sales_actual)                                     AS total_sales_actual,
       SUM(actual_qty) - SUM(plan_qty)                       AS shift_status,
       ROUND(SUM(actual_qty)/NULLIF(SUM(plan_qty),0), 4)     AS completion_pct,
       SUM(units_on_schedule)                                AS units_on_schedule,
       ROUND(SUM(units_on_schedule)/NULLIF(SUM(plan_qty),0), 4) AS schedule_attainment,
       ROUND(1 - SUM(ABS(variance_qty))/NULLIF(SUM(plan_qty),0), 4) AS completion_accuracy,
       ROUND(SUM(hours_required), 2)                         AS hours_required,
       ROUND(SUM(hours_earned), 2)                           AS hours_earned
FROM vw_schedule_detail
GROUP BY week_start, shift, line, work_date;

-- 3) KPI semanal (suma de resultados diarios, igual que "Week Total")
CREATE OR REPLACE VIEW vw_schedule_week_kpi AS
SELECT week_start, shift, line,
       SUM(total_plan)          AS total_plan,
       SUM(total_actual)        AS total_actual,
       SUM(total_sales_plan)    AS total_sales_plan,
       SUM(total_sales_actual)  AS total_sales_actual,
       ROUND(SUM(total_actual)/NULLIF(SUM(total_plan),0), 4)        AS completion_pct,
       ROUND(SUM(units_on_schedule)/NULLIF(SUM(total_plan),0), 4)   AS schedule_attainment,
       ROUND(SUM(hours_required), 2) AS hours_required,
       ROUND(SUM(hours_earned), 2)   AS hours_earned,
       CASE WHEN SUM(total_actual) = 0 THEN 'SIN CAPTURA'
            WHEN SUM(units_on_schedule)/NULLIF(SUM(total_plan),0) >= 0.98 THEN 'GREEN'
            WHEN SUM(units_on_schedule)/NULLIF(SUM(total_plan),0) >= 0.95 THEN 'YELLOW'
            ELSE 'RED' END AS status
FROM vw_schedule_day_kpi
GROUP BY week_start, shift, line;

-- 4) Resumen por modelo y semana
CREATE OR REPLACE VIEW vw_model_week AS
SELECT week_start, shift, line, model_number, customer, planning_family,
       SUM(plan_qty) AS plan_qty, SUM(actual_qty) AS actual_qty,
       SUM(sales_plan) AS sales_plan, SUM(sales_actual) AS sales_actual,
       SUM(units_on_schedule) AS units_on_schedule,
       ROUND(SUM(units_on_schedule)/NULLIF(SUM(plan_qty),0), 4) AS attainment
FROM vw_schedule_detail
GROUP BY week_start, shift, line, model_number, customer, planning_family;
