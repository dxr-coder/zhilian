<div align="center">

# 智链 · 小家电智能供应链平台

**进销存 ERP + AI 赋能层 · NL2SQL 自然语言查数 · 高并发交易一致性**

*采购 / 销售 / 库存 / 财务 / 审批 / 售后全链路管理，库存超卖 0，自然语言查数据*

![Java](https://img.shields.io/badge/Java-21-orange)
![Spring Boot](https://img.shields.io/badge/Spring%20Boot-3.2-green)
![Python](https://img.shields.io/badge/Python-3.11-blue)
![React](https://img.shields.io/badge/React-18-blue)
![Milvus](https://img.shields.io/badge/Milvus-Lite-purple)
![LangGraph](https://img.shields.io/badge/LangGraph-0.2-red)
![MySQL](https://img.shields.io/badge/MySQL-8.0-blue)

</div>

---

## 一句话

> 确定性流程走 Java，不确定性理解走 AI。AI 不碰写库权限（S2S 只读令牌只认 GET）。

---

## 架构

```
┌─────────────────────────────────────────────────────────────────┐
│                  React + Vite + TS + Tailwind                   │
│                  顶部下拉导航 · 21 子页                           │
└──────────────────────────┬──────────────────────────────────────┘
                           │ JWT Bearer
          ┌────────────────┼────────────────┐
          ▼                                 ▼
┌─────────────────────┐           ┌─────────────────────┐
│   Java :8081        │           │  Python :8000       │
│                     │  X-Req-Id │                     │
│  状态机/乐观锁       │──────────▶│  NL2SQL 问数         │
│  金额审批/RBAC       │           │  RAG 制度问答        │
│  门店行级权限        │           │  26 工具 + 9 Agent   │
│  应收应付/授信 409   │           │  经营诊断报告        │
│  盘点/保修/秒杀      │           │  Tavily 网络检索     │
│                     │           │  视觉 OCR            │
│  MySQL 8            │           │                     │
│  MyBatis XML        │           │  Milvus Lite        │
│  Redis 5            │           │  LangGraph          │
└─────────────────────┘           └─────────────────────┘
```

---

## 核心能力

<table>
<tr>
<td width="50%">

### 交易一致性

- **乐观锁** — version + 条件 UPDATE 防超卖
- **分布式锁** — SET NX + Lua 原子扣减
- **50 线程并发** — 实测 **超卖 0**
- **审批链** — 金额阈值服务端强制拦截（409）

</td>
<td width="50%">

### NL2SQL 自然语言查数

- **Schema 裁剪** — 只检索相关表结构
- **SQL 静态校验** — 只读/白名单/强制 LIMIT
- **LangGraph 状态图** — 理解→生成→校验→执行→修复
- **修复上限 2 次** — 防死循环

</td>
</tr>
<tr>
<td width="50%">

### RAG 知识库

- **Milvus 双路检索** — bge-m3 + BM25 混合
- **RRF 融合 + 精排** — Cross-Encoder
- **语义缓存** — 余弦相似度 ≥0.90

</td>
<td width="50%">

### 多 Agent 编排

- **26 个业务工具** — 查库存/销售/财务/调拨等
- **9 个专用 Agent** — 风险/比价/付款/催收/保修等
- **意图分类路由** — 兜底 Agent 兜底

</td>
</tr>
</table>

---

## 评测终分

<div align="center">

| 层级 | 指标 | 结果 |
|:---:|:---|:---:|
| **金标** | 254 题（正例 224 / 拒答 20 / 库外 10） | — |
| **检索** | Hit@5 | **0.969** |
| | Hit@1 | **0.942** |
| **行为** | 域外/近域干扰样本正确拒答率 | **100%**（30 条负例） |
| **生成** | RAGAS faithfulness | **0.896** |
| | RAGAS context_precision | **0.935** |
| **并发** | 50 线程超卖 | **0** |
| **压测** | 读接口 QPS @10 并发 | **379-472** |
| | p99 延迟 | **≤85ms** |
| **测试** | Java + Python | **40/40 + 76** 全绿 |

</div>

---

## 快速启动

### 环境要求

| 依赖 | 版本 |
|:---|:---|
| Java | 21+ |
| Python | 3.11+（conda researchflow） |
| MySQL | 8.0+（库 `jxc`） |
| Redis | 5.0+（D:\Redis5） |
| Node | 18+ |

### 启动顺序：Python → Java → 前端

```bash
# 1) Python AI（Milvus Lite 单进程锁：跑评测前须先停 uvicorn）
cd ai-service
export HF_HOME=D:/huggingface_cache HF_HUB_OFFLINE=1
python -m uvicorn app.main:app --port 8000

# 2) Java
cd backend
mvn spring-boot:run
# ✅ 端口 8081

# 3) 前端
cd frontend
npm install
npm run dev
# ✅ http://localhost:5173
```

### Docker 一键

```bash
docker compose up --build
```

### 演示账号

| 用户 | 密码 | 角色 |
|:---|:---|:---|
| admin | admin123 | 审批 / 改阈值 / 看全部门店 |
| operator | op123 | 建单 / 出库 / 退货 / 收款 |
| viewer | view123 | 只读 + 问数 |

---

## 测试

> 单测走独立库 **jxc_test**，不污染演示库 `jxc`。

```bash
# Java 40 个测试
cd backend && mvn test

# Python 76 个测试（LLM 全部 fake 注入，无需密钥）
cd ai-service && python -m pytest tests/ -q

# 金标回归 + 答案正确性（需要 .env 里的 LLM 密钥）
python scripts/gold_regression.py

# 跨服务 E2E（需 Java+Python 已起）
python scripts/e2e_smoke.py
```

---

## 功能地图

**业务模块**：供应商·合同比价 / 应付·结算·返利 / 赊销·授信·催收 / 多门店行级权限 / 保修工单 / 盘点 / 价格·促销·赠品 / 配送物流 / 待办·通知 / 库存策略 ABC·呆滞 / 目标·提成 / 多计量·CSV·Excel 交换 / 经营诊断报告 Agent

**AI 层**：26 工具 · 9 专用 Agent · RAG 满血链路（unstructured 解析 → 语义分块 → Milvus 混合检索 → RRF → 双评闭环 → Tavily 库外兜底）

**Redis 六结构移植**：限时秒杀（Lua 原子扣减）· GEO 就近门店 · 销量热榜 ZSet · 关注 + 到货 Feed

---

## 项目结构

```
jinxiaocun/
├── backend/              Spring Boot 3（Java 40 tests · Flyway 迁移）
│   └── src/main/java/com/jxc/
│       ├── auth/ sale/ purchase/ stock/ finance/ approval/
│       ├── supplier/ payable/ warranty/ stocktake/ promo/
│       ├── delivery/ seckill/ hot/ feed/ geo/ agent/ rag/
├── ai-service/           FastAPI（Python 76 tests）
│   ├── app/{graph, rag, agent, api, ocr}/
│   ├── data/             评测集 + 结果
│   └── tests/ + scripts/
├── frontend/             React 21 子页（顶部下拉导航）
├── scripts/              rag_eval / load_test / bulk_ingest
├── docs/                 变更文档
└── docker-compose.yml
```

---

## 生产化

| 项 | 说明 |
|:---|:---|
| **接口文档** | http://localhost:8081/swagger-ui.html（115 接口） |
| **指标** | `GET /actuator/prometheus` · `GET /actuator/health` |
| **备份** | `bash scripts/backup.sh`（MySQL+Redis+Milvus 三件套） |
| **数据库迁移** | Flyway（禁止改旧迁移，新增只加文件） |
| **安全** | BCrypt 密码 · JWT 吊销 · 密钥全走环境变量 · 审计哈希链 |

---

<div align="center">

**License** MIT

</div>
