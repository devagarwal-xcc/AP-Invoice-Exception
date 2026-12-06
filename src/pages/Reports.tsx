import { useMemo } from 'react';
import { Bar, BarChart, CartesianGrid, Cell, Legend, Line, LineChart, Pie, PieChart, ResponsiveContainer, Tooltip as RTooltip, XAxis, YAxis } from 'recharts';
import { BadgeDollarSign, ThumbsUp, Timer, TrendingDown } from 'lucide-react';
import { useStore } from '../store/store';
import { acceptance, computeKpis, weeklyReports } from '../store/selectors';
import { Card, MonoLabel } from '../components/ui';
import { fmtMoney } from '../agent/format';
import { CHART } from './Dashboard';

const tip = { contentStyle: { borderRadius: 10, border: '1px solid #E6E7EC', fontSize: 12 } };
const axis = { tick: { fill: '#6B6F80', fontSize: 11 }, tickLine: false, axisLine: false } as const;

export function Reports() {
  const st = useStore();
  const rep = useMemo(() => weeklyReports(st, Date.now()), [st.invoices, st.history]); // eslint-disable-line react-hooks/exhaustive-deps
  const acc = useMemo(() => acceptance(st), [st.audit]); // eslint-disable-line react-hooks/exhaustive-deps
  const k = useMemo(() => computeKpis(st, Date.now()), [st.invoices, st.history]); // eslint-disable-line react-hooks/exhaustive-deps
  const accData = [
    { name: 'Accepted', value: acc.accepted },
    { name: 'Overridden', value: acc.overridden },
    { name: 'Rejected', value: acc.rejected },
  ];
  const first = rep.resolution[0].days;
  const last = rep.resolution[rep.resolution.length - 1].days;

  return (
    <div className="px-8 pb-12 pt-7">
      <MonoLabel>Reports</MonoLabel>
      <h1 className="mt-1 text-[28px] font-extrabold">Performance &amp; savings</h1>
      <p className="mt-1 text-[13.5px] text-muted">Eight weeks of history plus live data from this session. All values in USD at fixed demo rates (EUR→USD 1.08, GBP→USD 1.27).</p>

      <div className="mt-5 grid grid-cols-4 gap-4">
        {[
          { icon: <Timer size={16} />, label: 'Avg days to resolve (this week)', value: `${last.toFixed(1)}d`, sub: `${(((last - first) / first) * 100).toFixed(0)}% vs 8 weeks ago` },
          { icon: <BadgeDollarSign size={16} />, label: 'Savings, 8 weeks', value: fmtMoney(rep.totalSavings, 'USD', { noCents: true }), sub: 'Discounts + credit notes' },
          { icon: <TrendingDown size={16} />, label: 'Credit notes recovered (all time)', value: fmtMoney(k.credits, 'USD', { noCents: true }), sub: 'From supplier queries' },
          { icon: <ThumbsUp size={16} />, label: 'Agent acceptance rate', value: `${acc.rate.toFixed(1)}%`, sub: `${acc.accepted} of ${acc.total} recommendations` },
        ].map((x) => (
          <div key={x.label} className="card p-4">
            <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-primary-soft text-primary">{x.icon}</span>
            <div className="mt-3 text-[12.5px] font-medium text-muted">{x.label}</div>
            <div className="font-display text-[28px] font-bold text-ink">{x.value}</div>
            <div className="text-[12px] text-muted">{x.sub}</div>
          </div>
        ))}
      </div>

      <div className="mt-4 grid grid-cols-2 gap-4">
        <Card label="Last 8 weeks" title="Resolution time trend (days)">
          <div className="h-[260px]">
            <ResponsiveContainer>
              <LineChart data={rep.resolution} margin={{ top: 10, right: 12, left: -16, bottom: 0 }}>
                <CartesianGrid stroke="#EEEFF3" vertical={false} />
                <XAxis dataKey="week" {...axis} />
                <YAxis {...axis} domain={[0, 'auto']} />
                <RTooltip {...tip} formatter={(v) => [`${v} days`, 'Avg resolution']} />
                <Line type="monotone" dataKey="days" stroke={CHART[0]} strokeWidth={2.5} dot={{ r: 3.5, fill: '#fff', strokeWidth: 2 }} activeDot={{ r: 5 }} />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </Card>

        <Card label="Exception sources" title="Top 5 vendors by exceptions">
          <div className="h-[260px]">
            <ResponsiveContainer>
              <BarChart data={rep.topVendors} layout="vertical" margin={{ top: 4, right: 24, left: 8, bottom: 0 }}>
                <CartesianGrid stroke="#EEEFF3" horizontal={false} />
                <XAxis type="number" {...axis} allowDecimals={false} />
                <YAxis type="category" dataKey="name" {...axis} width={160} />
                <RTooltip {...tip} formatter={(v) => [String(v), 'Exceptions (8 wks)']} cursor={{ fill: '#F1F2F6' }} />
                <Bar dataKey="count" radius={[0, 6, 6, 0]} barSize={22}>
                  {rep.topVendors.map((_, i) => (
                    <Cell key={i} fill={i === 0 ? CHART[0] : CHART[1]} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        </Card>

        <Card
          label="Savings"
          title="Discounts and credits captured by week"
          action={
            <div className="text-right">
              <MonoLabel>Total</MonoLabel>
              <div className="font-display text-[20px] font-bold text-ink">{fmtMoney(rep.totalSavings, 'USD', { noCents: true })}</div>
            </div>
          }
        >
          <div className="h-[240px]">
            <ResponsiveContainer>
              <BarChart data={rep.savings} margin={{ top: 10, right: 8, left: -6, bottom: 0 }}>
                <CartesianGrid stroke="#EEEFF3" vertical={false} />
                <XAxis dataKey="week" {...axis} />
                <YAxis {...axis} tickFormatter={(v: number) => `$${(v / 1000).toFixed(1)}k`} />
                <RTooltip {...tip} formatter={(v, n) => [fmtMoney(Number(v), 'USD', { noCents: true }), String(n)]} cursor={{ fill: '#F1F2F6' }} />
                <Legend iconType="circle" wrapperStyle={{ fontSize: 12 }} />
                <Bar dataKey="discounts" name="Early-payment discounts" stackId="s" fill={CHART[0]} barSize={26} />
                <Bar dataKey="credits" name="Credit notes recovered" stackId="s" fill={CHART[4]} radius={[6, 6, 0, 0]} barSize={26} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </Card>

        <Card label="Human-in-the-loop" title="Agent acceptance rate">
          <div className="flex items-center gap-6">
            <div className="relative h-[220px] w-[220px] shrink-0">
              <ResponsiveContainer>
                <PieChart>
                  <Pie data={accData} dataKey="value" nameKey="name" innerRadius={68} outerRadius={98} paddingAngle={2} stroke="none">
                    <Cell fill={CHART[0]} />
                    <Cell fill={CHART[2]} />
                    <Cell fill={CHART[3]} />
                  </Pie>
                  <RTooltip {...tip} />
                </PieChart>
              </ResponsiveContainer>
              <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center">
                <span className="font-display text-[30px] font-bold text-ink">{acc.rate.toFixed(0)}%</span>
                <span className="font-mono text-[10px] uppercase tracking-[0.1em] text-label">accepted</span>
              </div>
            </div>
            <div className="flex-1 space-y-3">
              {accData.map((d, i) => (
                <div key={d.name} className="flex items-center gap-2 text-[13px]">
                  <span className="h-2.5 w-2.5 rounded-sm" style={{ background: [CHART[0], CHART[2], CHART[3]][i] }} />
                  <span className="flex-1 text-body">{d.name}</span>
                  <span className="font-mono font-semibold text-ink">{d.value}</span>
                </div>
              ))}
              <p className="border-t border-line pt-3 text-[12px] leading-snug text-muted">
                Computed live from the audit log. Every Approve counts as accepted; every Override or Reject counts against the agent.
              </p>
            </div>
          </div>
        </Card>
      </div>
    </div>
  );
}
