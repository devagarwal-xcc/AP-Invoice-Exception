/**
 * "Run" for demo flows F2–F5: plays each flow end to end through the real app actions
 * (the same ones a person would click), moving between screens and narrating each step in a toast.
 * Timing follows the agent speed control (1x / 2x / 4x).
 */
import { useStore } from '../store/store';
import { navigate } from '../router';

export type FlowId = 'F2' | 'F3' | 'F4' | 'F5';

const S = () => useStore.getState();
let running = false;
let runEpoch = -1;

class Cancelled extends Error {}

export const isFlowRunning = () => running;

async function pause(ms: number) {
  await new Promise<void>((r) => setTimeout(r, ms / S().speed));
  // Stop if the demo was reset while the flow was playing.
  if (S().epoch !== runEpoch) throw new Cancelled();
}

function say(flow: FlowId, step: number, total: number, text: string) {
  S().toast('info', `${flow} · Step ${step} of ${total}`, text);
}

function threadFor(invoiceId: string, counterpart?: string) {
  return S().threads.find((t) => t.invoiceId === invoiceId && t.status !== 'Closed' && (!counterpart || t.counterpartName === counterpart));
}

/** Returns an error message if the flow can't start from the current data, else null. */
export function flowBlocker(flow: FlowId): string | null {
  const inv = S().invoices;
  switch (flow) {
    case 'F2':
      return inv['INV-2207']?.status === 'Exception' && !inv['INV-2207'].awaitingReply && !inv['INV-2207'].manualReview ? null : 'INV-2207 has already been worked on.';
    case 'F3':
      return inv['INV-2209']?.status === 'Exception' && !inv['INV-2209'].awaitingReply ? null : 'INV-2209 has already been worked on.';
    case 'F4':
      return inv['INV-2210']?.status === 'On hold' && inv['INV-2210'].duplicateOf ? null : 'INV-2210 has already been handled.';
    case 'F5':
      return inv['INV-2215']?.escalated && inv['INV-2215'].status === 'Exception' ? null : 'INV-2215 has already been handled.';
  }
}

async function runF2() {
  const T = 5;
  S().setRole('clerk');
  navigate('/invoice/INV-2207');
  say('F2', 1, T, 'The agent flagged INV-2207: M8 hex bolts at €4.20 vs PO €4.00 (+5%), over the 2% tolerance. It drafted a supplier query.');
  await pause(3000);
  navigate('/invoice/INV-2207?edit=1');
  const d = S().invoices['INV-2207'].draft!;
  S().updateDraft('INV-2207', { body: d.body.replace('Kind regards,', 'We would appreciate the credit note this week so we can capture the early-payment discount.\n\nKind regards,') });
  say('F2', 2, T, 'Priya edits the drafted email: the draft is now tagged "Edited by Priya".');
  await pause(3000);
  await S().sendDraft('INV-2207');
  say('F2', 3, T, 'Priya clicks Approve & Send. The invoice is now Awaiting reply.');
  await pause(2500);
  const t = threadFor('INV-2207');
  if (t) navigate(`/communications/${t.id}`);
  say('F2', 4, T, 'In Communications, "Simulate reply": the supplier agrees to issue credit note CN-0912. The agent processes it.');
  await pause(1200);
  if (t) await S().simulateReply(t.id);
  navigate('/invoice/INV-2207');
  say('F2', 5, T, 'Resolved with credit note CN-0912. The audit trail at the bottom shows every step.');
}

async function runF3() {
  const T = 5;
  S().setRole('clerk');
  navigate('/invoice/INV-2209');
  say('F3', 1, T, 'INV-2209 (Nordic Office Supplies, $1,860.00) has no goods receipt. The agent drafted a delivery confirmation request to Sophie Martin.');
  await pause(3000);
  await S().sendDraft('INV-2209');
  say('F3', 2, T, 'Priya clicks Approve & Send: the request goes to Sophie.');
  await pause(2500);
  S().setRole('requester');
  navigate('/');
  say('F3', 3, T, 'Switching to Sophie (Requester): the request is in her mailbox. She confirms the delivery.');
  await pause(3000);
  const t = threadFor('INV-2209', 'Sophie Martin');
  if (t) await S().requesterReply(t.id, 'Yes, confirmed: the 4 chairs, 12 desk lamps and 20 boxes of markers all arrived in good condition. Please go ahead.');
  say('F3', 4, T, 'The agent posts GRN-5530 and re-runs the 3-way match.');
  await pause(2000);
  S().setRole('clerk');
  navigate('/invoice/INV-2209');
  say('F3', 5, T, 'Back as Priya: the status moved Exception → Matched and the GRN column is all green.');
}

async function runF4() {
  const T = 3;
  S().setRole('clerk');
  navigate('/invoice/INV-2210');
  say('F4', 1, T, 'The agent put INV-2210 on hold: likely duplicate of INV-2198 (same vendor, same $4,575.00, same invoice date). Compare them side by side.');
  await pause(4000);
  await S().approve('INV-2210');
  say('F4', 2, T, 'Priya clicks Confirm duplicate: INV-2210 is rejected and the supplier is notified.');
  await pause(3000);
  navigate('/');
  say('F4', 3, T, 'Dashboard: "Duplicates prevented" went up by 1.');
}

async function runF5() {
  const T = 4;
  S().setRole('clerk');
  navigate('/queue');
  say('F5', 1, T, 'As Priya: INV-2215 (Helios, $12,000.00, +3.2%) is over the $5,000 threshold, so the agent escalated it. Her button reads "Requires manager approval".');
  await pause(4000);
  S().setRole('manager');
  navigate('/queue');
  say('F5', 2, T, 'Switching to Daniel (AP Manager): INV-2215 is pinned under "Awaiting your approval".');
  await pause(3500);
  await S().approve('INV-2215');
  say('F5', 3, T, 'Daniel approves it from the queue.');
  await pause(2500);
  navigate('/invoice/INV-2215');
  say('F5', 4, T, 'Approved by manager. The audit trail shows the actor as Daniel Weber (Manager).');
}

export async function runFlow(flow: FlowId) {
  if (running) {
    S().toast('warning', 'A demo flow is already running', 'Wait for it to finish');
    return;
  }
  const blocked = flowBlocker(flow);
  if (blocked) {
    S().toast('warning', `${flow} can't run`, `${blocked} Click Reset demo to run it again.`);
    return;
  }
  running = true;
  runEpoch = S().epoch;
  try {
    await { F2: runF2, F3: runF3, F4: runF4, F5: runF5 }[flow]();
    S().toast('success', `${flow} complete`, 'Use Reset demo to run the flows again from scratch.');
  } catch (e) {
    if (!(e instanceof Cancelled)) throw e;
  } finally {
    running = false;
  }
}
