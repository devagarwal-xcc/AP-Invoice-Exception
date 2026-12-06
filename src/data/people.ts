import type { Person, Role } from '../types';

export const PEOPLE: Record<string, Person> = {
  'Sophie Martin': { name: 'Sophie Martin', department: 'Operations', email: 'sophie.martin@northwind-mfg.com' },
  'Marcus Lee': { name: 'Marcus Lee', department: 'Facilities', email: 'marcus.lee@northwind-mfg.com' },
  'Elena Rossi': { name: 'Elena Rossi', department: 'Procurement', email: 'elena.rossi@northwind-mfg.com' },
  'James Carter': { name: 'James Carter', department: 'Engineering', email: 'james.carter@northwind-mfg.com' },
};

export const USERS: Record<Role, { name: string; first: string; initials: string; title: string; label: string; description: string; email: string }> = {
  clerk: {
    name: 'Priya Sharma',
    first: 'Priya',
    initials: 'PS',
    title: 'AP Clerk',
    label: 'Priya Sharma (Clerk)',
    description: 'Works the exception queue: approves, edits or rejects agent actions and sends supplier emails. Items over the manager threshold need Daniel.',
    email: 'priya.sharma@northwind-mfg.com',
  },
  manager: {
    name: 'Daniel Weber',
    first: 'Daniel',
    initials: 'DW',
    title: 'AP Manager',
    label: 'Daniel Weber (Manager)',
    description: 'Everything the clerk can do, plus high-value approvals, tolerance rules and agent autonomy.',
    email: 'daniel.weber@northwind-mfg.com',
  },
  requester: {
    name: 'Sophie Martin',
    first: 'Sophie',
    initials: 'SM',
    title: 'Requester (view only)',
    label: 'Sophie Martin (Requester)',
    description: 'Operations requester. Sees only the requests Accounts Payable sends her, and can confirm deliveries. Cannot approve anything.',
    email: 'sophie.martin@northwind-mfg.com',
  },
};

export const AP_MAILBOX = 'ap@northwind-mfg.com';
export const COMPANY = 'Northwind Manufacturing';
