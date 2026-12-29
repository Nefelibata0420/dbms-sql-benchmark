import { useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import '../styles.css'

const API_BASE = '/api/v1'
const GRAFANA_DASHBOARD_URL = import.meta.env.VITE_GRAFANA_DASHBOARD_URL || '/grafana/d/dbslowgen-monitoring/dbms-sql-experiment-monitoring?orgId=1&kiosk=tv&from=now-15m&to=now&refresh=5s'

const navItems = [
  { id: 'overview', label: '总览仪表盘', icon: '⌂', group: '工作台' },
  { id: 'runs', label: 'Benchmark 运行', icon: '▶', group: '工作台' },
  { id: 'scenarios', label: '场景配置', icon: '⚙', group: '工作台' },
  { id: 'samples', label: '样本详情', icon: '⌁', group: '分析' },
  { id: 'datasets', label: '数据集管理', icon: '▦', group: '分析' },
  { id: 'reports', label: '分析报告', icon: '◫', group: '分析' },
]

async function api(path, options = {}) {
  const response = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
  })
  const payload = await response.json().catch(() => ({}))
  if (!response.ok) throw new Error(payload.error?.message || `请求失败（${response.status}）`)
  return payload.data ?? payload
}

function App() {
  const [page, setPage] = useState('overview')
  const [health, setHealth] = useState(null)
  const [metrics, setMetrics] = useState(null)
  const [runs, setRuns] = useState([])
  const [scenarios, setScenarios] = useState([])
  const [datasets, setDatasets] = useState([])
  const [reports, setReports] = useState([])
  const [mechanisms, setMechanisms] = useState([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  async function refresh(showLoading = true) {
    if (showLoading) setLoading(true)
    setError('')
    const results = await Promise.allSettled([
      api('/system/health'), api('/metrics/snapshot'), api('/runs'),
      api('/scenarios'), api('/datasets'), api('/reports'), api('/mechanisms'),
    ])
    const [healthResult, metricsResult, runsResult, scenariosResult, datasetsResult, reportsResult, mechanismsResult] = results
    if (healthResult.status === 'fulfilled') setHealth(healthResult.value)
    if (metricsResult.status === 'fulfilled') setMetrics(metricsResult.value)
    if (runsResult.status === 'fulfilled') setRuns(runsResult.value.items || [])
    if (scenariosResult.status === 'fulfilled') setScenarios(scenariosResult.value.items || [])
    if (datasetsResult.status === 'fulfilled') setDatasets(datasetsResult.value.items || [])
    if (reportsResult.status === 'fulfilled') setReports(reportsResult.value.items || [])
    if (mechanismsResult.status === 'fulfilled') setMechanisms(mechanismsResult.value.items || [])
    const failed = results.find((result) => result.status === 'rejected')
    if (failed) setError(failed.reason.message)
    if (showLoading) setLoading(false)
  }

  useEffect(() => { refresh() }, [])
  const hasRunning = runs.some((run) => run.status === 'running')
  useEffect(() => {
    if (!hasRunning) return undefined
    let active = true
    let timer
    async function poll() {
      await refresh(false)
      if (active) timer = window.setTimeout(poll, 2000)
    }
    timer = window.setTimeout(poll, 2000)
    return () => {
      active = false
      window.clearTimeout(timer)
    }
  }, [hasRunning])
  const title = navItems.find((item) => item.id === page)?.label || '总览仪表盘'

  return <div className="shell">
    <Sidebar active={page} onNavigate={setPage} health={health} />
    <main className="main">
      <header className="topbar">
        <div><div className="eyebrow">DBMS-SQL / MONITORING</div><h1>{title}</h1><div className="subtitle">PostgreSQL Benchmark · Prometheus Metrics · Live Overview</div></div>
        <div className="top-actions"><span className="status-pill"><span className="status-dot" />Prometheus</span><span className="time-range">Last 15 minutes ▾</span><button className="btn" onClick={refresh}>{loading ? '同步中…' : '刷新'}</button></div>
      </header>
      {error && <div className="notice section-gap">接口部分不可用：{error}。页面保留已成功获取的数据。</div>}
      {page === 'overview' && <Overview health={health} metrics={metrics} runs={runs} mechanisms={mechanisms} onNavigate={setPage} />}
      {page === 'runs' && <RunsPage runs={runs} scenarios={scenarios} onRefresh={refresh} onNavigate={setPage} />}
      {page === 'scenarios' && <ScenariosPage scenarios={scenarios} mechanisms={mechanisms} onRefresh={refresh} />}
      {page === 'samples' && <SamplesPage runs={runs} />}
      {page === 'datasets' && <DatasetsPage datasets={datasets} onRefresh={refresh} />}
      {page === 'reports' && <ReportsPage reports={reports} />}
    </main>
  </div>
}

function Sidebar({ active, onNavigate, health }) {
  const groups = [...new Set(navItems.map((item) => item.group))]
  return <aside className="sidebar">
    <div className="brand"><div className="brand-mark">DB</div><div><div className="brand-title">DBMS-SQL</div><div className="brand-subtitle">Benchmark Framework</div></div></div>
    {groups.map((group) => <div key={group}><div className="nav-label">{group}</div>{navItems.filter((item) => item.group === group).map((item) => <button key={item.id} className={`nav-item ${active === item.id ? 'active' : ''}`} onClick={() => onNavigate(item.id)}><span className="nav-icon">{item.icon}</span>{item.label}</button>)}</div>)}
    <div className="sidebar-footer"><div className="muted">运行环境</div><div className="mono">PostgreSQL 16 · Docker</div><div className={health?.status === 'healthy' ? 'good' : 'warn'}>{health?.status || '等待连接'}</div></div>
  </aside>
}

function Overview({ health, metrics, runs, mechanisms, onNavigate }) {
  const items = metrics?.items || []
  const available = items.filter((item) => item.availability === 'available').length
  const ratios = runs.flatMap((run) => (run.summary?.labels || [])).map((sample) => Number(sample.latency_ratio || 0)).filter(Boolean)
  const average = ratios.length ? ratios.reduce((sum, item) => sum + item, 0) / ratios.length : 0
  return <div className="dashboard">
    <div className="dashboard-toolbar"><div><span className="eyebrow">LIVE MONITORING</span><h2>PostgreSQL Resource Overview</h2></div><div className="toolbar-group"><span className="tag good"><span className="status-dot" />{health?.status || 'connecting'}</span><span className="mono muted">last 15 minutes</span></div></div>
    <div className="dashboard-summary"><span><b>{health?.status === 'healthy' ? 'HEALTHY' : health?.status || 'CONNECTING'}</b> API / PostgreSQL / Prometheus</span><span>{runs.filter((run) => ['draft','queued','running'].includes(run.status)).length} active benchmark runs</span><span>{available}/{items.length || 0} metrics available</span><span>latency ratio {average ? `${average.toFixed(2)}×` : '—'}</span></div>
    {runs.length > 0 && <div className="action-message">最近运行：{runs[runs.length - 1].run_id} · {runs[runs.length - 1].status} · 进度 {runs[runs.length - 1].progress?.percent ?? 0}% <button className="btn" onClick={() => onNavigate('samples')}>查看样本详情</button></div>}
    <GrafanaDashboard runs={runs} />
    <div className="grid two section-gap"><section className="card"><div className="card-header"><div><div className="card-title">Latency ratio observation</div><div className="card-meta">M3 baseline 与 target 的中位延迟比值</div></div><span className="tag blue">M3 → M5</span></div><LatencyObservation values={ratios} /></section><section className="card"><div className="card-header"><div><div className="card-title">Registered mechanisms</div><div className="card-meta">可插拔慢化机理</div></div><span className="tag">{mechanisms.length} plugins</span></div><MechanismList mechanisms={mechanisms} /></section></div>
  </div>
}


function GrafanaDashboard({ runs }) {
  const latestRun = runs[runs.length - 1]
  const from = latestRun?.monitoring_from ? Math.floor(latestRun.monitoring_from * 1000) : 'now-15m'
  const to = latestRun?.monitoring_to ? Math.floor(latestRun.monitoring_to * 1000) : 'now'
  const dashboardUrl = `${GRAFANA_DASHBOARD_URL.split('&from=')[0]}&from=${from}&to=${to}`
  return <section className="card grafana-card"><div className="card-header"><div><div className="card-title">Grafana 资源监控</div><div className="card-meta">{latestRun?.monitoring_from ? `已对齐运行 ${latestRun.run_id} 的异常前后时间窗` : '实时图表由 Grafana 查询 Prometheus，完成运行后自动对齐时间窗'}</div></div><a className="tag blue grafana-link" href={dashboardUrl} target="_blank" rel="noreferrer">在 Grafana 中打开 ↗</a></div><div className="grafana-frame-wrap"><iframe className="grafana-frame" title="Grafana PostgreSQL resource monitoring" src={dashboardUrl} loading="lazy" /></div></section>
}

function MetricCard({ label, value, detail, accent }) { return <div className="card"><div className="metric-label">{label}</div><div className={`metric-value ${accent}`}>{value}</div><div className="metric-label">{detail}</div></div> }
function HealthRow({ name, value }) { const good = ['healthy', 'connected', 'available'].includes(String(value).toLowerCase()); return <div className="health-row"><span className="health-name">{name}</span><span className={good ? 'good' : 'warn'}>{value}</span></div> }
function LatencyObservation({ values }) { const latest = values.length ? values[values.length - 1] : null; return <div className="latency-observation"><strong>{latest ? `${Number(latest).toFixed(2)}×` : '—'}</strong><span className="muted">{values.length ? `${values.length} 个样本来自 API 运行结果` : '运行完成后显示样本延迟比值'}</span></div> }
function MetricsTable({ items }) { if (!items.length) return <div className="empty">暂无监控快照</div>; return <div className="table-wrap"><table><thead><tr><th>指标</th><th>值</th><th>来源</th><th>状态</th></tr></thead><tbody>{items.map((item) => <tr key={item.metric}><td className="mono">{item.metric}</td><td className="mono">{item.value ?? '—'}</td><td>{item.source || 'Prometheus'}</td><td><span className={item.availability === 'available' ? 'good' : 'warn'}>{item.availability || 'unknown'}</span></td></tr>)}</tbody></table></div> }
function MechanismList({ mechanisms }) { if (!mechanisms.length) return <div className="empty">暂无机理注册信息</div>; return <div className="health-list">{mechanisms.slice(0, 8).map((mechanism) => <div className="health-row" key={mechanism.mechanism_id}><span><strong>{mechanism.title || mechanism.mechanism_id}</strong><br /><span className="muted">{mechanism.family || mechanism.layer || 'plugin'}</span></span><span className="tag blue">可插拔</span></div>)}</div> }

function RunsPage({ runs, scenarios, onRefresh }) {
  const [message, setMessage] = useState('')
  const [scenarioId, setScenarioId] = useState('')
  const [executionMode, setExecutionMode] = useState('benchmark')
  const [startingRunId, setStartingRunId] = useState('')
  const activeRun = runs.find((run) => run.status === 'running')
  const startableStatuses = ['draft', 'queued', 'failed']
  async function createRun() {
    if (!scenarioId) { setMessage('请先选择一个已配置场景。'); return }
    try { const created = await api('/runs', { method: 'POST', body: JSON.stringify({ scenario_id: scenarioId, execution_mode: executionMode, dry_run: executionMode === 'dry_run' }) }); setMessage(`已创建运行 ${created.run_id || '任务'}，请点击“启动”执行。`); onRefresh() } catch (error) { setMessage(`创建失败：${error.message}`) }
  }
  async function startRun(runId) {
    if (startingRunId) return
    setStartingRunId(runId)
    setMessage('')
    try {
      const result = await api(`/runs/${runId}/start`, { method: 'POST' })
      setMessage(result.status === 'running' ? `运行 ${runId} 已在后台启动，页面会自动刷新进度。` : `运行 ${runId} 状态：${result.status}`)
      await onRefresh()
    } catch (error) {
      await onRefresh()
      setMessage(`启动失败：${error.message}`)
    } finally {
      setStartingRunId('')
    }
  }
  function actionLabel(run) {
    if (startingRunId === run.run_id) return '启动中…'
    return { draft: '启动', queued: '启动', failed: '重试', running: '运行中', completed: '已完成', paused: '已暂停', canceled: '已取消' }[run.status] || '不可启动'
  }
  return <PageCard title="Benchmark 运行" subtitle="真实运行会在后台连接 PostgreSQL、启动异常 Actor，并将 Prometheus 时间窗对齐到 Grafana">
    <div className="toolbar"><div className="toolbar-group"><span className="tag">{runs.length} 个运行</span><span className="muted">{scenarios.length} 个可用场景</span></div><select className="select-control" value={scenarioId} onChange={(event) => setScenarioId(event.target.value)}><option value="">选择场景</option>{scenarios.map((scenario) => <option key={scenario.scenario_id} value={scenario.scenario_id}>{scenario.name || scenario.scenario_id}</option>)}</select><select className="select-control" value={executionMode} onChange={(event) => setExecutionMode(event.target.value)}><option value="benchmark">真实监控运行</option><option value="dry_run">离线演示运行</option></select><button className="btn primary" onClick={createRun}>创建运行</button></div>
    {activeRun && <div className="action-message">后台运行 {activeRun.run_id} 正在执行，状态每 2 秒自动刷新。完成前不能启动其他运行。</div>}
    {message && <div className="action-message">{message}</div>}
    <div className="table-wrap"><table><thead><tr>{['运行 ID','场景','状态','进度','操作'].map((column) => <th key={column}>{column}</th>)}</tr></thead><tbody>{runs.length ? runs.map((run) => <tr key={run.run_id}><td className="mono">{run.run_id}</td><td>{run.scenario_id}</td><td>{run.status}{run.error?.message && <div className="muted">{run.error.message}</div>}</td><td>{run.progress?.percent ?? 0}%</td><td><button className="btn" disabled={Boolean(startingRunId) || Boolean(activeRun) || !startableStatuses.includes(run.status)} onClick={() => startRun(run.run_id)}>{actionLabel(run)}</button></td></tr>) : <tr><td colSpan="5" className="empty">暂无运行记录</td></tr>}</tbody></table></div>
  </PageCard>
}

const MECHANISM_DEFAULTS = {
  missing_index: { enabled: true, level: 0, repeats: 1 },
  too_many_indexes: { enabled: false, level: 0, repeats: 1 },
  cpu_contention: { enabled: false, level: 0, repeats: 1 },
  io_contention: { enabled: false, level: 0, repeats: 1 },
  version_chain: { enabled: false, level: 0, repeats: 1 },
  lock_contention: { enabled: false, level: 0, repeats: 1 },
}

function ScenariosPage({ scenarios, mechanisms, onRefresh }) {
  const [message, setMessage] = useState('')
  const [editingScenario, setEditingScenario] = useState(null)
  const [form, setForm] = useState({ scenario_id: '', name: '', mode: 'single', anomaly: 'missing_index', compound: 'missing_index,cpu_contention', duration: 60, cause_time: 30, effect_time: 60, sleep_time: 0.044, cause_count: 1, effect_count: 1, dataset_count: 1 })
  const [mechanismSettings, setMechanismSettings] = useState(MECHANISM_DEFAULTS)
  const update = (key, value) => setForm((current) => ({ ...current, [key]: value }))
  function editScenario(scenario) {
    const ids = (scenario.mechanisms || []).map((item) => item.id).filter(Boolean)
    setEditingScenario(scenario)
    setForm({
      scenario_id: scenario.scenario_id,
      name: scenario.name || scenario.scenario_id,
      mode: scenario.mode || 'single',
      anomaly: ids[0] || 'missing_index',
      compound: ids.join(',') || 'missing_index,cpu_contention',
      duration: scenario.background_duration_s ?? 60,
      cause_time: scenario.cause_inject_time_s ?? 30,
      effect_time: scenario.effect_inject_time_s ?? 60,
      sleep_time: scenario.transaction_sleep_s ?? 0.044,
      cause_count: scenario.cause_inject_number ?? 1,
      effect_count: scenario.effect_inject_number ?? 1,
      dataset_count: scenario.dataset_count ?? scenario.samples_per_mechanism ?? 1,
    })
    const settings = { ...MECHANISM_DEFAULTS }
    ;(scenario.mechanisms || []).forEach((item) => {
      settings[item.id] = {
        enabled: item.enabled !== false,
        level: Number(item.levels?.[0] ?? 0),
        repeats: Number(item.repeats ?? scenario.samples_per_mechanism ?? 1),
      }
    })
    setMechanismSettings(settings)
    setMessage(`正在编辑 ${scenario.scenario_id}`)
  }
  function resetForm() {
    setEditingScenario(null)
    setForm({ scenario_id: '', name: '', mode: 'single', anomaly: 'missing_index', compound: 'missing_index,cpu_contention', duration: 60, cause_time: 30, effect_time: 60, sleep_time: 0.044, cause_count: 1, effect_count: 1, dataset_count: 1 })
    setMechanismSettings(MECHANISM_DEFAULTS)
  }
  async function createScenario() {
    const known = new Set(mechanisms.map((item) => item.mechanism_id))
    const ids = Object.entries(mechanismSettings).filter(([id, settings]) => settings.enabled && known.has(id)).map(([id]) => id)
    if (!form.scenario_id || !form.name || !ids.length) { setMessage('请填写场景 ID、名称，并至少选择一个已注册异常机理。'); return }
    try {
      const mechanismsPayload = ids.map((id) => ({ id, enabled: true, levels: [Number(mechanismSettings[id].level)], repeats: Number(mechanismSettings[id].repeats) }))
      const payload = { scenario_id: form.scenario_id, name: form.name, env: editingScenario?.env || 'docker_pg', env_id: editingScenario?.env_id || 'docker_pg', mode: form.mode, background_duration_s: Number(form.duration), cause_inject_time_s: Number(form.cause_time), effect_inject_time_s: Number(form.effect_time), transaction_sleep_s: Number(form.sleep_time), cause_inject_number: Number(form.cause_count), effect_inject_number: Number(form.effect_count), dataset_count: Number(form.dataset_count), samples_per_mechanism: Number(form.dataset_count), mechanisms: mechanismsPayload }
      if (editingScenario) {
        await api(`/scenarios/${editingScenario.scenario_id}?version=${editingScenario.version || 1}`, { method: 'PUT', body: JSON.stringify(payload) })
        setMessage(`场景 ${form.scenario_id} 已更新。`)
      } else {
        await api('/scenarios', { method: 'POST', body: JSON.stringify(payload) })
        setMessage(`场景 ${form.scenario_id} 已保存，可到 Benchmark 运行页面选择。`)
      }
      resetForm()
      onRefresh()
    } catch (error) { setMessage(`保存失败：${error.message}`) }
  }
  const builtins = scenarios.filter((scenario) => scenario.source === 'builtin')
  const users = scenarios.filter((scenario) => scenario.source !== 'builtin')
  async function copyScenario(scenario) {
    try {
      const copied = await api(`/scenarios/${scenario.scenario_id}/copy`, { method: 'POST', body: JSON.stringify({}) })
      editScenario(copied)
      setMessage(`已复制 ${scenario.scenario_id} 为 ${copied.scenario_id}，已载入完整配置。`)
      onRefresh()
    } catch (error) { setMessage(`复制失败：${error.message}`) }
  }
  async function previewScenario(scenario) {
    try {
      const result = await api(`/scenarios/${scenario.scenario_id}/preview`, { method: 'POST', body: '{}' })
      setMessage(`${scenario.scenario_id} 预计生成 ${result.sample_count || 0} 个样本。`)
    } catch (error) { setMessage(`预览失败：${error.message}`) }
  }
  const rows = (items, builtin) => items.map((scenario) => [scenario.scenario_id, scenario.name || scenario.scenario_id, builtin ? '内置模板' : '用户场景', scenario.env_id || scenario.env, scenario.mechanisms?.length || 0, scenario.version || 1, <div className="table-actions"><button className="btn" onClick={() => previewScenario(scenario)}>预览</button>{builtin ? <button className="btn primary" onClick={() => copyScenario(scenario)}>复制为可编辑</button> : <button className="btn primary" onClick={() => editScenario(scenario)}>编辑</button>}</div>])
  return <PageCard title="场景配置" subtitle="通过输入栏配置异常机理、等级和重复次数"><div className="toolbar"><div className="toolbar-group"><span className="tag">{scenarios.length} 个场景</span><span className="muted">{mechanisms.length} 个可用插件</span></div><button className="btn" onClick={onRefresh}>重新加载</button></div><div className="scenario-form"><div className="scenario-form-title">{editingScenario ? `编辑场景：${editingScenario.scenario_id}` : '新建用户场景'}{editingScenario && <button className="btn" onClick={resetForm}>取消编辑</button>}</div><label>场景 ID<input value={form.scenario_id} disabled={Boolean(editingScenario)} placeholder="例如 dbmags-lock-slow" onChange={(event) => update('scenario_id', event.target.value)} /></label><label>场景名称<input value={form.name} placeholder="例如 锁竞争导致慢查询" onChange={(event) => update('name', event.target.value)} /></label><label>运行模式<select value={form.mode} onChange={(event) => update('mode', event.target.value)}><option value="single">单异常</option><option value="compound">多异常</option></select></label><label>背景负载持续时间（秒）<input type="number" min="1" value={form.duration} onChange={(event) => update('duration', event.target.value)} /></label><label>样本数量<input type="number" min="1" value={form.dataset_count} onChange={(event) => update('dataset_count', event.target.value)} /></label><div className="mechanism-inputs scenario-form-wide"><div className="mechanism-inputs-title"><div><strong>异常机理配置</strong><span>选择要注入的机理，并设置强度和重复次数</span></div><span className="tag">{mechanisms.length} 个可用机理</span></div><div className="mechanism-input-head"><span>启用机理</span><span>强度等级</span><span>重复次数</span></div>{mechanisms.map((item) => { const settings = mechanismSettings[item.mechanism_id] || MECHANISM_DEFAULTS.missing_index; return <div className="mechanism-input-row" key={item.mechanism_id}><label className="mechanism-check"><input type="checkbox" checked={Boolean(settings.enabled)} onChange={(event) => setMechanismSettings((current) => ({ ...current, [item.mechanism_id]: { ...settings, enabled: event.target.checked } }))} /><span><strong>{item.title || item.mechanism_id}</strong><small>{item.mechanism_id}</small></span></label><label><span className="field-label">强度等级</span><input type="number" min="0" max="3" value={settings.level} onChange={(event) => setMechanismSettings((current) => ({ ...current, [item.mechanism_id]: { ...settings, level: event.target.value } }))} /></label><label><span className="field-label">重复次数</span><input type="number" min="1" value={settings.repeats} onChange={(event) => setMechanismSettings((current) => ({ ...current, [item.mechanism_id]: { ...settings, repeats: event.target.value } }))} /></label></div>})}</div><div className="scenario-form-actions"><button className="btn primary" onClick={createScenario}>{editingScenario ? '保存修改' : '保存场景配置'}</button></div></div>{message && <div className="action-message">{message}</div>}<section className="scenario-section"><div className="scenario-section-title">初始化场景 <span className="tag blue">内置模板</span></div><ResourceTable columns={['场景 ID', '名称', '类型', '环境', '机理数', '版本', '操作']} rows={rows(builtins, true)} empty="暂无初始化场景" /></section><section className="scenario-section"><div className="scenario-section-title">我的场景 <span className="tag good">可编辑</span></div><ResourceTable columns={['场景 ID', '名称', '类型', '环境', '机理数', '版本', '操作']} rows={rows(users, false)} empty="暂无用户场景" /></section></PageCard>
}
function SamplesPage({ runs }) {
  const [samples, setSamples] = useState([])
  const [selected, setSelected] = useState(null)
  const [error, setError] = useState('')
  useEffect(() => { let active = true; Promise.all(runs.map((run) => api(`/runs/${run.run_id}/samples`).then((result) => (result.items || []).map((sample) => ({ ...sample, run_id: run.run_id }))).catch(() => []))).then((groups) => { if (active) setSamples(groups.flat()) }).catch((reason) => { if (active) setError(reason.message) }); return () => { active = false } }, [runs])
  async function openSample(sample) { setError(''); try { const details = await api(`/samples/${sample.sample_id}`); setSelected({ ...details, run_id: sample.run_id }) } catch (reason) { setError(`样本详情加载失败：${reason.message}`) } }
  return <PageCard title="样本详情" subtitle="只看异常注入前后资源变化">{error && <div className="notice">{error}</div>}{!runs.length ? <div className="empty">暂无运行记录，请先创建并启动运行。</div> : !samples.length ? <div className="empty">当前运行暂无样本；运行完成后将显示关联样本。</div> : <><div className="table-wrap"><table><thead><tr>{['样本 ID', '运行 ID', '机理', 'latency ratio', '状态'].map((column) => <th key={column}>{column}</th>)}</tr></thead><tbody>{samples.map((sample) => <tr key={`${sample.run_id}-${sample.sample_id}`} className="clickable-row" onClick={() => openSample(sample)}><td className="mono">{sample.sample_id}</td><td className="mono">{sample.run_id}</td><td>{sample.expected_mechanism || sample.mechanism_id || '—'}</td><td>{sample.latency_ratio ? `${Number(sample.latency_ratio).toFixed(2)}×` : '—'}</td><td>{sample.verdict || sample.status || '—'}</td></tr>)}</tbody></table></div>{selected && <section className="sample-detail card"><div className="card-header"><div><div className="card-title">{selected.sample_id || '样本'} 详情</div><div className="card-meta">关联运行：{selected.run_id}</div></div><button className="btn" onClick={() => setSelected(null)}>关闭</button></div><div className="detail-grid"><div><span className="muted">样本状态</span><strong>{selected.sample?.status || selected.label?.verdict || '—'}</strong></div><div><span className="muted">机理</span><strong>{selected.sample?.mechanism_id || selected.label?.expected_mechanism || '—'}</strong></div><div><span className="muted">注入前延迟</span><strong>{selected.sample?.baseline_latency_ms ?? selected.label?.baseline_latency_ms ?? '—'} ms</strong></div><div><span className="muted">注入后延迟</span><strong>{selected.sample?.observed_latency_ms ?? selected.label?.observed_latency_ms ?? '—'} ms</strong></div></div><ResourceTimeline metrics={selected.metrics || []} snapshot={selected.snapshot} run={selected.run} /><pre className="detail-json">{JSON.stringify({ sample: selected.sample, label: selected.label, execution: selected.execution, snapshot: selected.snapshot, run: selected.run }, null, 2)}</pre></section>}</>}</PageCard>
}
const METRIC_LABELS = { 'os.cpu.percent': ['CPU 使用率', '%'], 'os.cpu.load1': ['系统负载', ''], 'os.disk.read_bytes': ['磁盘读取', 'bytes'], 'os.disk.write_bytes': ['磁盘写入', 'bytes'], 'os.io.wait_percent': ['I/O 等待', '%'], 'pg.active_sessions': ['PostgreSQL 活跃连接', '个'], 'pg.buffers_hit_ratio': ['缓冲区命中率', '%'], 'pg.seq_scan': ['顺序扫描', '次'], 'pg.seq_tup_read': ['顺序读取行数', '行'], 'pg.idx_scan': ['索引扫描', '次'], 'pg.dead_tuples': ['死元组', '行'], 'pg.live_tuples': ['有效元组', '行'], 'pg.table_size_bytes': ['表大小', 'bytes'], 'pg.index_size_bytes': ['索引大小', 'bytes'], 'pg.lock_waits': ['锁等待', '次'], 'pg.wait_event_locks': ['等待事件锁', '次'] }
function ResourceTimeline({ metrics, snapshot, run }) {
  const groups = snapshot?.items?.length ? snapshot.items : [...new Set(metrics.map((item) => item.metric))].map((metric) => { const points = metrics.filter((item) => item.metric === metric).sort((a, b) => a.ts - b.ts); const [name, unit] = METRIC_LABELS[metric] || [metric, '']; const before = points.find((point) => point.phase === 'baseline'); const after = points.find((point) => point.phase === 'target'); return { metric, name, unit, before: before?.value ?? null, after: after?.value ?? null, before_ts: before?.ts, after_ts: after?.ts, delta: before?.value != null && after?.value != null ? after.value - before.value : null, change_ratio: before?.value ? (after.value - before.value) / Math.abs(before.value) : null } }).filter((item) => item.before !== null || item.after !== null)
  const grafanaUrl = run?.monitoring_from ? `${GRAFANA_DASHBOARD_URL.split('&from=')[0]}&from=${Math.floor(run.monitoring_from * 1000)}&to=${Math.floor(run.monitoring_to * 1000)}` : null
  if (!groups.length) return <div className="resource-timeline empty">暂无该样本的资源对比快照</div>
  return <section className="resource-timeline"><div className="timeline-header"><div><strong>异常前后资源对比</strong><div className="phase-legend"><span className="before-dot" />注入前 baseline <span className="after-dot" />注入后 target</div></div>{grafanaUrl && <a className="tag blue" href={grafanaUrl} target="_blank" rel="noreferrer">打开对齐后的 Grafana ↗</a>}</div><div className="timeline-grid">{groups.map((item) => { const values = [item.before, item.after].map(Number).filter(Number.isFinite); const max = Math.max(...values, 1); const points = values.length === 2 ? `8,${94 - (values[0] / max) * 78} 92,${94 - (values[1] / max) * 78}` : '8,94 92,94'; const ratio = item.change_ratio == null ? '—' : `${(item.change_ratio * 100).toFixed(1)}%`; return <div className="timeline-panel" key={item.metric}><div className="timeline-title"><span>{item.name || item.metric}</span><span className="muted">{item.unit || '无单位'}</span></div><div className="timeline-subtitle">{item.metric}</div><div className="timeline-chart"><svg viewBox="0 0 100 100" preserveAspectRatio="none"><polyline points={points} /></svg><span className="chart-marker before-marker">前</span><span className="chart-marker after-marker">后</span></div><div className="timeline-values"><span className="before-value">注入前：{item.before == null ? 'N/A' : Number(item.before).toFixed(2)} {item.unit}</span><span className="after-value">注入后：{item.after == null ? 'N/A' : Number(item.after).toFixed(2)} {item.unit}</span><span>变化：{item.delta == null ? 'N/A' : Number(item.delta).toFixed(2)}（{ratio}）</span></div></div>})}</div></section>
}
function DatasetsPage({ datasets, onRefresh }) { return <PageCard title="数据集管理" subtitle="汇总运行结果并执行有效性检验"><div className="toolbar"><span className="tag">B + C 多样性</span><button className="btn" onClick={onRefresh}>刷新数据集</button></div><ResourceTable columns={['数据集 ID', '名称', '样本数', '状态', '有效性']} rows={datasets.map((dataset) => [dataset.dataset_id, dataset.name || '未命名数据集', dataset.sample_count || dataset.total_samples || '—', dataset.status || '—', dataset.validity_status || '待检验'])} empty="暂无数据集" /></PageCard> }
function ReportsPage({ reports }) { return <PageCard title="分析报告" subtitle="汇总慢化机理多样性、性能响应多样性和有效性验证"><ResourceTable columns={['报告 ID', '数据集', '分析类型', '状态', '生成时间']} rows={reports.map((report) => [report.report_id, report.dataset_id, (report.analysis_types || []).join('、') || 'B + C + validity', report.status || '—', report.created_at || '—'])} empty="暂无分析报告" /></PageCard> }
function PageCard({ title, subtitle, children }) { return <section className="card page-card"><div className="card-header"><div><div className="card-title">{title}</div><div className="card-meta">{subtitle}</div></div></div>{children}</section> }
function ResourceTable({ columns, rows, empty }) { if (!rows.length) return <div className="empty">{empty}</div>; return <div className="table-wrap"><table><thead><tr>{columns.map((column) => <th key={column}>{column}</th>)}</tr></thead><tbody>{rows.map((row, rowIndex) => <tr key={rowIndex}>{row.map((cell, cellIndex) => <td key={cellIndex} className={cellIndex === 0 ? 'mono' : ''}>{cell ?? '—'}</td>)}</tr>)}</tbody></table></div> }

createRoot(document.getElementById('root')).render(<App />)
