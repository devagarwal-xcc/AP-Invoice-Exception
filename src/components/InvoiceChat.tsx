import { useEffect, useRef, useState, type FormEvent } from 'react';
import { Bot, ExternalLink, Send, UserRound } from 'lucide-react';
import { useStore } from '../store/store';
import { navigate } from '../router';
import { answerQuestion, type ChatAnswer } from '../agent/chat';
import { fmtRelative } from '../agent/format';
import { MonoLabel, cx } from './ui';

interface Msg {
  id: number;
  from: 'user' | 'bot';
  text: string;
  answer?: ChatAnswer;
}

const TONE = { ok: 'text-ok-fg', warn: 'text-warn-fg', bad: 'text-bad-fg' } as const;
const START: Msg = { id: 0, from: 'bot', text: 'Hi! Ask me about any invoice, for example “status of INV-2207” or “has the buyer replied on INV-2209?”. I read live data from the Invoice Inbox.' };

export function InvoiceChat() {
  const [msgs, setMsgs] = useState<Msg[]>([START]);
  const [q, setQ] = useState('');
  const end = useRef<HTMLDivElement>(null);
  const seq = useRef(1);

  useEffect(() => {
    end.current?.scrollIntoView({ block: 'nearest' });
  }, [msgs]);

  const ask = (text: string) => {
    const t = text.trim();
    if (!t) return;
    const open = t.match(/^open\s+(INV-\d+)/i);
    if (open) return navigate(`/invoice/${open[1].toUpperCase()}`);
    const { invoices, threads, audit, vendors } = useStore.getState();
    const answer = answerQuestion(t, { invoices, threads, audit, vendors });
    setMsgs((m) => [...m, { id: seq.current++, from: 'user', text: t }, { id: seq.current++, from: 'bot', text: answer.text, answer }]);
    setQ('');
  };
  const submit = (e: FormEvent) => {
    e.preventDefault();
    ask(q);
  };

  return (
    <section className="card flex h-[460px] flex-col overflow-hidden" aria-label="Invoice assistant">
      <header className="flex items-center gap-3 border-b border-line px-4 py-3">
        <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-primary-soft text-primary"><Bot size={17} /></span>
        <div>
          <MonoLabel>Invoice assistant</MonoLabel>
          <div className="text-[13px] font-semibold text-ink">Ask for status &amp; buyer updates</div>
        </div>
      </header>
      <div className="thin-scroll flex-1 space-y-3 overflow-y-auto px-4 py-3">
        {msgs.map((m) => (
          <div key={m.id} className={cx('flex gap-2', m.from === 'user' && 'flex-row-reverse')}>
            <span className={cx('mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full', m.from === 'user' ? 'bg-ink text-white' : 'bg-primary-soft text-primary')}>
              {m.from === 'user' ? <UserRound size={13} /> : <Bot size={13} />}
            </span>
            <div className={cx('max-w-[88%] rounded-card px-3 py-2 text-[13px] leading-snug', m.from === 'user' ? 'bg-primary text-white' : 'border border-line bg-subtle text-ink')}>
              <p>{m.text}</p>
              {m.answer?.facts && (
                <dl className="mt-2 space-y-1 border-t border-line pt-2">
                  {m.answer.facts.map((f, i) => (
                    <div key={i} className="flex gap-2 text-[12.5px]">
                      <dt className="w-[92px] shrink-0 text-muted">{f.label}</dt>
                      <dd className={cx('min-w-0 flex-1 font-medium', f.tone && TONE[f.tone])}>{f.value}</dd>
                    </div>
                  ))}
                </dl>
              )}
              {m.answer?.updatesTitle && (
                <div className="mt-2 border-t border-line pt-2">
                  <div className="mb-1 font-mono text-[10.5px] uppercase text-label">{m.answer.updatesTitle}</div>
                  <ul className="space-y-1.5">
                    {m.answer.updates!.map((u, i) => (
                      <li key={i} className="rounded-ctl bg-surface px-2 py-1.5 text-[12.5px]">
                        <span className="flex justify-between gap-2 text-[11.5px] text-muted">
                          <span className="font-semibold text-ink">{u.who} <span className="font-normal">· {u.kind}</span></span>
                          <span>{fmtRelative(u.when)}</span>
                        </span>
                        {u.text}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              {m.answer?.invoiceId && (
                <button type="button" className="mt-2 inline-flex items-center gap-1 text-[12px] font-medium text-primary hover:underline" onClick={() => navigate(`/invoice/${m.answer!.invoiceId}`)}>
                  Open {m.answer.invoiceId} <ExternalLink size={12} />
                </button>
              )}
              {m.answer?.suggestions && !m.answer.invoiceId && (
                <div className="mt-2 flex flex-wrap gap-1.5">
                  {m.answer.suggestions.map((s) => (
                    <button key={s} type="button" onClick={() => ask(s)} className="rounded-full border border-line bg-surface px-2.5 py-1 text-[12px] text-primary hover:border-primary">{s}</button>
                  ))}
                </div>
              )}
            </div>
          </div>
        ))}
        <div ref={end} />
      </div>
      <form onSubmit={submit} className="flex gap-2 border-t border-line p-3">
        <input className="input h-10 flex-1" placeholder="Invoice or PO number, e.g. INV-2207" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Ask about an invoice" />
        <button type="submit" disabled={!q.trim()} className="flex h-10 w-10 items-center justify-center rounded-ctl bg-primary text-white hover:bg-primary-hover disabled:bg-[#9DB0F2]" aria-label="Send">
          <Send size={16} />
        </button>
      </form>
    </section>
  );
}
