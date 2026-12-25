-- D1 审计防篡改：哈希链（每行 row_hash = SHA256(prev_hash | actor | action | target | before | after)）
-- 存量行 prev/row 为 NULL（链从首个新写入行开始，verify 将其计为 legacy）
-- 全部条件执行：V1 需可在已有库上重跑（删迁移历史修复 checksum 的场景），列/索引已存在则跳过
SET @c1 := (SELECT COUNT(*) FROM information_schema.columns WHERE table_schema=DATABASE() AND table_name='audit_log' AND column_name='prev_hash');
SET @s1 := IF(@c1=0, 'ALTER TABLE audit_log ADD COLUMN prev_hash CHAR(64) NULL', 'SELECT 1');
PREPARE p1 FROM @s1; EXECUTE p1; DEALLOCATE PREPARE p1;

SET @c2 := (SELECT COUNT(*) FROM information_schema.columns WHERE table_schema=DATABASE() AND table_name='audit_log' AND column_name='row_hash');
SET @s2 := IF(@c2=0, 'ALTER TABLE audit_log ADD COLUMN row_hash CHAR(64) NULL', 'SELECT 1');
PREPARE p2 FROM @s2; EXECUTE p2; DEALLOCATE PREPARE p2;

SET @i1 := (SELECT COUNT(*) FROM information_schema.statistics WHERE table_schema=DATABASE() AND table_name='audit_log' AND index_name='idx_audit_row_hash');
SET @s3 := IF(@i1=0, 'CREATE INDEX idx_audit_row_hash ON audit_log(row_hash)', 'SELECT 1');
PREPARE p3 FROM @s3; EXECUTE p3; DEALLOCATE PREPARE p3;
