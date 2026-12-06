import { useEffect, useMemo, useRef, useState } from 'react';
import { Bot, Lock, Minus, Plus, RefreshCcw, Save, ShieldCheck, Sparkles, Undo2 } from 'lucide-react';
import { useStore, RULES_LOG_ID } from '../store/store';
import { AuditLog } from '../components/AuditTrail';
import { Button, Card, EmptyState, MonoLabel, Segmented, Term, cx } from '../components/ui';
import { DEFAULT_TEMPLATES, MERGE_FIELDS } from '../data/templates';
import { mergeFields, renderTemplate, threeWayMatch } from '../agent/engine';
import type { DupSensitivity, Settings, TemplateKey } from '../types';
import { fmtMoney } from '../agent/format';

function NumberSetting({ label, value, unit, step, min, max, onCommit, hint }: { label: React.ReactNode; value: number; unit: '%' | '$'; step: number; min: number; max: number; onCommit: (v: number) => void; hint?: string }) {
  const [text, setText] = useState(String(value));
  useEffect(() => setText(String(value)), [value]);
  const commit = (raw: string) => {
    const v = Math.min(max, Math.max(min, Math.round(parseFloat(raw) * 100) / 100));
    if (isNaN(v)) {
      setText(String(value));
      return;
    }
    setText(String(v));
    if (v !== value) onCommit(v);
  };
  return (
    <div>
      <div className="mb-1.5 text-[12.5px] font-medium text-ink">{label}</div>
      <div className="flex items-center gap-1.5">
        <button type="button" className="flex h-9 w-9 items-center justify-center rounded-ctl border border-line-strong bg-surface text-body hover:bg-subtle" onClick={() => commit(String(value - step))} aria-label="Decrease">
          <Minus size={14} />
        </button>
        <div className="relative flex-1">
          {unit === '$' && <span className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-muted">$</span>}
          <input
            className={cx('input text-center font-mono tabular-nums', unit === '$' && 'pl-6')}
            inputMode="decimal"
            value={text}
            onChange={(e) => setText(e.target.value.replace(/[^\d.]/g, ''))}
            onBlur={(e) => commit(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && commit((e.target as HTMLInputElement).value)}
          />
          {unit === '%' && <span className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 text-muted">%</span>}
        </div>
        <button type="button" className="flex h-9 w-9 items-center justify-center rounded-ctl border border-line-strong bg-surface text-body hover:bg-subtle" onClick={() => commit(String(value + step))} aria-label="Increase">
          <Plus size={14} />
        </button>
      </div>
      {hint && <p className="mt-1.5 text-[12px] text-muted">{hint}</p>}
    </div>
  );
}

const DUP_DESC: Record<DupSensitivity, string> = {
  Low: 'Same vendor + same supplier invoice number',
  Medium: 'Same vendor + same amount + invoice date within 3 days',
  High: 'Same vendor + amount within 1% + invoice date within 7 days',
};

function TemplateEditor() {
  const templates = useStore((s) => s.settings.templates);
  const invoices = useStore((s) => s.invoices);
  const vendors = useStore((s) => s.vendors);
  const pos = useStore((s) => s.pos);
  const grns = useStore((s) => s.grns);
  const settings = useStore((s) => s.settings);
  const updateTemplate = useStore((s) => s.updateTemplate);
  const [key, setKey] = useState<TemplateKey>('price');
  const [subject, setSubject] = useState(templates[key].subject);
  const [body, setBody] = useState(templates[key].body);
  const bodyRef = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    setSubject(templates[key].subject);
    setBody(templates[key].body);
  }, [key, templates]);

  const sampleId: Record<TemplateKey, string> = { price: 'INV-2207', qty: 'INV-2212', grn: 'INV-2209', po: 'INV-2217', duplicate: 'INV-2210' };
  const sample = invoices[sampleId[key]];
  const fields = useMemo(() => {
    if (!sample) return {} as Record<string, string>;
    const po = sample.poNo ? pos[sample.poNo] ?? null : null;
    const grn = po ? grns[po.no] ?? null : null;
    const lines = threeWayMatch(sample, po, grn, settings);
    return mergeFields(sample, vendors[sample.vendorId], lines, { duplicate_of: 'VL-45306 / INV-2198' });
  }, [sample, pos, grns, settings, vendors]);

  const dirty = subject !== templates[key].subject || body !== templates[key].body;
  const insert = (f: string) => {
    const el = bodyRef.current;
    const token = `{{${f}}}`;
    if (!el) return setBody(body + token);
    const s = el.selectionStart ?? body.length;
    const e = el.selectionEnd ?? body.length;
    const next = body.slice(0, s) + token + body.slice(e);
    setBody(next);
    requestAnimationFrame(() => {
      el.focus();
      el.setSelectionRange(s + token.length, s + token.length);
    });
  };

  return (
    <div className="grid grid-cols-[220px_1fr_1fr] gap-4">
      <div className="space-y-1">
        {(Object.keys(templates) as TemplateKey[]).map((k) => (
          <button type="button" key={k} onClick={() => setKey(k)} className={cx('w-full rounded-ctl px-3 py-2 text-left text-[13px] transition-colors', key === k ? 'bg-primary-soft font-semibold text-primary' : 'text-body hover:bg-subtle')}>
            {templates[k].name}
          </button>
        ))}
      </div>
      <div>
        <MonoLabel className="mb-1.5">Subject</MonoLabel>
        <input className="input" value={subject} onChange={(e) => setSubject(e.target.value)} />
        <MonoLabel className="mb-1.5 mt-3">Body</MonoLabel>
        <textarea ref={bodyRef} className="input h-[260px] resize-none py-2 font-mono text-[12px] leading-relaxed" value={body} onChange={(e) => setBody(e.target.value)} />
        <MonoLabel className="mb-1.5 mt-3">Merge fields · click to insert</MonoLabel>
        <div className="flex flex-wrap gap-1.5">
          {MERGE_FIELDS.map((f) => (
            <button type="button" key={f} onClick={() => insert(f)} className="chip-mono hover:border-primary">
              {`{{${f}}}`}
            </button>
          ))}
        </div>
        <div className="mt-4 flex gap-2">
          <Button variant="primary" icon={<Save size={14} />} disabled={!dirty} onClick={() => updateTemplate(key, { name: templates[key].name, subject, body })}>
            Save template
          </Button>
          <Button
            icon={<Undo2 size={14} />}
            disabled={subject === DEFAULT_TEMPLATES[key].subject && body === DEFAULT_TEMPLATES[key].body}
            onClick={() => {
              setSubject(DEFAULT_TEMPLATES[key].subject);
              setBody(DEFAULT_TEMPLATES[key].body);
            }}
          >
            Restore default
          </Button>
        </div>
      </div>
      <div>
        <MonoLabel className="mb-1.5">Live preview · {sample?.id}</MonoLabel>
        <div className="rounded-card border border-line bg-[#FCFCFD] p-4">
          <div className="text-[13.5px] font-semibold text-ink">{renderTemplate(subject, fields)}</div>
          <div className="mt-3 whitespace-pre-wrap text-[12.5px] leading-relaxed text-body">{renderTemplate(body, fields)}</div>
        </div>
        {dirty && <p className="mt-2 text-[12px] text-warn-fg">Unsaved changes. Saving refreshes all open, unedited drafts that use this template.</p>}
      </div>
    </div>
  );
}

export function SettingsPage() {
  const role = useStore((s) => s.role);
  const setRole = useStore((s) => s.setRole);
  const settings = useStore((s) => s.settings);
  const update = useStore((s) => s.updateSettings);
  const audit = useStore((s) => s.audit);
  const ruleLog = useMemo(() => audit.filter((a) => a.invoiceId === RULES_LOG_ID).sort((a, b) => b.timestamp - a.timestamp), [audit]);
  const openCount = useStore((s) => Object.values(s.invoices).filter((i) => i.status === 'Exception' || i.status === 'On hold').length);

  if (role === 'clerk') {
    return (
      <div className="px-8 pt-10">
        <div className="card mx-auto max-w-[640px] overflow-hidden">
          <EmptyState
            icon={<Lock size={20} />}
            title="Settings are managed by your AP Manager"
            body="Tolerances, approval thresholds, duplicate rules and agent autonomy can only be changed by Daniel Weber (AP Manager). You can still see the active rules on the Dashboard."
            action={
              <div className="flex justify-center gap-2">
                <Button onClick={() => window.history.back()}>Go back</Button>
                <Button variant="primary" onClick={() => setRole('manager')}>
                  Switch to Daniel Weber (demo)
                </Button>
              </div>
            }
          />
        </div>
      </div>
    );
  }

  const set = <K extends keyof Omit<Settings, 'templates'>>(k: K, v: Settings[K], label: string) => update({ [k]: v } as Partial<Settings>, label);

  return (
    <div className="px-8 pb-12 pt-7">
      <div className="flex items-end justify-between gap-4">
        <div>
          <MonoLabel>Rules &amp; Settings · Manager only</MonoLabel>
          <h1 className="mt-1 text-[28px] font-extrabold">Agent rules</h1>
          <p className="mt-1 text-[13.5px] text-muted">Every change re-runs the agent on all open invoices instantly. Statuses, counts, KPIs and charts update live.</p>
        </div>
        <div className="flex items-center gap-2 rounded-card border border-line bg-surface px-4 py-2.5 shadow-card">
          <RefreshCcw size={15} className="text-primary" />
          <span className="text-[13px] text-body">
            <b className="text-ink">{openCount}</b> open exceptions under current rules
          </span>
        </div>
      </div>

      <div className="mt-6 grid grid-cols-2 gap-4">
        <Card label="Tolerances" title={<Term k="Tolerance">Price &amp; quantity tolerance</Term>}>
          <div className="grid grid-cols-3 gap-4">
            <NumberSetting label="Price tolerance (%)" unit="%" value={settings.priceTolPct} step={0.5} min={0} max={25} onCommit={(v) => set('priceTolPct', v, `price tolerance → ${v}%`)} />
            <NumberSetting label="Price tolerance (fixed)" unit="$" value={settings.priceTolAmt} step={10} min={0} max={5000} onCommit={(v) => set('priceTolAmt', v, `fixed price tolerance → $${v}`)} />
            <NumberSetting label="Quantity tolerance (%)" unit="%" value={settings.qtyTolPct} step={1} min={0} max={50} onCommit={(v) => set('qtyTolPct', v, `quantity tolerance → ${v}%`)} />
          </div>
          <p className="mt-3 rounded-ctl bg-subtle px-3 py-2 text-[12.5px] text-muted">
            A line passes on price if it is within <b className="text-ink">either</b> {settings.priceTolPct}% <b className="text-ink">or</b> {fmtMoney(settings.priceTolAmt, 'USD', { noCents: true })} of the PO price.
          </p>
        </Card>

        <Card label="Approvals" title="Approval thresholds">
          <div className="grid grid-cols-2 gap-4">
            <NumberSetting
              label="Auto-approve under ($)"
              unit="$"
              value={settings.autoApproveUnder}
              step={100}
              min={0}
              max={10000}
              onCommit={(v) => set('autoApproveUnder', v, `auto-approve limit → $${v}`)}
              hint="Small variances on invoices under this value are accepted as low-risk"
            />
            <NumberSetting
              label="Manager approval over ($)"
              unit="$"
              value={settings.managerThreshold}
              step={500}
              min={500}
              max={100000}
              onCommit={(v) => set('managerThreshold', v, `manager threshold → $${v.toLocaleString()}`)}
              hint="Above this, only the AP Manager can approve"
            />
          </div>
        </Card>

        <Card label="Duplicates" title="Duplicate-detection sensitivity">
          <Segmented<DupSensitivity>
            value={settings.dupSensitivity}
            onChange={(v) => set('dupSensitivity', v, `duplicate sensitivity → ${v}`)}
            options={[
              { value: 'Low', label: 'Low' },
              { value: 'Medium', label: 'Medium' },
              { value: 'High', label: 'High' },
            ]}
          />
          <ul className="mt-3 space-y-1.5">
            {(Object.keys(DUP_DESC) as DupSensitivity[]).map((k) => (
              <li key={k} className={cx('flex gap-2 text-[12.5px]', settings.dupSensitivity === k ? 'text-ink' : 'text-muted')}>
                <span className={cx('mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full', settings.dupSensitivity === k ? 'bg-primary' : 'bg-line-strong')} />
                <span>
                  <b>{k}{k === 'Medium' ? ' (default)' : ''}:</b> {DUP_DESC[k]}
                </span>
              </li>
            ))}
          </ul>
        </Card>

        <Card label="Follow-ups" title="Follow-up interval">
          <select className="input w-[220px] cursor-pointer" value={settings.followUpHours} onChange={(e) => set('followUpHours', Number(e.target.value), `follow-up interval → ${Number(e.target.value) >= 120 ? '5 days' : `${e.target.value}h`}`)}>
            <option value={24}>24 hours</option>
            <option value={48}>48 hours (default)</option>
            <option value={72}>72 hours</option>
            <option value={120}>5 days</option>
          </select>
          <p className="mt-2 text-[12.5px] text-muted">“Send follow-up” becomes available on threads with no reply after this interval. The agent drafts the follow-up; a human sends it.</p>
        </Card>

        <Card className="col-span-2" label="Autonomy" title="Agent autonomy">
          <div className="grid grid-cols-2 gap-3">
            {[
              { v: 'suggest' as const, icon: <Sparkles size={17} />, t: 'Suggest only', d: 'The agent proposes every action. Even within-tolerance invoices wait for a human click in the Exception Queue.' },
              { v: 'auto' as const, icon: <Bot size={17} />, t: 'Auto-act on low-risk', d: 'The agent auto-approves low-risk invoices (High confidence, under the manager threshold, not a duplicate) for payment release. It still never pays.' },
            ].map((o) => (
              <button
                type="button"
                key={o.v}
                onClick={() => set('autonomy', o.v, `agent autonomy → ${o.t}`)}
                className={cx('flex gap-3 rounded-card border p-4 text-left transition-all duration-150', settings.autonomy === o.v ? 'border-primary bg-primary-soft ring-2 ring-primary/15' : 'border-line hover:border-line-strong')}
              >
                <span className={cx('flex h-9 w-9 shrink-0 items-center justify-center rounded-lg', settings.autonomy === o.v ? 'bg-primary text-white' : 'bg-subtle text-muted')}>{o.icon}</span>
                <span>
                  <span className="flex items-center gap-2 text-[14px] font-bold text-ink">
                    {o.t}
                    {settings.autonomy === o.v && <span className="rounded-full bg-primary px-2 py-0.5 font-mono text-[10px] font-medium text-white">ACTIVE</span>}
                  </span>
                  <span className="mt-1 block text-[12.5px] leading-snug text-muted">{o.d}</span>
                </span>
              </button>
            ))}
          </div>
          <p className="mt-3 flex items-center gap-1.5 text-[12px] text-muted">
            <ShieldCheck size={13} className="text-primary" /> In both modes the agent can only propose, hold or escalate. There is no pay action.
          </p>
        </Card>

        <Card className="col-span-2" label="Email templates" title="Editable templates with merge fields">
          <TemplateEditor />
        </Card>

        <Card className="col-span-2" label="Audit trail" title="Rule change log">
          {ruleLog.length ? (
            <AuditLog entries={ruleLog} />
          ) : (
            <p className="text-[13px] text-muted">No rule changes in this session yet. Every change you make here is logged with actor, timestamp, action and reason, and every invoice it re-classifies gets its own audit entry.</p>
          )}
        </Card>
      </div>
    </div>
  );
}
