import { useState } from 'react';
import { X } from 'lucide-react';
import { InvoiceChat } from './InvoiceChat';
import { cx } from './ui';

/** Floating Xccelera "X" button (bottom right of every screen) that opens the invoice assistant. */
export function ChatLauncher() {
  const [open, setOpen] = useState(false);
  return (
    <>
      {/* Kept mounted so the conversation survives closing the window. */}
      <div className={cx('fixed bottom-24 right-6 z-[70] w-[400px] max-w-[calc(100vw-3rem)] shadow-pop', !open && 'hidden')} role="dialog" aria-label="Invoice assistant">
        <InvoiceChat />
      </div>
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-label={open ? 'Close invoice assistant' : 'Open invoice assistant'}
        aria-expanded={open}
        className="fixed bottom-6 right-6 z-[70] flex h-14 w-14 items-center justify-center rounded-full border border-line bg-white text-ink shadow-pop transition-transform hover:scale-105"
      >
        {open ? <X size={24} /> : <img src="/brand/xccelera-mark.svg" alt="" className="h-8 w-8 object-contain" />}
      </button>
    </>
  );
}
