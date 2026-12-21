# Design
## Source of truth
状态：Active；日期：2026-12-20；产品面：DBMS-SQL Benchmark Web 控制台。已审阅 `README.md`、`web/src/main.jsx`、`web/styles.css` 及用户提供的 Grafana 监控大盘截图。
## Brand
面向数据库实验的专业、可信、可观测工作台。采用 Grafana 风格的深色监控视觉；禁忌：营销式渐变、过度圆角、装饰性插画和隐藏关键状态。
## Product goals
- 首屏展示 PostgreSQL benchmark 的 CPU、内存、网络、系统负载、磁盘、I/O 与延迟状态。
- 让实验人员快速识别异常、指标可用性与运行健康度。
- 保留现有 runs/scenarios/samples/datasets/reports 导航。
非目标：替代 Grafana 的完整查询编辑器；本次不改变后端 API 契约。
## Personas and jobs
主要用户：毕设研究者/实验人员。任务：启动 smoke 或真实 benchmark、观察资源竞争、确认慢化机制证据、导出分析结果。
## Information architecture
左侧窄导航；顶部运行环境与刷新操作；Overview 为监控大盘；其余页面保留资源表格。Overview 内容层级：关键状态 → 资源监控网格 → latency/运行事件。
## Design principles
1. 先看状态，再看趋势，再看明细。
2. 监控面板信息密度优先，颜色只表达语义。
3. API 数据优先，缺失数据明确显示 unavailable，不伪造健康状态。
4. 保持与 Grafana 截图相似的 3 列 dashboard grid，但使用项目自身组件。
## Visual language
背景 #111217/#181a20，面板 #1f2128，边框 #343741；主强调色 Grafana yellow #f2cc0c，正常 green #73bf69，警告 orange #ff9830，异常 red #f2495c，信息 blue #5794f2。标题紧凑、数字使用等宽字体；面板直角/轻微 2px 圆角，细边框，低阴影。图表使用网格线、折线/面积/柱状和状态色。
## Components
复用 Sidebar、MetricCard、MetricsTable、HealthRow、LatencyChart、ResourceTable；新增 MonitorPanel、Sparkline、GaugePanel、DashboardToolbar。组件状态包括 available/unavailable、healthy/degraded、loading/error。
## Accessibility
目标 WCAG AA；颜色之外使用文字状态；按钮可键盘聚焦；图表提供标题和 aria-label；reduced motion 下不使用动画。
## Responsive behavior
桌面优先，目标 >=1100px；中等宽度将 3 列折为 2 列，窄屏保留水平滚动，避免监控数字被压缩。
## Interaction states
Loading 显示同步中；empty 显示暂无数据；unavailable 显示灰色无数据卡并保留错误原因；刷新操作保留已有数据；API 错误显示顶部 notice。
## Content voice
使用简短、事实导向的中文标签；技术指标保留标准英文名（CPU、I/O、latency ratio、Prometheus）。
## Implementation constraints
React + Vite + 原生 CSS；只使用现有依赖；API_BASE 继续为 `/api/v1`；必须通过 `npm run build`，并在 Compose web 服务验证 HTTP 200。
## Open questions
- [ ] 是否需要 Grafana iframe 或仅保留内置仪表盘？owner：用户；影响：后续监控查询能力。
- [ ] 是否需要实时 WebSocket 推送？owner：用户；影响：刷新策略与后端接口。
