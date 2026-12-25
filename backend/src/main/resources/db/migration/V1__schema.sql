-- 功能：核心表结构（H2 兼容 MySQL 方言；P6 迁 MySQL 仅换连接串）
-- 数据流向：application 启动执行 → 业务 Service 读写
-- 覆盖：用户/权限 + 主数据 + 库存 + 采购/销售状态机 + 审批 + 财务应收 + 审计

-- ========== 账号（JWT 登录） ==========
CREATE TABLE IF NOT EXISTS sys_user (
    id            BIGINT PRIMARY KEY AUTO_INCREMENT,
    username      VARCHAR(64) NOT NULL UNIQUE,
    password_hash VARCHAR(128) NOT NULL,
    role          VARCHAR(16) NOT NULL,          -- VIEWER / OPERATOR / ADMIN
    enabled       INT NOT NULL DEFAULT 1,
    created_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- ========== 主数据 ==========
CREATE TABLE IF NOT EXISTS product (
    id          BIGINT PRIMARY KEY AUTO_INCREMENT,
    sku         VARCHAR(64)  NOT NULL UNIQUE,
    name        VARCHAR(128) NOT NULL,
    category    VARCHAR(64),
    unit_price  DECIMAL(12,2) NOT NULL DEFAULT 0,
    cost_price  DECIMAL(12,2) NOT NULL DEFAULT 0,
    safety_qty  INT NOT NULL DEFAULT 0,
    enabled     INT NOT NULL DEFAULT 1,
    created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS stock (
    id           BIGINT PRIMARY KEY AUTO_INCREMENT,
    product_id   BIGINT NOT NULL,
    warehouse    VARCHAR(32) NOT NULL DEFAULT 'MAIN',
    qty          INT NOT NULL DEFAULT 0,
    version      BIGINT NOT NULL DEFAULT 0,   -- 乐观锁版本号
    updated_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (product_id, warehouse)
);

-- 库存流水：只增不改（审计友好）
CREATE TABLE IF NOT EXISTS stock_flow (
    id          BIGINT PRIMARY KEY AUTO_INCREMENT,
    product_id  BIGINT NOT NULL,
    warehouse   VARCHAR(32) NOT NULL DEFAULT 'MAIN',
    direction   VARCHAR(8)  NOT NULL,          -- IN / OUT / ADJUST
    qty         INT NOT NULL,
    ref_type    VARCHAR(32),                  -- PURCHASE / SALE / CHECK
    ref_id      VARCHAR(64),
    remark      VARCHAR(255),
    created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- ========== 采购状态机 ==========
CREATE TABLE IF NOT EXISTS purchase_order (
    id          BIGINT PRIMARY KEY AUTO_INCREMENT,
    order_no    VARCHAR(32) NOT NULL UNIQUE,
    supplier    VARCHAR(128),
    status      VARCHAR(32) NOT NULL DEFAULT 'DRAFT',
    total_amt   DECIMAL(14,2) DEFAULT 0,
    created_by  VARCHAR(64),
    created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS purchase_order_item (
    id          BIGINT PRIMARY KEY AUTO_INCREMENT,
    order_id    BIGINT NOT NULL,
    product_id  BIGINT NOT NULL,
    qty         INT NOT NULL,
    price       DECIMAL(12,2) NOT NULL
);

-- ========== 销售状态机 ==========
CREATE TABLE IF NOT EXISTS sale_order (
    id          BIGINT PRIMARY KEY AUTO_INCREMENT,
    order_no    VARCHAR(32) NOT NULL UNIQUE,
    customer    VARCHAR(128),
    status      VARCHAR(32) NOT NULL DEFAULT 'DRAFT',
    total_amt   DECIMAL(14,2) DEFAULT 0,
    created_by  VARCHAR(64),
    created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS sale_order_item (
    id          BIGINT PRIMARY KEY AUTO_INCREMENT,
    order_id    BIGINT NOT NULL,
    product_id  BIGINT NOT NULL,
    qty         INT NOT NULL,
    price       DECIMAL(12,2) NOT NULL
);

-- ========== 配置化审批 ==========
CREATE TABLE IF NOT EXISTS approval_config (
    id            BIGINT PRIMARY KEY AUTO_INCREMENT,
    biz_type      VARCHAR(32) NOT NULL UNIQUE,  -- PURCHASE / SALE
    threshold_amt DECIMAL(14,2) NOT NULL,       -- 超过则需审批
    approver_role VARCHAR(16) NOT NULL DEFAULT 'ADMIN',
    enabled       INT NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS approval_record (
    id         BIGINT PRIMARY KEY AUTO_INCREMENT,
    biz_type   VARCHAR(32) NOT NULL,
    biz_no     VARCHAR(32) NOT NULL,
    amount     DECIMAL(14,2),
    status     VARCHAR(16) NOT NULL,            -- APPROVED / REJECTED
    applicant  VARCHAR(64),
    approver   VARCHAR(64),
    comment    VARCHAR(255),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- ========== 财务：应收 + 收款流水 ==========
CREATE TABLE IF NOT EXISTS receivable (
    id            BIGINT PRIMARY KEY AUTO_INCREMENT,
    sale_order_no VARCHAR(32) NOT NULL UNIQUE,
    customer      VARCHAR(128),
    total_amt     DECIMAL(14,2) NOT NULL,
    paid_amt      DECIMAL(14,2) NOT NULL DEFAULT 0,
    status        VARCHAR(16) NOT NULL DEFAULT 'OPEN',  -- OPEN/PARTIAL/PAID
    created_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS payment (
    id             BIGINT PRIMARY KEY AUTO_INCREMENT,
    receivable_id  BIGINT NOT NULL,
    amount         DECIMAL(14,2) NOT NULL,
    method         VARCHAR(32) DEFAULT 'TRANSFER',
    actor          VARCHAR(64),
    created_at     TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- ========== 审计 ==========
CREATE TABLE IF NOT EXISTS audit_log (
    id          BIGINT PRIMARY KEY AUTO_INCREMENT,
    actor       VARCHAR(64),
    action      VARCHAR(64) NOT NULL,
    target_type VARCHAR(32),
    target_id   VARCHAR(64),
    before_val  VARCHAR(512),
    after_val   VARCHAR(512),
    created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- ========== 种子数据（幂等：NOT EXISTS） ==========
INSERT INTO sys_user (username, password_hash, role, enabled)
SELECT 'admin', '$2b$10$FrYrflBUByajl7MyhBfUcOT/NdY9/7MLXkR2pdQtjLnoEWMsDDxg.', 'ADMIN', 1
WHERE NOT EXISTS (SELECT 1 FROM sys_user WHERE username='admin');

INSERT INTO sys_user (username, password_hash, role, enabled)
SELECT 'operator', '$2b$10$nRQCzZ4t8TYgTkV8/vzRd.MihrmTGISXOwWRl3ljIwPNcM19GZ.Oq', 'OPERATOR', 1
WHERE NOT EXISTS (SELECT 1 FROM sys_user WHERE username='operator');

INSERT INTO sys_user (username, password_hash, role, enabled)
SELECT 'viewer', '$2b$10$iVTv8eVw3qoSDqwLbgq9eeBSrb4mlkBsuPYwU/8aXkOiI1cOQo3py', 'VIEWER', 1
WHERE NOT EXISTS (SELECT 1 FROM sys_user WHERE username='viewer');

INSERT INTO product (sku, name, category, unit_price, cost_price, safety_qty)
SELECT 'SKU-001', '电饭煲', '电器', 299.00, 180.00, 20
WHERE NOT EXISTS (SELECT 1 FROM product WHERE sku='SKU-001');

INSERT INTO stock (product_id, warehouse, qty)
SELECT p.id, 'MAIN', 100 FROM product p
WHERE p.sku='SKU-001'
  AND NOT EXISTS (SELECT 1 FROM stock s WHERE s.product_id=p.id AND s.warehouse='MAIN');

-- 审批阈值：采购单 > 5000 需 admin 审批
INSERT INTO approval_config (biz_type, threshold_amt, approver_role, enabled)
SELECT 'PURCHASE', 5000.00, 'ADMIN', 1
WHERE NOT EXISTS (SELECT 1 FROM approval_config WHERE biz_type='PURCHASE');

-- 销售暂不启用审批（阈值关掉）
INSERT INTO approval_config (biz_type, threshold_amt, approver_role, enabled)
SELECT 'SALE', 99999999.99, 'ADMIN', 0
WHERE NOT EXISTS (SELECT 1 FROM approval_config WHERE biz_type='SALE');

-- ========== 知识库文档（RAG 主数据；发布后推 Python 向量化） ==========
CREATE TABLE IF NOT EXISTS knowledge_doc (
    id          BIGINT PRIMARY KEY AUTO_INCREMENT,
    title       VARCHAR(200) NOT NULL,
    category    VARCHAR(50)  NOT NULL DEFAULT '通用',
    content     TEXT         NOT NULL,
    status      VARCHAR(16)  NOT NULL DEFAULT 'DRAFT',  -- DRAFT / PUBLISHED
    created_by  VARCHAR(64),
    updated_by  VARCHAR(64),
    created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- 门店私有文档 scope：store_id 为 NULL=全公司可见；非 NULL=仅该门店可见（检索侧过滤）
SET @c8 := (SELECT COUNT(*) FROM information_schema.columns WHERE table_schema=DATABASE() AND table_name='knowledge_doc' AND column_name='store_id');
SET @sql8 := IF(@c8=0, 'ALTER TABLE knowledge_doc ADD COLUMN store_id BIGINT NULL', 'SELECT 1');
PREPARE stmt8 FROM @sql8; EXECUTE stmt8; DEALLOCATE PREPARE stmt8;

-- 种子制度文档（幂等）




-- ========== 扩展域（ERP 补全） ==========

-- 仓库主数据
CREATE TABLE IF NOT EXISTS warehouse (
    id          BIGINT PRIMARY KEY AUTO_INCREMENT,
    code        VARCHAR(32) NOT NULL UNIQUE,
    name        VARCHAR(64) NOT NULL,
    region      VARCHAR(32),
    enabled     INT NOT NULL DEFAULT 1
);

-- 门店组织
CREATE TABLE IF NOT EXISTS store (
    id          BIGINT PRIMARY KEY AUTO_INCREMENT,
    code        VARCHAR(32) NOT NULL UNIQUE,
    name        VARCHAR(64) NOT NULL,
    region      VARCHAR(32),
    manager     VARCHAR(64),
    enabled     INT NOT NULL DEFAULT 1
);

-- 调拨单：中心仓 ↔ 区域仓
CREATE TABLE IF NOT EXISTS transfer_order (
    id           BIGINT PRIMARY KEY AUTO_INCREMENT,
    order_no     VARCHAR(32) NOT NULL UNIQUE,
    from_wh      VARCHAR(32) NOT NULL,
    to_wh        VARCHAR(32) NOT NULL,
    status       VARCHAR(24) NOT NULL DEFAULT 'DRAFT', -- DRAFT→SHIPPED→RECEIVED→COMPLETED | CANCELLED
    created_by   VARCHAR(64),
    created_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS transfer_item (
    id          BIGINT PRIMARY KEY AUTO_INCREMENT,
    order_id    BIGINT NOT NULL,
    product_id  BIGINT NOT NULL,
    qty         INT NOT NULL
);

-- 序列号（高价值单品）
CREATE TABLE IF NOT EXISTS stock_serial (
    id           BIGINT PRIMARY KEY AUTO_INCREMENT,
    serial_no    VARCHAR(64) NOT NULL UNIQUE,
    product_id   BIGINT NOT NULL,
    warehouse    VARCHAR(32) NOT NULL DEFAULT 'MAIN',
    status       VARCHAR(16) NOT NULL DEFAULT 'IN_STOCK', -- IN_STOCK/SOLD/RETURNED/TRANSFER
    ref_type     VARCHAR(32),
    ref_id       VARCHAR(64),
    created_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- 总账科目
CREATE TABLE IF NOT EXISTS gl_account (
    id          BIGINT PRIMARY KEY AUTO_INCREMENT,
    code        VARCHAR(16) NOT NULL UNIQUE,
    name        VARCHAR(64) NOT NULL,
    type        VARCHAR(16) NOT NULL, -- ASSET/LIABILITY/EQUITY/REVENUE/EXPENSE
    direction   VARCHAR(8) NOT NULL   -- DR/CR 余额方向
);

-- 凭证分录
CREATE TABLE IF NOT EXISTS gl_entry (
    id           BIGINT PRIMARY KEY AUTO_INCREMENT,
    voucher_no   VARCHAR(32) NOT NULL,
    entry_date   DATE NOT NULL,
    account_code VARCHAR(16) NOT NULL,
    debit        DECIMAL(14,2) NOT NULL DEFAULT 0,
    credit       DECIMAL(14,2) NOT NULL DEFAULT 0,
    ref_type     VARCHAR(32),
    ref_id       VARCHAR(64),
    remark       VARCHAR(255),
    created_by   VARCHAR(64),
    created_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- 销售发票
CREATE TABLE IF NOT EXISTS sales_invoice (
    id             BIGINT PRIMARY KEY AUTO_INCREMENT,
    invoice_no     VARCHAR(32) NOT NULL UNIQUE,
    sale_order_no  VARCHAR(32) NOT NULL,
    customer       VARCHAR(128),
    amount         DECIMAL(14,2) NOT NULL,      -- 不含税
    tax_rate       DECIMAL(5,4) NOT NULL DEFAULT 0.1300,
    tax_amount     DECIMAL(14,2) NOT NULL,
    total_amt      DECIMAL(14,2) NOT NULL,
    status         VARCHAR(16) NOT NULL DEFAULT 'DRAFT', -- DRAFT/ISSUED/VOID
    issued_by      VARCHAR(64),
    created_at     TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at     TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- 销售单挂门店
-- store_id 已存在则跳过（MySQL 不支持 ADD COLUMN IF NOT EXISTS）
SET @c := (SELECT COUNT(*) FROM information_schema.columns WHERE table_schema=DATABASE() AND table_name='sale_order' AND column_name='store_id');
SET @sql := IF(@c=0, 'ALTER TABLE sale_order ADD COLUMN store_id BIGINT', 'SELECT 1');
PREPARE stmt1 FROM @sql; EXECUTE stmt1; DEALLOCATE PREPARE stmt1;

-- ========== 扩展种子 ==========
INSERT INTO warehouse (code, name, region) SELECT 'MAIN','中心仓-华东','华东'
WHERE NOT EXISTS (SELECT 1 FROM warehouse WHERE code='MAIN');
INSERT INTO warehouse (code, name, region) SELECT 'SZ','区域仓-华南','华南'
WHERE NOT EXISTS (SELECT 1 FROM warehouse WHERE code='SZ');
INSERT INTO warehouse (code, name, region) SELECT 'BJ','区域仓-华北','华北'
WHERE NOT EXISTS (SELECT 1 FROM warehouse WHERE code='BJ');

INSERT INTO store (code, name, region, manager) SELECT 'SN-HD','苏宁杭州店','华东','张三'
WHERE NOT EXISTS (SELECT 1 FROM store WHERE code='SN-HD');
INSERT INTO store (code, name, region, manager) SELECT 'JD-BJ','京东北京仓','华北','李四'
WHERE NOT EXISTS (SELECT 1 FROM store WHERE code='JD-BJ');
INSERT INTO store (code, name, region, manager) SELECT 'TM-SH','天猫上海仓','华东','王五'
WHERE NOT EXISTS (SELECT 1 FROM store WHERE code='TM-SH');
INSERT INTO store (code, name, region, manager) SELECT 'GM-GZ','国美广州店','华南','赵六'
WHERE NOT EXISTS (SELECT 1 FROM store WHERE code='GM-GZ');

INSERT INTO gl_account (code, name, type, direction)
SELECT '1001','库存商品','ASSET','DR' FROM DUAL WHERE NOT EXISTS (SELECT 1 FROM gl_account WHERE code='1001');
INSERT INTO gl_account (code, name, type, direction)
SELECT '1122','应收账款','ASSET','DR' FROM DUAL WHERE NOT EXISTS (SELECT 1 FROM gl_account WHERE code='1122');
INSERT INTO gl_account (code, name, type, direction)
SELECT '1002','银行存款','ASSET','DR' FROM DUAL WHERE NOT EXISTS (SELECT 1 FROM gl_account WHERE code='1002');
INSERT INTO gl_account (code, name, type, direction)
SELECT '2202','应付账款','LIABILITY','CR' FROM DUAL WHERE NOT EXISTS (SELECT 1 FROM gl_account WHERE code='2202');
INSERT INTO gl_account (code, name, type, direction)
SELECT '6001','主营业务收入','REVENUE','CR' FROM DUAL WHERE NOT EXISTS (SELECT 1 FROM gl_account WHERE code='6001');
INSERT INTO gl_account (code, name, type, direction)
SELECT '6401','主营业务成本','EXPENSE','DR' FROM DUAL WHERE NOT EXISTS (SELECT 1 FROM gl_account WHERE code='6401');
INSERT INTO gl_account (code, name, type, direction)
SELECT '2221','应交税费','LIABILITY','CR' FROM DUAL WHERE NOT EXISTS (SELECT 1 FROM gl_account WHERE code='2221');

-- 知识库扩展制度


-- ========== 批次① 供应商与合同 ==========
CREATE TABLE IF NOT EXISTS supplier (
    id              BIGINT PRIMARY KEY AUTO_INCREMENT,
    code            VARCHAR(32) NOT NULL UNIQUE,
    name            VARCHAR(128) NOT NULL,
    contact         VARCHAR(64),
    phone           VARCHAR(32),
    region          VARCHAR(32),
    settlement_mode VARCHAR(16) NOT NULL DEFAULT 'BUY',  -- BUY 买断 / CONSIGN 代销
    credit_days     INT NOT NULL DEFAULT 30,             -- 账期天数
    enabled         INT NOT NULL DEFAULT 1,
    created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS supplier_contract (
    id            BIGINT PRIMARY KEY AUTO_INCREMENT,
    supplier_id   BIGINT NOT NULL,
    contract_no   VARCHAR(32) NOT NULL UNIQUE,
    contract_type VARCHAR(16) NOT NULL DEFAULT 'PURCHASE', -- PURCHASE 采购 / REBATE 返利
    title         VARCHAR(200) NOT NULL,
    terms         TEXT NOT NULL,                           -- 条款正文（比价/催收引用）
    rebate_clause VARCHAR(255),                            -- 返点条款摘要
    start_date    DATE,
    end_date      DATE,
    status        VARCHAR(16) NOT NULL DEFAULT 'ACTIVE',   -- ACTIVE / EXPIRED
    created_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

INSERT INTO supplier (code, name, contact, phone, region, settlement_mode, credit_days)
SELECT 'SUP-MIDEA', '美的小家电华东经销', '王经理', '13800000001', '华东', 'BUY', 30
WHERE NOT EXISTS (SELECT 1 FROM supplier WHERE code='SUP-MIDEA');
INSERT INTO supplier (code, name, contact, phone, region, settlement_mode, credit_days)
SELECT 'SUP-SUPOR', '苏泊尔炊具供应', '李经理', '13800000002', '华东', 'BUY', 45
WHERE NOT EXISTS (SELECT 1 FROM supplier WHERE code='SUP-SUPOR');
INSERT INTO supplier (code, name, contact, phone, region, settlement_mode, credit_days)
SELECT 'SUP-JDPOP', '京东POP代销合作', '陈运营', '13800000003', '华北', 'CONSIGN', 60
WHERE NOT EXISTS (SELECT 1 FROM supplier WHERE code='SUP-JDPOP');

INSERT INTO supplier_contract (supplier_id, contract_no, contract_type, title, terms, rebate_clause, start_date, end_date, status)
SELECT s.id, 'CT-2026-001', 'PURCHASE', '美的年度采购框架协议',
       '单价超过 10000 元的大单需双方书面确认；到货 7 日内验收，逾期视为合格；质量问题 15 日内可退换，运费供方承担；违约方按合同总额 5% 支付违约金。',
       '年度采购满 100 万返 3%，满 200 万返 5%（次季度对账结算）',
       '2026-01-01', '2026-12-31', 'ACTIVE'
FROM supplier s WHERE s.code='SUP-MIDEA'
  AND NOT EXISTS (SELECT 1 FROM supplier_contract WHERE contract_no='CT-2026-001');

INSERT INTO supplier_contract (supplier_id, contract_no, contract_type, title, terms, rebate_clause, start_date, end_date, status)
SELECT s.id, 'CT-2026-002', 'REBATE', '苏泊尔季度返利协议',
       '按季度实际回款额计算返利；次月 15 日前对账，确认后 30 日内以货款抵扣；跨季度订单不计入当季返利。',
       '季度回款 ≥50 万返 4%，≥100 万返 6%',
       '2026-01-01', '2026-12-31', 'ACTIVE'
FROM supplier s WHERE s.code='SUP-SUPOR'
  AND NOT EXISTS (SELECT 1 FROM supplier_contract WHERE contract_no='CT-2026-002');

-- ========== 批次① 应付 + 返利结算 ==========
CREATE TABLE IF NOT EXISTS payable (
    id                BIGINT PRIMARY KEY AUTO_INCREMENT,
    purchase_order_no VARCHAR(32) NOT NULL UNIQUE,
    supplier          VARCHAR(128) NOT NULL,
    total_amt         DECIMAL(14,2) NOT NULL,
    paid_amt          DECIMAL(14,2) NOT NULL DEFAULT 0,
    status            VARCHAR(16) NOT NULL DEFAULT 'OPEN',  -- OPEN / PARTIAL / PAID
    due_date          DATE NOT NULL,                        -- 账期到期日
    created_at        TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at        TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS payable_payment (
    id          BIGINT PRIMARY KEY AUTO_INCREMENT,
    payable_id  BIGINT NOT NULL,
    amount      DECIMAL(14,2) NOT NULL,
    method      VARCHAR(32) DEFAULT 'TRANSFER',
    actor       VARCHAR(64),
    created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS rebate_record (
    id            BIGINT PRIMARY KEY AUTO_INCREMENT,
    supplier      VARCHAR(128) NOT NULL,
    period        VARCHAR(16) NOT NULL,        -- 2026Q1
    expected_amt  DECIMAL(14,2) NOT NULL DEFAULT 0,
    received_amt  DECIMAL(14,2) NOT NULL DEFAULT 0,
    status        VARCHAR(16) NOT NULL DEFAULT 'PENDING', -- PENDING / RECEIVED
    note          VARCHAR(255),
    created_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

INSERT INTO payable (purchase_order_no, supplier, total_amt, paid_amt, status, due_date)
SELECT 'PO-2026-0001', '美的小家电华东经销', 18000.00, 6000.00, 'PARTIAL', '2026-12-20'
WHERE NOT EXISTS (SELECT 1 FROM payable WHERE purchase_order_no='PO-2026-0001');
INSERT INTO payable (purchase_order_no, supplier, total_amt, paid_amt, status, due_date)
SELECT 'PO-2026-0002', '苏泊尔炊具供应', 9500.00, 0.00, 'OPEN', '2026-12-10'
WHERE NOT EXISTS (SELECT 1 FROM payable WHERE purchase_order_no='PO-2026-0002');
INSERT INTO payable (purchase_order_no, supplier, total_amt, paid_amt, status, due_date)
SELECT 'PO-2026-0003', '京东POP代销合作', 4200.00, 4200.00, 'PAID', '2026-11-30'
WHERE NOT EXISTS (SELECT 1 FROM payable WHERE purchase_order_no='PO-2026-0003');

INSERT INTO rebate_record (supplier, period, expected_amt, received_amt, status, note)
SELECT '苏泊尔炊具供应', '2026Q4', 20000.00, 0.00, 'PENDING', '按季度回款 ≥100万返6% 预估'
WHERE NOT EXISTS (SELECT 1 FROM rebate_record WHERE supplier='苏泊尔炊具供应' AND period='2026Q4');
INSERT INTO rebate_record (supplier, period, expected_amt, received_amt, status, note)
SELECT '美的小家电华东经销', '2026Q3', 30000.00, 30000.00, 'RECEIVED', '年度框架满200万返5%已抵扣货款'
WHERE NOT EXISTS (SELECT 1 FROM rebate_record WHERE supplier='美的小家电华东经销' AND period='2026Q3');

-- ========== 批次① 客户信用（赊销账期） ==========
CREATE TABLE IF NOT EXISTS customer_credit (
    id           BIGINT PRIMARY KEY AUTO_INCREMENT,
    customer     VARCHAR(128) NOT NULL UNIQUE,
    credit_limit DECIMAL(14,2) NOT NULL DEFAULT 0,   -- 信用额度（0=未授信不拦）
    payment_days INT NOT NULL DEFAULT 30,            -- 账期天数
    enabled      INT NOT NULL DEFAULT 1,
    updated_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

INSERT INTO customer_credit (customer, credit_limit, payment_days)
SELECT '苏宁杭州店', 50000.00, 30 WHERE NOT EXISTS (SELECT 1 FROM customer_credit WHERE customer='苏宁杭州店');
INSERT INTO customer_credit (customer, credit_limit, payment_days)
SELECT '京东北京仓', 100000.00, 45 WHERE NOT EXISTS (SELECT 1 FROM customer_credit WHERE customer='京东北京仓');

-- receivable 增加到期日（账期）：到期日 = 挂账时点 + 客户账期天数
SET @c2 := (SELECT COUNT(*) FROM information_schema.columns WHERE table_schema=DATABASE() AND table_name='receivable' AND column_name='due_date');
SET @sql2 := IF(@c2=0, 'ALTER TABLE receivable ADD COLUMN due_date DATE', 'SELECT 1');
PREPARE stmt2 FROM @sql2; EXECUTE stmt2; DEALLOCATE PREPARE stmt2;

-- 供应商报价（比价数据源）
CREATE TABLE IF NOT EXISTS supplier_quote (
    id          BIGINT PRIMARY KEY AUTO_INCREMENT,
    supplier_id BIGINT NOT NULL,
    product_id  BIGINT NOT NULL,
    price       DECIMAL(12,2) NOT NULL,
    lead_days   INT NOT NULL DEFAULT 7,
    updated_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (supplier_id, product_id)
);

INSERT INTO supplier_quote (supplier_id, product_id, price, lead_days)
SELECT s.id, p.id, 265.00, 5 FROM supplier s, product p
WHERE s.code='SUP-MIDEA' AND p.sku='SKU-001'
  AND NOT EXISTS (SELECT 1 FROM supplier_quote q WHERE q.supplier_id=s.id AND q.product_id=p.id);
INSERT INTO supplier_quote (supplier_id, product_id, price, lead_days)
SELECT s.id, p.id, 258.00, 7 FROM supplier s, product p
WHERE s.code='SUP-SUPOR' AND p.sku='SKU-001'
  AND NOT EXISTS (SELECT 1 FROM supplier_quote q WHERE q.supplier_id=s.id AND q.product_id=p.id);
INSERT INTO supplier_quote (supplier_id, product_id, price, lead_days)
SELECT s.id, p.id, 272.00, 3 FROM supplier s, product p
WHERE s.code='SUP-JDPOP' AND p.sku='SKU-001'
  AND NOT EXISTS (SELECT 1 FROM supplier_quote q WHERE q.supplier_id=s.id AND q.product_id=p.id);

-- ========== 批次② 门店行级权限：用户绑定门店 ==========
SET @c3 := (SELECT COUNT(*) FROM information_schema.columns WHERE table_schema=DATABASE() AND table_name='sys_user' AND column_name='store_id');
SET @sql3 := IF(@c3=0, 'ALTER TABLE sys_user ADD COLUMN store_id BIGINT', 'SELECT 1');
PREPARE stmt3 FROM @sql3; EXECUTE stmt3; DEALLOCATE PREPARE stmt3;

-- 商品保修期（月）
SET @c4 := (SELECT COUNT(*) FROM information_schema.columns WHERE table_schema=DATABASE() AND table_name='product' AND column_name='warranty_months');
SET @sql4 := IF(@c4=0, 'ALTER TABLE product ADD COLUMN warranty_months INT NOT NULL DEFAULT 12', 'SELECT 1');
PREPARE stmt4 FROM @sql4; EXECUTE stmt4; DEALLOCATE PREPARE stmt4;

-- ========== 批次② 保修工单（SN 绑定 + 状态机） ==========
CREATE TABLE IF NOT EXISTS warranty_ticket (
    id            BIGINT PRIMARY KEY AUTO_INCREMENT,
    ticket_no     VARCHAR(32) NOT NULL UNIQUE,
    serial_no     VARCHAR(64) NOT NULL,
    product_id    BIGINT NOT NULL,
    customer      VARCHAR(128),
    contact       VARCHAR(64),
    purchase_date DATE,
    issue         VARCHAR(512) NOT NULL,
    status        VARCHAR(16) NOT NULL DEFAULT 'OPEN', -- OPEN→PROCESSING→RESOLVED→CLOSED | CANCELLED
    created_by    VARCHAR(64),
    created_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- ========== 批次② 盘点（快照 + 差异 + 确认调账） ==========
CREATE TABLE IF NOT EXISTS stocktake (
    id           BIGINT PRIMARY KEY AUTO_INCREMENT,
    stocktake_no VARCHAR(32) NOT NULL UNIQUE,
    status       VARCHAR(16) NOT NULL DEFAULT 'DRAFT', -- DRAFT→CONFIRMED | CANCELLED
    warehouse    VARCHAR(32) NOT NULL DEFAULT 'MAIN',
    created_by   VARCHAR(64),
    created_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    confirmed_at TIMESTAMP
);

CREATE TABLE IF NOT EXISTS stocktake_item (
    id           BIGINT PRIMARY KEY AUTO_INCREMENT,
    stocktake_id BIGINT NOT NULL,
    product_id   BIGINT NOT NULL,
    system_qty   INT NOT NULL,
    actual_qty   INT,                              -- 实盘数；DRAFT 时可空
    diff         INT GENERATED ALWAYS AS (actual_qty - system_qty) STORED
);

INSERT INTO warranty_ticket (ticket_no, serial_no, product_id, customer, contact, purchase_date, issue, status, created_by)
SELECT 'WT-2026-0001', 'SN-DEMO-0001', p.id, '苏宁杭州店', '张三', '2026-06-01',
       '电饭煲加热指示灯不亮', 'PROCESSING', 'operator'
FROM product p WHERE p.sku='SKU-001'
  AND NOT EXISTS (SELECT 1 FROM warranty_ticket WHERE ticket_no='WT-2026-0001');

-- ========== 批次③ 价格规则 + 促销 ==========
CREATE TABLE IF NOT EXISTS price_rule (
    id              BIGINT PRIMARY KEY AUTO_INCREMENT,
    product_id      BIGINT NOT NULL,
    customer_level  VARCHAR(16) NOT NULL,     -- GOLD / SILVER / NORMAL
    price           DECIMAL(12,2) NOT NULL,   -- 该等级成交价
    min_qty         INT NOT NULL DEFAULT 1,   -- 起批量
    enabled         INT NOT NULL DEFAULT 1,
    created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (product_id, customer_level, min_qty)
);

CREATE TABLE IF NOT EXISTS promo (
    id            BIGINT PRIMARY KEY AUTO_INCREMENT,
    name          VARCHAR(128) NOT NULL,
    promo_type    VARCHAR(16) NOT NULL,       -- REDUCE 满减 / GIFT 赠品
    threshold_amt DECIMAL(12,2) NOT NULL DEFAULT 0,
    off_amt       DECIMAL(12,2) NOT NULL DEFAULT 0,
    gift_note     VARCHAR(128),
    start_at      DATE,
    end_at        DATE,
    status        VARCHAR(16) NOT NULL DEFAULT 'ACTIVE',
    created_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

INSERT INTO price_rule (product_id, customer_level, price, min_qty)
SELECT p.id, 'GOLD', 255.00, 10 FROM product p WHERE p.sku='SKU-001'
  AND NOT EXISTS (SELECT 1 FROM price_rule r WHERE r.product_id=p.id AND r.customer_level='GOLD');
INSERT INTO price_rule (product_id, customer_level, price, min_qty)
SELECT p.id, 'SILVER', 268.00, 5 FROM product p WHERE p.sku='SKU-001'
  AND NOT EXISTS (SELECT 1 FROM price_rule r WHERE r.product_id=p.id AND r.customer_level='SILVER');
INSERT INTO price_rule (product_id, customer_level, price, min_qty)
SELECT p.id, 'NORMAL', 285.00, 1 FROM product p WHERE p.sku='SKU-001'
  AND NOT EXISTS (SELECT 1 FROM price_rule r WHERE r.product_id=p.id AND r.customer_level='NORMAL');

INSERT INTO promo (name, promo_type, threshold_amt, off_amt, gift_note, start_at, end_at, status)
SELECT '年末满减', 'REDUCE', 5000, 300, NULL, '2026-12-01', '2026-12-31', 'ACTIVE'
WHERE NOT EXISTS (SELECT 1 FROM promo WHERE name='年末满减');
INSERT INTO promo (name, promo_type, threshold_amt, off_amt, gift_note, start_at, end_at, status)
SELECT '买电饭煲送饭勺', 'GIFT', 299, 0, '赠原装饭勺×1', '2026-12-01', '2026-12-31', 'ACTIVE'
WHERE NOT EXISTS (SELECT 1 FROM promo WHERE name='买电饭煲送饭勺');

-- ========== 批次③ 配送物流 ==========
CREATE TABLE IF NOT EXISTS delivery (
    id            BIGINT PRIMARY KEY AUTO_INCREMENT,
    delivery_no   VARCHAR(32) NOT NULL UNIQUE,
    sale_order_no VARCHAR(32) NOT NULL,
    carrier       VARCHAR(64) DEFAULT '自配',
    status        VARCHAR(16) NOT NULL DEFAULT 'PICKED', -- PICKED→IN_TRANSIT→SIGNED | CANCELLED
    shipped_at    TIMESTAMP NULL,
    signed_at     TIMESTAMP NULL,
    created_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- ========== 批次③ 销售目标 ==========
CREATE TABLE IF NOT EXISTS sales_target (
    id         BIGINT PRIMARY KEY AUTO_INCREMENT,
    period     VARCHAR(16) NOT NULL,           -- 2026-12
    store_id   BIGINT,                         -- NULL=全公司
    target_amt DECIMAL(14,2) NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (period, store_id)
);

INSERT INTO sales_target (period, store_id, target_amt)
SELECT '2026-12', NULL, 50000.00
WHERE NOT EXISTS (SELECT 1 FROM sales_target WHERE period='2026-12' AND store_id IS NULL);

-- ========== 批次③ 通知（工作台） ==========
CREATE TABLE IF NOT EXISTS notification (
    id          BIGINT PRIMARY KEY AUTO_INCREMENT,
    ntype       VARCHAR(32) NOT NULL,          -- APPROVAL / WARRANTY / STOCK / TARGET
    title       VARCHAR(200) NOT NULL,
    content     VARCHAR(512),
    target_url  VARCHAR(128),
    is_read     INT NOT NULL DEFAULT 0,
    created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

INSERT INTO notification (ntype, title, content, target_url)
SELECT 'WARRANTY', '新保修工单待处理', 'WT-2026-0001 处理中：电饭煲加热指示灯不亮', 'quality'
WHERE NOT EXISTS (SELECT 1 FROM notification WHERE title='新保修工单待处理');

-- 商品多计量单位（箱/台）
SET @c5 := (SELECT COUNT(*) FROM information_schema.columns WHERE table_schema=DATABASE() AND table_name='product' AND column_name='unit');
SET @sql5 := IF(@c5=0, 'ALTER TABLE product ADD COLUMN unit VARCHAR(16) NOT NULL DEFAULT ''台'', ADD COLUMN box_size INT NOT NULL DEFAULT 1', 'SELECT 1');
PREPARE stmt5 FROM @sql5; EXECUTE stmt5; DEALLOCATE PREPARE stmt5;

-- ========== 补完③ 提成引擎（阶梯提成规则） ==========
CREATE TABLE IF NOT EXISTS commission_rule (
    id         BIGINT PRIMARY KEY AUTO_INCREMENT,
    min_achv   DECIMAL(6,4) NOT NULL,   -- 达成率下限（0.6000 = 60%）
    rate       DECIMAL(6,4) NOT NULL,   -- 提成比例（0.0100 = 1%）
    note       VARCHAR(128),
    UNIQUE (min_achv)
);
INSERT INTO commission_rule (min_achv, rate, note) SELECT 0.0000, 0.0050, '基本盘 0.5%'
WHERE NOT EXISTS (SELECT 1 FROM commission_rule WHERE min_achv=0.0000);
INSERT INTO commission_rule (min_achv, rate, note) SELECT 0.6000, 0.0100, '达成60% 1%'
WHERE NOT EXISTS (SELECT 1 FROM commission_rule WHERE min_achv=0.6000);
INSERT INTO commission_rule (min_achv, rate, note) SELECT 1.0000, 0.0150, '达标及以上 1.5%'
WHERE NOT EXISTS (SELECT 1 FROM commission_rule WHERE min_achv=1.0000);

-- ========== 补完⑦ 赠品真联动：promo 指向真实商品 ==========
SET @c6 := (SELECT COUNT(*) FROM information_schema.columns WHERE table_schema=DATABASE() AND table_name='promo' AND column_name='gift_product_id');
SET @sql6 := IF(@c6=0, 'ALTER TABLE promo ADD COLUMN gift_product_id BIGINT, ADD COLUMN gift_qty INT NOT NULL DEFAULT 1', 'SELECT 1');
PREPARE stmt6 FROM @sql6; EXECUTE stmt6; DEALLOCATE PREPARE stmt6;

-- 销售单折扣列（满减出库时落账）
SET @c7 := (SELECT COUNT(*) FROM information_schema.columns WHERE table_schema=DATABASE() AND table_name='sale_order' AND column_name='discount');
SET @sql7 := IF(@c7=0, 'ALTER TABLE sale_order ADD COLUMN discount DECIMAL(14,2) NOT NULL DEFAULT 0', 'SELECT 1');
PREPARE stmt7 FROM @sql7; EXECUTE stmt7; DEALLOCATE PREPARE stmt7;

-- 赠品商品（真实库存，联动扣减）
INSERT INTO product (sku, name, category, unit_price, cost_price, safety_qty, unit, box_size, warranty_months)
SELECT 'SKU-GIFT', '原装饭勺（赠品）', '配件', 9.90, 2.00, 10, '个', 10, 6
WHERE NOT EXISTS (SELECT 1 FROM product WHERE sku='SKU-GIFT');
INSERT INTO stock (product_id, warehouse, qty)
SELECT p.id, 'MAIN', 50 FROM product p WHERE p.sku='SKU-GIFT'
  AND NOT EXISTS (SELECT 1 FROM stock s WHERE s.product_id=p.id AND s.warehouse='MAIN');

-- 把赠品促销挂到真实商品（联动扣库存）
UPDATE promo p JOIN product g ON g.sku='SKU-GIFT'
SET p.gift_product_id = g.id, p.gift_qty = 1
WHERE p.name='买电饭煲送饭勺' AND p.gift_product_id IS NULL;

-- ========== 黑马移植①：限时秒杀（呆滞/临期清仓抢购） ==========
CREATE TABLE IF NOT EXISTS seckill_activity (
    id            BIGINT PRIMARY KEY AUTO_INCREMENT,
    product_id    BIGINT NOT NULL,
    title         VARCHAR(128) NOT NULL,
    orig_price    DECIMAL(12,2) NOT NULL,
    seckill_price DECIMAL(12,2) NOT NULL,
    stock         INT NOT NULL,                 -- 秒杀号牌数（Redis 预热同值）
    start_at      DATETIME NOT NULL,
    end_at        DATETIME NOT NULL,
    status        VARCHAR(16) NOT NULL DEFAULT 'ACTIVE', -- ACTIVE / ENDED
    created_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- 秒杀订单（Stream 消费者落库的独立单据，特价不走普通促销）
CREATE TABLE IF NOT EXISTS seckill_order (
    id           BIGINT PRIMARY KEY AUTO_INCREMENT,
    order_no     VARCHAR(32) NOT NULL UNIQUE,
    activity_id  BIGINT NOT NULL,
    product_id   BIGINT NOT NULL,
    qty          INT NOT NULL DEFAULT 1,
    unit_price   DECIMAL(12,2) NOT NULL,
    buyer        VARCHAR(64) NOT NULL,          -- 抢购人（登录名）
    status       VARCHAR(16) NOT NULL DEFAULT 'CREATED', -- CREATED/FAILED
    created_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- 种子：呆滞品清仓秒杀（接已有的呆滞库存场景）
INSERT INTO seckill_activity (product_id, title, orig_price, seckill_price, stock, start_at, end_at, status)
SELECT p.id, CONCAT('限时抢购·', p.name, ' 清仓价'), p.unit_price, ROUND(p.unit_price * 0.7, 2),
       20, DATE_ADD(NOW(), INTERVAL 1 DAY), DATE_ADD(NOW(), INTERVAL 8 DAY), 'ACTIVE'
FROM product p WHERE p.sku = 'SKU-001'
  AND NOT EXISTS (SELECT 1 FROM seckill_activity WHERE product_id = p.id);

-- ========== 黑马移植②：GEO 就近门店/仓（Redis GEO） ==========
-- 门店：经纬度 + 类型（LINE线下进GEO；ONLINE线上仓不参与附近搜索）
SET @c9 := (SELECT COUNT(*) FROM information_schema.columns WHERE table_schema=DATABASE() AND table_name='store' AND column_name='lat');
SET @sql9 := IF(@c9=0, 'ALTER TABLE store ADD COLUMN lat DECIMAL(10,6) NULL, ADD COLUMN lng DECIMAL(10,6) NULL, ADD COLUMN store_type VARCHAR(8) NOT NULL DEFAULT ''LINE''', 'SELECT 1');
PREPARE stmt9 FROM @sql9; EXECUTE stmt9; DEALLOCATE PREPARE stmt9;

SET @c10 := (SELECT COUNT(*) FROM information_schema.columns WHERE table_schema=DATABASE() AND table_name='warehouse' AND column_name='lat');
SET @sql10 := IF(@c10=0, 'ALTER TABLE warehouse ADD COLUMN lat DECIMAL(10,6) NULL, ADD COLUMN lng DECIMAL(10,6) NULL', 'SELECT 1');
PREPARE stmt10 FROM @sql10; EXECUTE stmt10; DEALLOCATE PREPARE stmt10;

UPDATE store SET lat=30.2741, lng=120.1551, store_type='LINE'  WHERE code='SN-HD';
UPDATE store SET lat=23.1291, lng=113.2644, store_type='LINE'  WHERE code='GM-GZ';
UPDATE store SET lat=39.9042, lng=116.4074, store_type='ONLINE' WHERE code='JD-BJ';
UPDATE store SET lat=31.2304, lng=121.4737, store_type='ONLINE' WHERE code='TM-SH';

UPDATE warehouse SET lat=30.2741, lng=120.1551 WHERE code='MAIN';
UPDATE warehouse SET lat=23.1291, lng=113.2644 WHERE code='SZ';
UPDATE warehouse SET lat=39.9042, lng=116.4074 WHERE code='BJ';
