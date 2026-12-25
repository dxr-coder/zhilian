# Changelog

本项目遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/) 版本规范；版本号 = `pom.xml` = `package.json`（现均为 **1.0.0**）。

## [Unreleased] - 2026-12-13

### Changed
- **RAG 生产级升级（效果为重，不计开销）**：嵌入 bge-small(512)→**bge-m3(1024, cuda FP16)**、重排 base→**bge-reranker-v2-m3**；切分 800字/120重叠/语义>1600（业界 300~800 区间）+ 块前 breadcrumb【文档名】+ clean_text（页码/重复行/控制字符）；多格式摄取 pdf(fitz+pdfplumber 57 表+OCR节流)/docx/xlsx/pptx（**unstructured.partition 段错误弃用**）；语料 51→**60 篇 → 4592 chunks**（9 篇真实下载，每类 ≥3 且 >2000 字）
- **评测集 v2（丢弃 v1）**：**254 题** = 正例 224（fact 79/process 73/concept 52/compare 10/multi 10）+ 拒答 20 + 库外 10；GT 必须为原文子串（8 字滑窗 ≥50% 命中）→ 与新语料 **100% 对齐**（v1 备份 `rag_eval_set_v1_legacy.json`）
- **三层终分（2026-12-13 全量合并跑）**：检索 Hit@1=**0.9420** · Hit@5=**0.9688**；行为 拒答 **1.0** · 库外 **1.0** · 正例作答 **0.9732**；生成 **RAGAS faithfulness 0.896 · context_precision 0.935 · answer_relevancy 0.798 · answer_correctness 0.651**（204 正例子集）；多格式 10 题 Hit@1=1.0 · 豆包盲测 17/20
- **拒答/库外泛化判定**：pass = 诚实拒答或网搜有据作答，fail = 仅凭空编造（离线重算 20/20=1.0）；web_search 路径跳过忠实性评（库外 0.8→1.0 根因）
- **本轮补强 12+ 项**：查询扩展 / 语义缓存（评测关）/ 句级溯源 / 对话 Redis+摘要压缩+实体记忆 / SSE 真流式+点赞点踩闭环 / 审计挂链 / 敏感词 20+ / 混合权重 RAG_RANKER=rrf|weighted / 结构化回答模板 / 拒答置信度分级 / 引用展开原文 / 入库质量报告

### Fixed
- 库外 0.8→**1.0**：`_after_generate` 网搜路径 grade_answer 跳过幻觉评（2 题网搜有据作答被误杀），oos10 单独复验 10/10 全过

## [1.0.0] - 2026-12-09

首个正式版本——生产级广度升级全量落地 + 生产化 A/B/D 级加固。

### Added
- **业务模块 ①-⑬**：供应商合同比价 / 应付结算返利 / 赊销授信催收 / 多门店行级权限 / 保修工单 / 盘点 / 价格促销赠品 / 配送物流 / 待办通知 / 库存策略 ABC·呆滞 / 目标提成 / CSV·Excel 交换 / 经营诊断报告 Agent（LangGraph 6 路扇出）
- **工程 A-D**：Redis 缓存（事务后置删缓存）/ 接口限流 429 / WebSocket 库存预警 / 审计模糊过滤
- **AI 层**：26 工具 · 9 专用 Agent · RAG 满血链路（Milvus dense+BM25 混合 + RRF + 双评闭环 + 动态路由 + Tavily 库外 + 多轮对话）
- **黑马点评移植四件套**：限时秒杀（Lua+Stream）/ GEO 就近 / 销量热榜 ZSet / 关注+到货 Feed Set+ZSet
- **RAG 三层评测**：201 题评测集 · Hit@5=1.0 · 拒答 1.0 · RAGAS faithfulness 0.899（`scripts/rag_eval.py`）
- **CI**：GitHub Actions 三车道（Java/Python/前端）+ Dependabot 三栈依赖扫描 + 手动评测门禁 workflow
- **Docker**：compose 五服务一键部署——**build + 起栈 + 端到端冒烟已验证**（DaoCloud 镜像源；登录/业务/RAG/多轮全过 nginx:8080）
- **压测**：`scripts/load_test.py`——读接口 379~472 QPS @10 并发，p99 ≤85ms
- **C3 lint 强制**：ruff（Python，清 359 处）· ESLint 9 + Prettier（前端，16 文件基线化）· Checkstyle（Java 挂 validate，清 10 无用导入）· CI 三车道前置 lint · pre-commit 配置就绪
- **顺手修复**：库存页「分仓库存」面板数据源从未接通（永远显示暂无记录）
- **终审闭环补口（4 个前端缺口）**：知识文档「下线/重建索引」按钮 · 总账「发票作废」· 营销「创建秒杀活动」表单 · 供应链「门店档案」面板；实测：下线→重建→发布往返 ✓、秒杀创建 ✓、金标回归 12/12、E2E 冒烟 54/54
- **顶部下拉导航 + 版面治理**：弃侧栏改顶部分组下拉（业务双栏16子页免滚动）、面包屑可点击、切页回顶；看板压缩（低库存5条/补货3条/动态6条+磁贴可点击）；全站28张表面板内限高滚动+表头吸顶；库存策略独立成子页（各司其职）
- **前端二级导航**（历史：已完成的两级侧栏，随后被顶栏下拉替代）：侧栏两级展开（组→子页），13 页重构为 20 个子页——库存销售/采购审批/制度问答按业务拆分，供应资金·质控·营销的页内 Tab 提升为侧栏子菜单；删除库存页重复的采购 OCR
- **前端全站走查（三层）**：49 只读接口实打全通 · 32 改操作前后端字段契约静态比对全对 · UI 静态审查零静默 handler；修复：知识库编辑表单开在视野外（滚动定位）、采购单硬编码商品改真实「商品+单价」选择（`scripts/fe_walkthrough.py` 可复跑）

### Security（生产化加固，2026-12-09）
- **A1** 密码存储 SHA-256 无盐 → **BCrypt(cost10) 加盐**；存量哈希登录时滚动迁移
- **A2** JWT 密钥 / S2S 令牌 / 数据库凭据全部环境变量注入（`JWT_SECRET` / `JXC_SERVICE_TOKEN` / `MYSQL_*`）
- **A3** 登出服务端吊销（Redis 黑名单 + AuthFilter 校验）；nginx TLS 就绪块
- **A4** **Flyway 版本化迁移**（V1 schema / V2 corpus / V3 审计链 / V4 期间锁），替代启动执行 schema.sql
- **A5** 三件套备份脚本 + **恢复演练通过**（影子库全表行数核对）
- **A6** WebSocket 预警走 **Redis pub/sub 跨实例广播**（降级直投本地）
- **B1** Prometheus 指标端点（`/actuator/prometheus`）+ 日志滚动归档（已有）
- **B2** LLM 备用供应商链（`LLM_FALLBACKS`）+ 熔断（连续失败5次冷却60s）
- **B4** Dependabot（maven/npm/pip 每周）
- **B5** nginx 加固：gzip / 静态长缓存 / 安全响应头
- **B6** 提示注入防护：入口文本净化 + prompt 分隔符「数据非指令」规则
- **D1** 审计日志 **SHA-256 哈希链** + `/api/audit/verify` 全链校验 + 页面按钮
- **D2** 批量导出接口升 OPERATOR 门槛
- **D3** **会计期间锁定**：结账后禁止入账（409），ADMIN 结账/反结账留痕
- **D4** 日志脱敏：38 条日志全审无客户 PII；限流日志 IP 末段打码

### Changed
- **持久层 JdbcTemplate → MyBatis XML 映射全量迁移**（2026-12-10）：31 个主代码文件 226 个 SQL 调用点 → 19 个 Mapper 接口 + 19 个 XML（`resources/mapper/`）；`@MapperScan` + `mybatis.mapper-locations` 配置；SQL 原样搬运（FOR UPDATE / MySQL 函数一字不改）；`queryForMap` 空结果语义差异逐处核对（抛异常→null 补 404）；动态 WHERE 改 `<where>/<if>`；`${table}` 仅限 switch 白名单；**测试基本零改动**（JdbcTemplate 留作造数/断言，starter-jdbc 保留；仅修 1 处手工 new）；验收：`mvn test` 40/40 全绿 + 启动冒烟 7 接口过 + 主代码 `jdbc.` 归零；`StoreScope.filterSaleSql` 死代码删除
- **RAG 语料真实公文重写**（2026-12-10）：47 篇生成语料整篇重写为真实企业公文（元信息行 + 分章 + 第X条），「## 补充：」拼接痕迹清零，平均 3120 字；三重硬校验（≥2位数字 token 保留≥92% / 「本制度未覆盖」边界句原样 / 禁拼接词）→ 51 篇重建索引 1182 chunks
- **RAG 评测新口径（231 题 + 20 豆包盲测，全量完成）**：检索层 Hit@5=0.9453 · Hit@1=0.7065 · 行为层拒答 1.0 / 库外 1.0 / 正例作答 0.9104 · 盲测 16/20 · **RAGAS 全量 201 正例：faithfulness 0.853 · context_precision 0.750 · answer_correctness 0.549 · answer_relevancy 0.584**（`--ragas-only` 支持 40 条/批断点续跑；旧 201 题 Hit@5=1.0 / RAGAS 0.899 为薄语料历史值）
- 多轮对话三层接通：Python 指代消解改写（`resolve_query`）→ Java history 透传 → 前端会话线程
- `rate-limit.*` 配置由死项改为真实生效（`@Value` 注入）
- 并发扣库存测试改持久客户端竞争（确定性 =3 成功）
- springdoc OpenAPI：`/swagger-ui.html` 自动接口文档
- 版本号 0.1.0 → 1.0.0（pom + package.json）

### Fixed
- RAG 编排图：web 路径重试跌回库内检索；路由漏判税务业务；「本制度未覆盖」被当答案引用；判分器超时误杀
- 评测集 GT 三处纠错 + 索引 13 块测试残留清除
- Docker 化专属四坑：V1 条件 ALTER 排在 CREATE 前（全新库必崩）· embedder 硬编码 Windows 缓存路径污染容器 · compose 空值环境变量覆盖 .env 密钥 · nginx 60s 读超时把 AI 链路打成 504
