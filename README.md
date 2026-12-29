# DBMS-SQL

面向数据库管理系统的多样性慢 SQL 生成框架，包含异常场景配置、真实 PostgreSQL 注入、Prometheus 监控、Grafana 展示、样本快照和分析报告。

## 功能组成

系统当前冻结六种慢化机理。

| 类别 | 机理 |
|---|---|
| SQL 自身 | `missing_index`、`too_many_indexes` |
| 资源压力 | `cpu_contention`、`io_contention` |
| SQL 交互 | `version_chain`、`lock_contention` |

运行链路由以下模块组成。

```text
M0 场景编排
M1 环境与数据准备
M2 慢 SQL 生成与搜索
M3 执行与异常注入
M4 监控采集
M5 强度评估与机理标注
M6 SQLite 存储与数据集
M7 多样性分析与有效性验证
```

## 容器组成

完整部署会创建以下服务。

| 服务 | 作用 | 访问地址 |
|---|---|---|
| `web` | React 页面和 Nginx 反向代理 | `http://localhost:8081/` |
| `api` | 场景、运行、样本和报告 API | `http://localhost:8080/` |
| `postgres` | PostgreSQL 16 实验数据库 | 容器网络内部 `5432` |
| `postgres_exporter` | PostgreSQL 指标采集 | 容器网络内部 `9187` |
| `prometheus` | 时序指标存储和查询 | `http://localhost:9090/` |
| `metrics_exporter` | 系统和实验指标导出 | 容器网络内部 |
| `grafana` | 监控仪表盘 | `http://localhost:8081/grafana/` |
| `sender` | 命令行 benchmark 任务 | 默认执行 smoke dry-run |

网页只通过 API 读取监控快照，API 的监控主通道是 Prometheus，Grafana 由网页通过 `/grafana/` 代理访问。

## 新电脑复现

### 1. 安装基础软件

Windows 推荐安装 Git 和 Docker Desktop，并启动 Linux containers 和 Compose。可选安装 Node.js 22 和 Python 3.11 用于本地开发。

```powershell
docker --version
docker compose version
git --version
```

如果使用 Podman，需要安装 Podman Desktop 和 `podman-compose`。

```powershell
podman --version
podman-compose --version
```

### 2. 拉取代码

```powershell
git clone https://github.com/Nefelibata0420/dbms-sql-benchmark.git
cd dbms-sql-benchmark
```

### 3. 检查 Compose 配置

```powershell
docker compose -f deploy/docker-compose.yml config --quiet
```

### 4. 构建并启动全部容器

首次启动执行下面的命令。它会构建 `api`、`web`、`sender` 和 `metrics_exporter` 镜像，并拉取 PostgreSQL、Prometheus、Grafana 和 `postgres_exporter` 镜像。

```powershell
docker compose -f deploy/docker-compose.yml up -d --build web api postgres prometheus postgres_exporter metrics_exporter grafana sender
```

查看容器状态。

```powershell
docker compose -f deploy/docker-compose.yml ps
```

`postgres` 需要先通过健康检查，API 和 exporter 会等待数据库可用。首次下载镜像可能需要几分钟。

### 5. 验证服务

```powershell
(Invoke-WebRequest -UseBasicParsing http://localhost:8081/).StatusCode
(Invoke-WebRequest -UseBasicParsing http://localhost:8080/api/v1/system/health).StatusCode
(Invoke-WebRequest -UseBasicParsing http://localhost:9090/-/ready).StatusCode
```

三个命令都应返回 `200`。

浏览器入口如下。

- 总览和场景配置页面 `http://localhost:8081/`
- Grafana `http://localhost:8081/grafana/`
- Prometheus `http://localhost:9090/`
- API 健康检查 `http://localhost:8080/api/v1/system/health`

Grafana 默认账号是 `admin`，密码是 `admin`。网页内嵌访问启用了匿名 Viewer 权限。

### 6. 运行实验

网页中可以创建场景并启动 Benchmark。命令行可以运行离线 smoke 流程。

```powershell
docker compose -f deploy/docker-compose.yml run --rm api doctor
docker compose -f deploy/docker-compose.yml run --rm api plan --scenario smoke
docker compose -f deploy/docker-compose.yml run --rm api run --scenario smoke --dry-run
```

不带 `--dry-run` 时会连接容器中的 PostgreSQL，执行真实 baseline、异常注入、target 和 recover 流程，并把样本结果写入 `registry/`。

### 7. 查看日志

```powershell
docker compose -f deploy/docker-compose.yml logs -f api
docker compose -f deploy/docker-compose.yml logs -f web
docker compose -f deploy/docker-compose.yml logs -f prometheus grafana
```

### 8. 停止和清理

```powershell
docker compose -f deploy/docker-compose.yml down
```

连同 PostgreSQL 数据卷一起清理。

```powershell
docker compose -f deploy/docker-compose.yml down -v
```

删除卷会清空 PostgreSQL 数据。`registry/`、`data/` 和 `reports/` 目录中的运行结果由仓库规则排除，不会自动提交到 Git。

## Podman 复现

Podman 使用同一份源码 Compose 文件。

```powershell
podman-compose -f deploy/docker-compose.yml config
podman-compose -f deploy/docker-compose.yml up -d --build web api postgres prometheus postgres_exporter metrics_exporter grafana sender
podman-compose -f deploy/docker-compose.yml ps
```

如果本机命令是 `podman compose`，可以使用等价写法。

```powershell
podman compose -f deploy/docker-compose.yml up -d --build web api postgres prometheus postgres_exporter metrics_exporter grafana sender
```

## 已创建容器的快速启动

```powershell
podman start `
  dbmslatest_postgres_1 `
  dbmslatest_postgres_exporter_1 `
  dbmslatest_prometheus_1 `
  dbmslatest_grafana_1 `
  dbmslatest_api_1 `
  dbmslatest_metrics_exporter_1 `
  dbmslatest_web_1
```

## 本地开发

### Python

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e .[dev]
python -m pytest -q
python -m dbslowgen doctor
```

### React

```powershell
npm install
npm run dev
```

生产构建使用 `Dockerfile.web`，构建阶段由 Vite 生成静态文件，运行阶段由 Nginx 提供页面并转发 `/api/` 和 `/grafana/`。

## 目录

```text
config/                 YAML 配置
src/dbslowgen/          Python 核心模块
web/                    React + Vite 前端
deploy/                 Docker Compose 和监控配置
prometheus/             Prometheus 配置
postgres_exporter/      PostgreSQL exporter 查询配置
grafana/                Grafana 数据源和仪表盘配置
registry/               运行时 SQLite、JSONL 和 API 状态
tests/                  自动化测试
docs/                   接口、概要设计和指标字典
```

## 直接构建镜像

```powershell
docker build -f Dockerfile.sender -t dbslowgen-framework:latest .
docker build -f Dockerfile.web -t dbslowgen-web:latest .
docker run --rm --entrypoint python dbslowgen-framework:latest -m pytest -q
```

## 数据和配置说明

- PostgreSQL 默认数据库名为 `dbslowgen`
- PostgreSQL 默认用户是 `postgres`
- PostgreSQL 默认密码是 `postgres`
- API 默认监听 `8080`
- 网页默认监听 `8081`
- Prometheus 默认监听 `9090`
- Grafana 的默认管理员账号和密码都是 `admin`

生产环境使用前应修改数据库密码、Grafana 密码和公开端口配置。

## 实现边界

- M3 分别记录 baseline 和 target 的客户端 Latency。
- M5 使用 `latency_ratio` 作为强度主证据。
- Prometheus 指标用于机理佐证。
- 指标不可用时记录 `unavailable`。
- IO 竞争 worker 使用独立行区间，避免压力源之间形成 deadlock。
- 诊断模型训练和留出机理实验保留在 M7 的 TODO 中。

## 公网部署到 zyy-dbms.xyz

公网部署建议使用 Docker Compose 加 Caddy。只有 web 绑定到本机的 18081，API、Prometheus、Grafana 和 PostgreSQL 留在容器网络内部。

服务器上执行：

~~~bash
cd /opt
git clone https://github.com/Nefelibata0420/dbms-sql-benchmark.git
cd dbms-sql-benchmark
cp deploy/.env.example deploy/.env
nano deploy/.env
~~~

至少修改下面两个值：

~~~env
POSTGRES_PASSWORD=设置强密码
GRAFANA_ADMIN_PASSWORD=设置强密码
PUBLIC_HOST=zyy-dbms.xyz
~~~

启动生产 Compose 覆盖配置：

~~~bash
docker compose --env-file deploy/.env   -f deploy/docker-compose.yml   -f deploy/docker-compose.prod.yml   up -d --build web api postgres prometheus postgres_exporter metrics_exporter grafana
~~~

安装 Caddy 并创建 /etc/caddy/Caddyfile：

~~~caddyfile
zyy-dbms.xyz {
    reverse_proxy 127.0.0.1:18081
    encode gzip
}
~~~

启动 Caddy 后访问：

~~~text
https://zyy-dbms.xyz/
https://zyy-dbms.xyz/grafana/
~~~

域名 DNS 需要有一条 A 记录：zyy-dbms.xyz -> 8.155.129.138。云服务器安全组只开放 22、80 和 443，不要公开 5432、8080、9090、3000 和 9187。
