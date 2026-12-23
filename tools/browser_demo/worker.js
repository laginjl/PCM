// Runs the PrecisionGate server code in the browser. Messages in: {id, method, path, body, type, referer}.
import { loadPyodide } from './py/pyodide.mjs';
const base = new URL('./', self.location.href).href;
const files = ['libraries.json', 'app.json', 'demo.json', 'python.json'];

// Python wants its standard library as one uncompressed zip, so put the readable sources into one here.
const table = Uint32Array.from({ length: 256 }, (_, n) => { for (let k = 0; k < 8; k++) n = n & 1 ? 0xedb88320 ^ (n >>> 1) : n >>> 1; return n; });
const crc = b => { let c = ~0; for (const x of b) c = table[(c ^ x) & 255] ^ (c >>> 8); return ~c >>> 0; };
function zip(set) {
  const text = new TextEncoder(), parts = [], index = []; let at = 0, size = 0, count = 0;
  const head = (sig, fields) => { const v = new DataView(new ArrayBuffer(fields.reduce((a, [w]) => a + w, 4))); v.setUint32(0, sig, true); let o = 4; for (const [w, x] of fields) { w === 2 ? v.setUint16(o, x, true) : v.setUint32(o, x, true); o += w; } return new Uint8Array(v.buffer); };
  for (const [name, source] of Object.entries(set)) {
    const n = text.encode(name), b = text.encode(source), same = [[2, 0x800], [2, 0], [2, 0], [2, 0x21], [4, crc(b)], [4, b.length], [4, b.length], [2, n.length], [2, 0]];
    const local = head(0x04034b50, [[2, 20], ...same]), entry = head(0x02014b50, [[2, 20], [2, 20], ...same, [2, 0], [2, 0], [2, 0], [4, 0], [4, at]]);
    parts.push(local, n, b); index.push(entry, n); at += local.length + n.length + b.length; size += entry.length + n.length; count++;
  }
  return new Blob([...parts, ...index, head(0x06054b50, [[2, 0], [2, 0], [2, count], [2, count], [4, size], [4, at], [2, 0]])]);
}
const BRIDGE = `
import json, os, sqlite3, sys
sys.path.insert(0, '/app')
os.environ.update(PG_ENV='demo', PG_FIXED_NOW='2026-12-22T10:00:00', PG_DATABASE_URL='sqlite:////app/demo.db')
with sqlite3.connect('/app/demo.db') as db:
    db.executescript(''.join(json.load(open('/app/demo.json'))))
import starlette.concurrency
async def direct(fn, *a, **k):  # a browser has no threads to hand work to
    return fn(*a, **k)
starlette.concurrency.run_in_threadpool = direct
from precisiongate.web.app import app
cookie = ''
async def call(method, target, body, kind, referer):
    global cookie
    path, _, query = target.partition('?')
    head = [(b'host', b'demo'), (b'origin', b'http://demo'), (b'referer', ('http://demo' + referer).encode()), (b'cookie', cookie.encode())]
    data = body.encode() if isinstance(body, str) else bytes(body.to_py())
    if method == 'POST':
        head += [(b'content-type', kind.encode()), (b'content-length', str(len(data)).encode())]
    out = {'status': 500, 'location': '', 'type': '', 'file': '', 'body': b''}
    async def receive():
        return {'type': 'http.request', 'body': data, 'more_body': False}
    async def send(m):
        global cookie
        if m['type'] == 'http.response.start':
            out['status'] = m['status']
            for k, v in m['headers']:
                if k == b'location': out['location'] = v.decode()
                if k == b'content-type': out['type'] = v.decode()
                if k == b'content-disposition': out['file'] = v.decode().split('"')[1]
                if k == b'set-cookie': cookie = v.decode().split(';')[0]
        else:
            out['body'] += m.get('body', b'')
    await app({'type': 'http', 'asgi': {'version': '3.0'}, 'http_version': '1.1', 'method': method, 'scheme': 'http', 'path': path, 'raw_path': path.encode(),
               'query_string': query.encode(), 'root_path': '', 'headers': head, 'server': ('demo', 80), 'client': ('browser', 0)}, receive, send)
    return [out['status'], out['location'], out['type'], out['file'], out['body'] if out['file'] else out['body'].decode()]
`;
let call, loaded = 0;
// A download that stalls for 30 seconds or breaks is tried again, twice.
async function download(name) {
  for (let turn = 1; ; turn++) {
    const stop = new AbortController(), parts = []; let timer, size = 0;
    const alive = () => { clearTimeout(timer); timer = setTimeout(() => stop.abort(), 30000); };
    try {
      alive();
      const r = await fetch(base + name, { signal: stop.signal });
      if (!r.ok) throw new Error(String(r.status));
      for (const reader = r.body.getReader(); ;) {
        const { done, value } = await reader.read(); if (done) break;
        alive(); parts.push(value); size += value.length; loaded += value.length; postMessage({ loaded });
      }
      return JSON.parse(await new Blob(parts).text());
    } catch {
      loaded -= size;
      if (turn === 3) throw new Error('A part of it could not be downloaded. Please check the internet connection and try again.');
      await new Promise(r => setTimeout(r, 1000 * turn));
    } finally { clearTimeout(timer); }
  }
}
const ready = (async () => {
  const step = text => postMessage({ step: text });
  step('Loading the program');
  const [libs, app, db, python] = await Promise.all(files.map(download));
  const py = await loadPyodide({ indexURL: base + 'py/', stdLibURL: URL.createObjectURL(zip(python)) });
  step('Preparing the hospitals');
  const put = (path, data) => { py.FS.mkdirTree(path.slice(0, path.lastIndexOf('/'))); py.FS.writeFile(path, data); };
  for (const set of [libs, app]) for (const [n, text] of Object.entries(set)) put('/app/' + n, text);
  put('/app/demo.json', JSON.stringify(db));
  step('Starting PrecisionGate');
  await py.runPythonAsync(BRIDGE);
  call = py.globals.get('call');
  postMessage({ ready: true });
})().catch(e => postMessage({ failed: e.message || String(e) }));
let queue = ready;
onmessage = ({ data: m }) => {
  queue = queue.then(async () => {
    let { method, path, body, referer, type = 'application/x-www-form-urlencoded' } = m;
    try {
      for (let i = 0; i < 5; i++) {
        const p = await call(method, path, body || '', type, referer || '/');
        const [status, location, kind, file, html] = p.toJs(); p.destroy();
        if (file) { postMessage({ id: m.id, status, file, type: kind, data: html }); return; }
        if (status !== 303) { postMessage({ id: m.id, status, html, path, method }); return; }
        [method, path, body] = ['GET', location, ''];
      }
      throw new Error('Too many redirects');
    } catch (e) { postMessage({ id: m.id, status: 500, html: '', path, error: String(e) }); }
  });
};
