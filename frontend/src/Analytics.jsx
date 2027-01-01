import { minutes } from './lib/minutes'
import { ArrowRight } from 'lucide-react'
import { Badge } from './Panels'
import { Delivery, timestamp } from './Deadline'

function format(value, unit = '') {
  return Number.isFinite(value) ? value + unit : '—'
}

function Bar({ value, max = 100, variant = '' }) {
  const width = max > 0 && Number.isFinite(value) ? Math.min(100, 100 * value / max) : 0
  return <div className={'measure ' + variant} aria-hidden="true"><div style={{ width: width + '%' }}/></div>
}

function Metric({ label, value }) {
  return <div className="metric"><dt>{label}</dt><dd><code>{value}</code></dd></div>
}

function Comparisons({ rows }) {
  const max = rows.reduce((peak, row) => Math.max(peak, row.estimated_minutes, row.actual_minutes), 0)
  return <section className="card comparisons">
    <h2>ML estimation calibration</h2>
    <p>MAE is the average absolute gap between the model’s estimates and actual task durations.</p>
    {!rows.length && <p>Complete a task to record its actual duration and compare it with the model’s estimate.</p>}
    {rows.map(row => {
      const delta = Number((row.actual_minutes - row.estimated_minutes).toFixed(2))
      return <article key={row.task_id}>
        <div>
          <div className="flex items-center gap-2"><code>FM-{row.task_id}</code><Badge label={row.predicted_tier}/></div>
          <strong>{row.title}</strong>
          <p><code>{timestamp(row.completed_at)}</code></p>
        </div>
        <div className="pair">
          <span>Estimated</span><Bar value={row.estimated_minutes} max={max}/><code>{row.estimated_minutes} min</code>
          <span>Actual</span><Bar value={row.actual_minutes} max={max} variant="actual"/><code>{row.actual_minutes} min</code>
        </div>
        <div className="difference">
          <Delivery timely={row.on_time}/>
          <code>{delta > 0 ? '+' : ''}{delta} min vs. estimate</code>
        </div>
      </article>
    })}
  </section>
}

function Performance({ rows, openEmployee }) {
  return <section className="card performance">
    <h2>Capacity protection &amp; load balance</h2>
    <p>Check who is near capacity or has paused intake before assigning more work. Select a teammate to view their tasks.</p>
    {!rows.length ? <p>No employee records available.</p> :
      <table aria-label="Capacity protection &amp; load balance">
        <thead><tr>{['Employee', 'Workload', 'Tasks', 'On-time rate', 'Est. vs actual'].map(label =>
          <th scope="col" key={label}>{label}</th>)}</tr></thead>
        <tbody>{rows.map(row => <tr key={row.employee_id} onClick={() => openEmployee(row.employee_id)}>
          <td>
            <button className="personLink">{row.full_name}</button>
            <p>@{row.username}</p>
            <div className="flex flex-wrap gap-1">
              <span className="pill capitalize">{row.skill_tier}</span>
              {!row.is_available && <span className="pill muted">Intake paused</span>}
            </div>
          </td>
          <td data-label="Workload">
            <code>{minutes(row.current_workload_minutes)} / {row.daily_capacity_minutes}m</code>
            <Bar value={row.utilization_pct}/>
            <div className="flex flex-wrap gap-1"><code>{format(row.utilization_pct, '%')}</code>
              {row.utilization_pct >= 80 && <span className="tag">Near capacity</span>}</div>
          </td>
          <td data-label="Tasks">
            <div><code>{row.assigned_count}</code> active</div>
            <div><code>{row.completed_count}</code> completed</div>
            {row.overdue_active_count > 0 && <span className="pill overdue">
              <code>{row.overdue_active_count}</code> overdue</span>}
          </td>
          <td data-label="On-time rate">
            <div className="flex items-center gap-2">
              {row.on_time_rate_pct != null && <i className="dot live"/>}
              <code>{format(row.on_time_rate_pct, '%')}</code>
            </div>
            <p><code>{row.on_time_completed}</code> on time / <code>{row.late_completed}</code> late</p>
          </td>
          <td data-label="Est. vs actual">
            <code>{format(row.avg_estimated_minutes, ' min')}</code> vs <code>{format(row.avg_actual_minutes, ' min')}</code>
          </td>
        </tr>)}</tbody>
      </table>}
  </section>
}

export default function Analytics({ report, error, openTeam, openEmployee, matches }) {
  if (!report) return <p role="alert">Analytics unavailable. {error} Try Refresh.</p>
  const { task_counts: counts, delivery_metrics: delivery, duration_accuracy: duration,
    workload_summary: team, tier_distribution: tiers } = report
  const measured = delivery.on_time_completed + delivery.late_completed
  return <div className="analytics">
    {error && <p role="alert">Showing cached analytics. {error}</p>}
    <section className="card">
      <h2>Team health &amp; flow</h2>
      <p>Track capacity balance, blockers, delivery flow and the accuracy of ML estimates.</p>
      <div><code className="reading">{format(delivery.on_time_rate_pct, '%')}</code> on-time delivery rate</div>
      <Bar value={delivery.on_time_completed} max={measured} variant={measured ? 'delivery' : ''}/>
      {measured ? <div className="flex flex-wrap justify-between gap-2">
        <span><code>{delivery.on_time_completed}</code> on time</span>
        <span><code>{delivery.late_completed}</code> late</span>
      </div> : <p>No completed tasks with recorded delivery times yet.</p>}
      <dl>
        <Metric label="Overdue active tasks" value={counts.overdue_active}/>
        <Metric label="Completed / total" value={counts.completed + ' / ' + counts.total}/>
      </dl>
    </section>
    <section className="card">
      <h2>ML confidence &amp; estimate accuracy</h2>
      <dl>
        <Metric label="Average classification confidence" value={format(delivery.avg_confidence_pct, '%')}/>
        <Metric label="Average estimate" value={format(duration.avg_estimated_minutes, ' min')}/>
        <Metric label="Average actual duration" value={format(duration.avg_actual_minutes, ' min')}/>
        <Metric label="Mean absolute error (MAE)" value={format(duration.mae_minutes, ' min')}/>
      </dl>
      {duration.mae_minutes == null && <p>Complete a task to compute MAE</p>}
    </section>
    <Comparisons rows={duration.predicted_vs_actual}/>
    <section className="card">
      <h2>Flow &amp; delivery health</h2>
      <p>Task distribution by predicted tier and workflow status.</p>
      {!tiers.length && <p>No tasks to group by tier yet.</p>}
      {tiers.map(({ tier, count }) => <div className="tierShare" key={tier}>
        <span>{tier}</span><Bar value={count} max={counts.total}/>
        <code>{count} · {counts.total ? (100 * count / counts.total).toFixed(1) + '%' : '—'}</code>
      </div>)}
      <dl>
        <Metric label="Backlog" value={counts.backlog}/>
        <Metric label="Review queue" value={counts.in_review}/>
        <Metric label="Blocked active tasks" value={counts.blocked_active}/>
        <Metric label="Assigned" value={counts.assigned}/>
        <Metric label="In progress" value={counts.in_progress}/>
        <Metric label="Completed" value={counts.completed}/>
        <Metric label="Unassigned" value={counts.unassigned}/>
      </dl>
    </section>
    <section className="card">
      <h2>Team capacity</h2>
      <div><code className="reading">{format(team.avg_utilization_pct, '%')}</code> average utilization</div>
      <Bar value={team.avg_utilization_pct}/>
      <dl>
        <Metric label="Available" value={team.available_employees}/>
        <Metric label="Intake paused" value={team.unavailable_employees}/>
        <Metric label="Near capacity" value={team.near_capacity_employees}/>
      </dl>
      <button className="quiet justify-self-start" onClick={openTeam}>Team capacity<ArrowRight/></button>
    </section>
    <Performance rows={(report.per_employee ?? []).filter(matches)} openEmployee={openEmployee}/>
  </div>
}
