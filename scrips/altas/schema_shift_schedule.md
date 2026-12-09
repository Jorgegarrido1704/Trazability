CREATE DATABASE IF NOT EXISTS shift_schedule_db
    CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;

USE shift_schedule_db;

CREATE TABLE IF NOT EXISTS schedule_header (
    schedule_id INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    week_start DATE NOT NULL,
    shift VARCHAR(30) NOT NULL,
    line VARCHAR(100) NOT NULL,
    supervisor VARCHAR(150) NULL,
    source_file VARCHAR(255) NOT NULL,
    source_sheet VARCHAR(100) NOT NULL,
    loaded_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uq_schedule (week_start, shift, line)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS schedule_line (
    line_id INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    schedule_id INT UNSIGNED NOT NULL,
    row_no INT UNSIGNED NOT NULL,
    model_number VARCHAR(100) NOT NULL,
    planning_family VARCHAR(100) NULL,
    standard_pack_qty DECIMAL(18,6) NULL,
    adjusted_rate DECIMAL(18,6) NULL,
    work_order VARCHAR(255) NULL,
    impact TEXT NULL,
    UNIQUE KEY uq_schedule_row (schedule_id, row_no),
    KEY ix_model (model_number),
    CONSTRAINT fk_line_schedule FOREIGN KEY (schedule_id)
        REFERENCES schedule_header(schedule_id) ON DELETE CASCADE
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS schedule_daily (
    line_id INT UNSIGNED NOT NULL,
    work_date DATE NOT NULL,
    plan_qty DECIMAL(18,6) NULL,
    actual_qty DECIMAL(18,6) NULL,
    PRIMARY KEY (line_id, work_date),
    KEY ix_work_date (work_date),
    CONSTRAINT fk_daily_line FOREIGN KEY (line_id)
        REFERENCES schedule_line(line_id) ON DELETE CASCADE
) ENGINE=InnoDB;

CREATE OR REPLACE VIEW vw_schedule_day_kpi AS
SELECT h.week_start, h.shift, h.line, d.work_date,
       SUM(d.plan_qty) AS total_plan,
       SUM(d.actual_qty) AS total_actual,
       ROUND(SUM(d.actual_qty) / NULLIF(SUM(d.plan_qty), 0), 4) AS completion_ratio
FROM schedule_header h
JOIN schedule_line l ON l.schedule_id = h.schedule_id
JOIN schedule_daily d ON d.line_id = l.line_id
GROUP BY h.week_start, h.shift, h.line, d.work_date;