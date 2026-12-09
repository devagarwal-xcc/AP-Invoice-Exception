import { useEffect, useState } from 'react';
import { getToken } from '../auth/session';
import type { DocRecord } from '../types';

/** Loads the original file with the sign-in token and returns a temporary object URL for preview. */
export function useFileUrl(doc: DocRecord): string {
  const [url, setUrl] = useState('');
  useEffect(() => {
    let revoke = '';
    let alive = true;
    fetch(`/api/v1/documents/${encodeURIComponent(doc.id)}/file`, { headers: { Authorization: `Bearer ${getToken() ?? ''}` } })
      .then((r) => (r.ok ? r.blob() : Promise.reject(new Error(String(r.status)))))
      .then((b) => {
        if (!alive) return;
        revoke = URL.createObjectURL(new Blob([b], { type: doc.mime }));
        setUrl(revoke);
      })
      .catch(() => alive && setUrl(''));
    return () => {
      alive = false;
      if (revoke) URL.revokeObjectURL(revoke);
    };
  }, [doc.id, doc.mime]);
  return url;
}
