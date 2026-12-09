import type { Role } from './types';

export type Section = 'dashboard' | 'inbox' | 'queue' | 'invoice' | 'communications' | 'reports' | 'settings' | 'approvals' | 'upload';

// Single source of truth for which role may see/open which section.
export const SECTION_ACCESS: Record<Section, Role[]> = {
  dashboard: ['clerk', 'manager'],
  inbox: ['clerk', 'manager'],
  queue: ['clerk', 'manager'],
  invoice: ['clerk', 'manager'],
  communications: ['clerk', 'manager', 'requester'],
  reports: ['clerk', 'manager'],
  settings: ['manager'],
  approvals: ['manager'],
  upload: ['clerk', 'manager'],
};

export const canAccess = (role: Role, section: Section) => SECTION_ACCESS[section].includes(role);

/** Maps the first URL segment to a section ('' = dashboard). Unknown paths fall back to dashboard. */
export function sectionForSegment(first: string | undefined): Section {
  switch (first) {
    case 'inbox': case 'queue': case 'invoice': case 'communications': case 'reports': case 'settings': case 'approvals': case 'upload':
      return first;
    default:
      return 'dashboard';
  }
}
