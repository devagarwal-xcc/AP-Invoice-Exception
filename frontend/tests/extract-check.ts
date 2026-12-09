/* Checks that the backend document reader extracts every sample document correctly (type, number, PO, lines). */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { extractDocument } from './support/extract';
import { SAMPLE_FILES } from './support/sampleDocs';
import { SAMPLE_DIR } from './support/buildSeed';
let bad = 0;
for (const f of SAMPLE_FILES) {
  const e = extractDocument(readFileSync(join(SAMPLE_DIR, f.file)), f.format === 'pdf' ? 'application/pdf' : 'image/png', f.file);
  const okType = e.detectedType === (f.format === 'png' ? null : f.type);
  const okNum = f.format === 'png' || e.fields.number === f.number;
  const okPo = f.format === 'png' || (f.type === 'po' ? true : (e.fields.poNo ?? undefined) === f.poNo);
  const okLines = f.format === 'png' || (e.lines.length === f.lines.length && e.lines.every((l, i) => l.description === f.lines[i][0] && l.qty === (f.type === 'grn' ? f.lines[i][2] : f.lines[i][1]) && (f.type === 'grn' || l.unitPrice === f.lines[i][2])));
  const ok = okType && okNum && okPo && okLines;
  if (!ok) bad++;
  console.log(ok ? 'OK ' : 'BAD', f.file.padEnd(42), e.detectedType, e.confidence, JSON.stringify(e.fields));
  if (!okLines) console.log('     lines:', JSON.stringify(e.lines));
}
console.log(bad ? `${bad} BAD` : 'all samples extracted correctly');
process.exit(bad ? 1 : 0);
