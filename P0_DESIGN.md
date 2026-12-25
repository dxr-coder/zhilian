# P0 设计冻结 · 进销存智能中台（JinxiaoCun）

> 定位：传统 Java 进销存主干 + AI 赋能层（问数 / OCR / 补货建议）
> 技术：SpringBoot 单体 + FastAPI AI 服务（双进程 REST）
> 基于：桌面 RAG 项目改造（约 40%）+ 新写问数链路（约 40%）+ 周边（20%）
> 状态：P0 冻结稿

---

## 0. 一句话

**给传统进销存装上大脑——Java 管交易和账，AI 管理解和建议。**

设计原则：**确定性流程走 Java（下单/扣库存/审批/权限绝不让模型插手）；不确定性理解走 AI（问数、识别、建议）。**

---

## 1. 功能模块（12 域）

| # | 域 | 核心功能 | AI |
|---|---|---|---|
| 1 | 主数据 | 商品/SKU、分类、供应商、客户、仓库库位、员工角色 | — |
| 2 | 采购 | 采购申请→采购单状态机→到货入库→退货→对账 | OCR 入库单预填 |
| 3 | 销售 | 报价单→销售单状态机→出库→退货→借欠核销 | — |
| 4 | 库存 | 实时库存、流水、盘点、调拨、安全库存、批次效期 | 补货/呆滞/异常建议 |
| 5 | 财务 | 收付款、应收应付账龄、费用、月结、发票登记 | 发票 OCR |
| 6 | 审批配置 | 审批链、金额阈值、单号规则（配置中心） | — |
| 7 | 报表看板 | 经营/销售/采购/库存/财务报表 + 导出 | **经营问数** |
| 8 | 消息任务 | 待办、低库存/超期应收/审批超时预警 | 异常解释（LLM） |
| 9 | 系统 | RBAC、数据范围、备份导入导出、系统参数 | — |
| 10 | AI-问数 | 自然语言→SQL→沙箱执行→图表+口径 | ★核心 |
| 11 | AI-OCR | 发票/入库单拍照→字段抽取→预填 | ★ |
| 12 | AI-知识 | 制度流程 RAG 问答（轻量可选） | 可选 |

### 关键状态机

**采购单：** draft → ordered → partial_received → received → stocked；异常 cancelled / returned  
**销售单：** draft → approved → shipped → completed；异常 cancelled  
**库存流水：** in / out / adjust / transfer（只增不改，审计友好）  
**审批：** pending → approved / rejected；配置中心改阈值与步骤  

---

## 2. 数据表清单（MySQL）

### 主数据
- `sys_user` / `sys_role` / `sys_user_role` / `sys_menu`
- `product` / `product_sku` / `category` / `brand`
- `supplier` / `customer`
- `warehouse` / `warehouse_loc`

### 采购
- `purchase_apply`（申请）
- `purchase_order` / `purchase_order_item`（状态机字段 status）
- `purchase_receipt` / `purchase_receipt_item`（到货）
- `purchase_return`
- `supplier_reconcile`（对账）

### 销售
- `sale_quote` / `sale_quote_item`
- `sale_order` / `sale_order_item`（status + discount 审批）
- `sale_outbound`（出库→扣库存）
- `sale_return`
- `debit_note`（借欠）/ `payment_writeoff`（核销）

### 库存
- `stock`（warehouse_id, sku_id, qty, safety_qty）
- `stock_flow`（direction, qty, ref_type, ref_id）
- `stock_check` / `stock_check_item`（盘点）
- `stock_transfer`（调拨）

### 财务
- `finance_receipt` / `finance_payment`（收付款）
- `ar_ledger` / `ap_ledger`（应收应付）
- `expense`（费用）
- `monthly_close`（月结）
- `invoice_record`（发票，含 ocr_json 字段）

### 审批与配置
- `approval_flow` / `approval_instance`
- `config_item`（阈值、单号规则、安全库存默认值）

### 报表与审计
- `audit_log`（who/when/what/before/after）
- `sys_param`

### AI 侧（Python 也可读，或 Java 写库）
- `ai_semantic_metric`（指标定义：name, expr, tables, dims, doc）
- `ai_query_log`（question, sql, status, latency_ms, user_id, error）
- `ai_gold_qa`（question, expected_sql/answer, tags）— 评测金标
- `ai_ocr_task`（image_path, extracted_json, status, target_ref）
- `ai_suggest`（type=replenish|stagnant|anomaly, payload, status）

---

## 3. AI 图节点（LangGraph · 问数主链）

改自桌面 graph2，节点如下：

```
START
  → understand        【新写】意图+指标+维度+时间 解析（structured output）
  → load_schema       【新写】按指标取表结构+语义层定义
  → retrieve_context  【改桌面】口径文档 RAG（Milvus）
  → generate_sql      【新写】NL2SQL
  → validate_sql      【新写】语法/表名/只读检查（规则）
  → execute_sandbox   【新写】只读账号+行权限+LIMIT+超时 试跑
       │
       ├─ ok → explain_result 【新写】数字+图+口径解释 → END
       └─ err → repair_sql    【改桌面】错误信息→改写（≤2 次）
                    │
                    ├─ ok → execute_sandbox
                    └─ 超限 → clarify_or_fail 【新写】反问澄清/诚实失败
```

**旁路（后续 P4）：** ocr_extract 图、replenish_suggest 定时任务

**桌面可复用文件映射：**
| 桌面 | 新项目 |
|---|---|
| graph2/transform_query_node.py | repair_sql |
| graph2/grade_*_chain.py | validate_sql / explain 校验 |
| graph2/query_route_chain.py | understand（结构化输出思路） |
| documents/milvus_db.py | retrieve_context |
| agent/ + 会话历史 | 问数会话（可后置） |

---

## 4. 目录结构

```
jinxiaocun/
├── README.md
├── P0_DESIGN.md                 # 本文件
├── docker-compose.yml           # mysql + redis + milvus(可选) + java + python
│
├── backend/                     # Java 单体 SpringBoot
│   ├── pom.xml
│   └── src/main/java/com/jxc/
│       ├── JxcApplication.java
│       ├── config/              # 鉴权、异常、OpenAPI
│       ├── common/              # Result、审计切面
│       ├── sys/                 # 用户/角色/菜单/参数
│       ├── master/              # 商品/供应商/客户/仓库
│       ├── purchase/            # 采购域（状态机）
│       ├── sale/                # 销售域（状态机）
│       ├── stock/               # 库存+乐观锁扣减+流水
│       ├── finance/             # 收付款/账龄/月结/发票
│       ├── approval/            # 审批链+配置
│       ├── report/              # 报表聚合
│       └── ai/                  # 问数代理API、OCR接收、suggest、语义层CRUD
│
├── ai-service/                  # Python FastAPI（桌面RAG改造）
│   ├── requirements.txt
│   └── app/
│       ├── main.py              # FastAPI 入口
│       ├── api/                 # /nl2query /ocr /suggest /chat
│       ├── graph/               # 问数 LangGraph（上节节点）
│       ├── nl2sql/              # prompt、schema_linker、repair
│       ├── sandbox/             # 只读执行、行权限注入、超时
│       ├── rag/                 # 口径检索（改桌面 documents+tools）
│       ├── ocr/                 # 发票/入库单抽取
│       ├── suggest/             # 安全库存/呆滞/异常规则+LLM解释
│       ├── llm/                 # 网关：多档、降级、记账
│       └── seed/                # 指标种子、制度md、金标问句
│
├── web/                         # React + TS + Vite（可后置）
│   └── src/
│       ├── pages/               # 登录、看板、采购、销售、库存、财务、问数、设置
│       ├── api/
│       └── components/
│
└── docs/
    ├── INTERVIEW_30S.md         # 30秒/数字卡/防串台（P5）
    └── ER.md                    # 表关系
```

---

## 5. 双栈衔接（面试必背）

```
前端
 ├─ 业务操作（JWT）────────────► Java :8081
 │                                状态机/审批/库存/财务 → MySQL
 │
 └─ 问数/OCR/建议 ────────────► Python :8000
                                  LangGraph + RAG + 沙箱
                                       │
                                       │ 执行SQL：走 Java 下发的
                                       │ 只读凭证/或只读账号+行权限
                                       ▼
                                  业务库只读副本
写建议单/落业务 ──REST────────► Java 校验后写 MySQL（AI不直写）
```

**一句话：** 「AI 不直连生产业务库；问数走沙箱只读；写建议单必须回 Java 校验落库。」

---

## 6. 分期计划

| 阶段 | 内容 | 完成标准 |
|---|---|---|
| **P0** | 本设计冻结 | 你确认 |
| **P1** | Python 问数骨架：understand→generate→validate→execute_mock→repair | 用假库跑通一问一答 |
| **P2** | Java 主干：master+purchase+sale+stock 乐观锁+审批 | 能演示采购入库、销售扣库存 |
| **P3** | 联调：Java JWT→问数代理；AI 建议单回写；前端 3 页 | 端到端 demo |
| **P4** | OCR + 补货建议 + 看板 + 财务模块补全 | 三个 AI 落点可点 |
| **P5** | 金标 30 问、指标、30秒文案、简历条目 | 可写进简历 |

**依赖：** 本机 conda（researchflow）· 不新建 venv · 包安装先请示。

---

## 7. 待你确认（P0 出门条件）

- [ ] 模块 12 域 OK？
- [ ] 表清单 OK（可砍：批次效期、借欠可后置）？
- [ ] 目录名 `jinxiaocun` / 路径 `03-projects/jinxiaocun` OK？
- [ ] 先 P1（Python）还是先 P2（Java）？

**确认后立刻开 P1。**
