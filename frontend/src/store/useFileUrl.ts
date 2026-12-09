import { useEffect, useState } from 'react';
import { isRemote, v1 } from './api';

/**
 * A URL for a document's original file, usable in <a>, <img> and <iframe>.
 * The file is fetched with the role header (links cannot send headers; login with cookies will make this a plain
 * link again) and shown through a blob URL, released when the component goes away. No backend (tests): no URL.
 */
export function useFileUrl(doc: { id: string; fileId: string }): string | undefined {
  const [url, setUrl] = useState<string | undefined>(undefined);
  useEffect(() => {
    if (!isRemote()) return;
    let live = true;
    let objectUrl: string | undefined;
    v1.documentFile(doc.id)
      .then((blob) => {
        if (!live) return;
        objectUrl = URL.createObjectURL(blob);
        setUrl(objectUrl);
      })
      .catch(() => live && setUrl(undefined));
    return () => {
      live = false;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [doc.id, doc.fileId]);
  return url;
}
