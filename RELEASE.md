# 发布流程（C6）

> 目标：任何一次上线都有**版本号、门禁、tag、可回滚**四要素。演示环境同样走全流程，养成习惯。

## 版本号约定

- 单一事实源：`backend/pom.xml` = `frontend/package.json` = `CHANGELOG.md`，**三处必须一致**
- 格式 `MAJOR.MINOR.PATCH`：
  - **PATCH**：修 bug / 文案，无接口与表结构变化
  - **MINOR**：新增接口 / 页面 / 工具（向后兼容）
  - **MAJOR**：表结构破坏性变更 / 接口删除改签名（必须配 Flyway 新版本迁移）
- 当前：**1.0.0**

## 发布检查单（全绿才能打 tag）

```bash
# 1) 测试门禁
cd backend  && mvn test          # 期望 40/40
cd ai-service && python -m pytest tests/ -q   # 期望 76
cd frontend && npm run build     # tsc + vite build

# 2) 迁移检查：新增表结构必须是 db/migration/V{n}__*.sql，禁止改旧迁移文件
#    （Flyway checksum 校验会拒绝改动已应用的迁移）

# 3) 密钥检查：确认没有把真实密钥写进 yml/代码（全部 ${ENV:demo默认} 形式）
grep -rn "password\|secret\|token" backend/src/main/resources/*.yml | grep -v '\${'

# 4) 文档同步：CHANGELOG.md 增加新版本段落；背诵口径数字有变化 → docs/变更文档 口径表
```

## 发布步骤

```bash
# 1) 改三处版本号 + 写 CHANGELOG
# 2) 提交（独立仓库建好后）
git add -A && git commit -m "release: v1.0.0"
git tag -a v1.0.0 -m "v1.0.0 生产级广度升级 + A/B/D 加固"
git push origin main --tags
# 3) 构建部署
docker compose up --build -d     # 或本机 mvn spring-boot:run / uvicorn
# 4) 冒烟：登录 → 开单 → 问数 → 制度问答 → /actuator/health → /swagger-ui.html
```

## 回滚

```bash
# 应用回滚：切上一个 tag 重新构建
git checkout v0.9.0 && docker compose up --build -d

# 数据库回滚：Flyway 不自动降级——破坏性变更必须先备份
bash scripts/backup.sh           # 发布前本来就该跑过
# 恢复到备份（演练过的方法）：
bash scripts/restore_drill.sh <备份时间戳>   # 先在影子库验证
# 确认后人工恢复主库（谨慎操作，需要停写）

# 配置回滚：环境变量/密钥轮换记录在部署机 .env，改错了改回去即可
```

## 密钥轮换（A2）

1. 生成新密钥：`openssl rand -hex 32`
2. 更新部署环境变量 `JWT_SECRET` / `JXC_SERVICE_TOKEN`（**不改代码**）
3. 重启服务——旧 JWT 全部失效，用户重新登录（S2S 令牌两侧同时改：Java env + Python `JAVA_SERVICE_TOKEN`）
4. 轮换记录：日期 / 原因 / 操作人

## 发布后观察（15 分钟）

- `/actuator/health` UP、`/actuator/prometheus` 有流量
- `logs/jxc.log` 无 ERROR 堆栈
- 看板打开正常、WS 预警连接数 >0（`StockAlertWs.online()`）
- 备份：`bash scripts/backup.sh`（每次发布后一份）
