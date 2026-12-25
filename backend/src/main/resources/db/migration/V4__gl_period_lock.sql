-- D3 财务期间锁定：结账后禁止再入账（会计准则：期间封存）
-- period 格式 YYYY-MM；结账人/时间留痕，反结账同样留痕
CREATE TABLE IF NOT EXISTS gl_period_lock (
    period    VARCHAR(7) PRIMARY KEY,
    locked    TINYINT NOT NULL DEFAULT 1,
    locked_by VARCHAR(64),
    locked_at TIMESTAMP NULL DEFAULT NULL,
    unlocked_by VARCHAR(64),
    unlocked_at TIMESTAMP NULL DEFAULT NULL
);
