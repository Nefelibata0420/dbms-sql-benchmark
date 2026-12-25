# DBMS-SQL

面向数据库管理系统的多样性慢 SQL 生成框架。

## 当前框架

三大类和八个模块如下。

```text
环境准备
├─ M0 配置与场景编排
└─ M1 环境与数据准备

异常生成与迭代评估
├─ M2 慢 SQL 生成与搜索
├─ M3 执行与异常注入
├─ M4 监控采集
└─ M5 强度评估与机理标注

异常分析与报告
├─ M6 存储与数据集
└─ M7 多样性分析与有效性验证
```

系统当前冻结六种慢化机理。

| 类别 | 机理 |
|---|---|
| SQL 自身 | missing_index、too_many_indexes |
| 资源压力 | cpu_contention、io_contention |
| SQL 交互 | version_chain、lock_contention |

## 技术选型

- Python
- PostgreSQL 16
- Prometheus + postgres_exporter
- metrics_exporter、PostgreSQL 统计视图、pg_stat_statements、psutil
- Docker Compose

## 使用方式

```powershell
python -m dbslowgen doctor
python -m dbslowgen plan --scenario smoke
python -m dbslowgen run --scenario smoke --dry-run
```

\`run --dry-run\` 执行不连接 PostgreSQL 的离线 smoke 流程，覆盖样本计划、机理 Handler、baseline/target Latency、指标 unavailable 留痕、强度判定、SQLite 存储和 M7 有效性统计。

不带 \`--dry-run\` 时执行真实 PostgreSQL benchmark。M3 记录真实 baseline/target Latency，M4 使用 Prometheus 主通道并按需回退到 PostgreSQL 统计视图和 psutil，M5 计算机理 Gate 与强度标签，M6 保存 SQLite 结果，M7 生成 B+C 多样性和有效性报告。

\`latency_ratio\` 由 M5 计算，规则为 target SQL 延迟中位数除以 baseline SQL 延迟中位数。真实运行受容器资源和数据库状态影响，样本低于阈值时会完成执行并标记为 \`invalid\`。

## 目录

```text
config/                 YAML 配置
src/dbslowgen/contracts/数据契约
src/dbslowgen/m0_orchestrator/场景编排
src/dbslowgen/m1_env_prepare/环境准备与机理插件
src/dbslowgen/m2_generator/SQL 生成与搜索
src/dbslowgen/m3_execution/执行与 Actor
src/dbslowgen/m4_collector/监控采集
src/dbslowgen/m5_judge/强度评估与标注
src/dbslowgen/m6_store/存储与数据集
src/dbslowgen/m7_analysis/多样性与有效性验证
deploy/                 容器部署骨架
tests/                  离线框架测试
api/openapi.yaml        前后端接口机器可读契约
docs/12-接口设计.md     接口资源、状态和事件设计
docs/13-系统概要设计.md 系统功能、页面和 benchmark 设计
```

## 验证命令

docker build -f Dockerfile.sender -t dbslowgen-framework:latest .
docker run --rm --entrypoint python dbslowgen-framework:latest -m pytest -q
docker compose -f deploy/docker-compose.yml config --quiet

## 实现边界

- M3 必须分别记录 baseline 与 target 的客户端 Latency。
- M5 使用 latency_ratio 作为强度主证据。
- Prometheus 指标用于机理佐证。
- 指标不可用时记录 unavailable。
- IO 竞争 worker 使用独立行区间，避免压力源之间形成 deadlock。
- 诊断模型训练和留出机理实验保留在 M7 的 TODO 中。

## React 前端

前端位于 `web/`，采用 React、Vite 和原生 CSS。浏览器监控页面只通过后端 `/api/v1/metrics/snapshot` 读取监控数据，后端的主通道为 Prometheus + `postgres_exporter`。前端不直接连接 PostgreSQL。

本地开发需要安装 Node.js。

```powershell
npm install
npm run dev
```

Docker 部署会在 Node 构建阶段生成 React 静态文件，再由独立的 `web` 容器提供页面，并通过 Nginx 将 `/api/` 转发到 API 容器。

```powershell
docker compose -f deploy/docker-compose.yml up -d --build web api postgres prometheus postgres_exporter metrics_exporter
```

浏览器入口为 `http://localhost:8081`。

## 快速启动现有容器

如果容器已经创建过，日常启动可以直接执行：

```powershell
cd "C:\Users\Public\Downloads\try\毕设"

podman start `
  dbmslatest_postgres_1 `
  dbmslatest_postgres_exporter_1 `
  dbmslatest_prometheus_1 `
  dbmslatest_grafana_1 `
  dbmslatest_api_1 `
  dbmslatest_metrics_exporter_1 `
  dbmslatest_web_1
```

网页入口为 `http://localhost:8081/`。API 健康检查地址为 `http://localhost:8080/api/v1/system/health`。
