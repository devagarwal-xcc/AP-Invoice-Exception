/* Server-renders every page (both roles) to catch runtime errors in components. */
const g = globalThis as unknown as Record<string, unknown>;
const loc = { hash: '#/' };
g.window = { location: loc, addEventListener() {}, removeEventListener() {}, history: { length: 1, back() {} }, scrollTo() {} };
g.document = { getElementById: () => null, addEventListener() {}, removeEventListener() {}, body: {} };
g.requestAnimationFrame = (f: () => void) => setTimeout(f, 0);

async function main() {
  const React = await import('react');
  const { renderToString } = await import('react-dom/server');
  const { default: App } = await import('../src/App');
  const { useStore } = await import('../src/store/store');
  const { buildInitialState } = await import('../../legacy-server/seed/buildSeed');
  const { pickPersisted } = await import('../src/store/persist');
  useStore.getState().hydrate(pickPersisted(buildInitialState()), 1);
  const errors: string[] = [];
  const origError = console.error;
  console.error = (...a: unknown[]) => {
    const msg = a.map(String).join(' ');
    if (msg.includes('useLayoutEffect does nothing on the server')) return;
    errors.push(msg);
  };
  const thread = useStore.getState().threads[0].id;
  const routes = ['/', '/inbox', '/queue', '/queue?type=Duplicate', '/invoice/INV-2207', '/invoice/INV-2207?edit=1', '/invoice/INV-2210', '/invoice/INV-2215', '/invoice/INV-2201', '/invoice/INV-2228', '/invoice/INV-2186', '/invoice/INV-2191', '/invoice/INV-2200', '/invoice/INV-2217', '/invoice/INV-9999', '/communications', `/communications/${thread}`, '/reports', '/settings', '/upload', '/upload/DOC-0001', '/upload/DOC-0002', '/upload/DOC-9999'];
  let ok = 0;
  for (const role of ['clerk', 'manager'] as const) {
    useStore.setState({ role });
    for (const r of routes) {
      loc.hash = `#${r}`;
      try {
        const html = renderToString(React.createElement(App));
        if (html.length < 500) throw new Error(`suspiciously short output (${html.length})`);
        if (/>\s*Pay\s*</.test(html)) throw new Error('found a "Pay" button');
        ok++;
      } catch (e) {
        errors.push(`[${role}] ${r}: ${(e as Error).stack?.split('\n').slice(0, 4).join(' | ')}`);
      }
    }
  }
  console.error = origError;
  console.log(`rendered ${ok}/${routes.length * 2} route renders`);
  if (errors.length) {
    console.log(errors.join('\n'));
    process.exit(1);
  }
  process.exit(0);
}
main();
