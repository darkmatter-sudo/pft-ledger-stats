'use strict';
// Review-only edge cases for postfiatorg/postfiatl1v2 PR #795 (FastPay outbox single-writer lock).
// Copied into wallet-proxy/ by review-run.sh, run with the repo root as cwd (like run_tests.js), and
// removed again as the runner's last step. Prints one "CASE <id> PASS|FAIL <what> :: <detail>" line per
// case and "EDGE_SUMMARY pass=N fail=M"; exit 1 if any case fails. Cases e01-e18 were declared before the
// first run (README "Edge cases"); e19-e20 were added after run 01, where mutant M01 x e18 showed the
// takeover race they pin down. The expectations are the behaviour the PR text describes.

const assert = require('node:assert/strict');
const { spawn } = require('node:child_process');
const { once } = require('node:events');
const fs = require('node:fs');
const { hostname, tmpdir } = require('node:os');
const { join } = require('node:path');
const outboxModule = require('./fastpay-certificate-outbox');

const Outbox = outboxModule.FastpayCertificateOutbox;
const STALE_MS = outboxModule.LOCK_STALE_MS ?? 60_000; // base has no export; the PR's value
const SCHEMA = 'postfiat-fastpay-certificate-outbox-lock-v1';
const HELD = /held by another writer/;

const record = id => ({ method: 'owned_apply_v3', certificate_id: id,
  request: { method: 'owned_apply_v3', params: { cert_json: JSON.stringify({ certificate_id: id }) } } });
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));

function setLock(file, content, ageMs = 0) {
  fs.writeFileSync(file + '.lock', content);
  const at = new Date(Date.now() - ageMs);
  fs.utimesSync(file + '.lock', at, at);
}
const jsonLock = owner => JSON.stringify({ schema: SCHEMA, token: 'review-' + Math.random(), ...owner }) + '\n';
const readLock = file => fs.readFileSync(file + '.lock', 'utf8');
const lockExists = file => fs.existsSync(file + '.lock');
const leftovers = dir => fs.readdirSync(dir).filter(n => /\.stale-|\.tmp-/.test(n));

// child mode: "child <file> <wal> [go-file]" opens the outbox (after go-file exists, if given) and writes
// one record; prints OK (opened and wrote; keeps running while it holds the lock), HELD (refused),
// LOST:<message> (opened, but the first write was refused) or OTHER:<message> (any other open error).
async function child(file, wal, goFile) {
  if (goFile) {
    process.stdout.write('ready\n');
    while (!fs.existsSync(goFile)) await sleep(2);
  }
  let box;
  try {
    box = new Outbox(file, { wal: wal === 'true' });
  } catch (error) {
    process.stdout.write((HELD.test(error.message) ? 'HELD' : 'OTHER:' + error.message.split('\n')[0]) + '\n');
    process.exit(0);
  }
  try {
    box.enqueue(record('child-' + process.pid));
  } catch (error) {
    process.stdout.write('LOST:' + error.message.split(' /')[0] + '\n');
    process.exit(0);
  }
  process.stdout.write('OK\n');
  setInterval(() => {}, 1_000);
}

function spawnChild(args) {
  const c = spawn(process.execPath, [__filename, 'child', ...args], { stdio: ['ignore', 'pipe', 'inherit'] });
  c.out = '';
  c.stdout.on('data', d => { c.out += d; });
  return c;
}
async function waitFor(pred, ms, what) {
  const end = Date.now() + ms;
  while (!pred()) {
    if (Date.now() > end) throw new Error('timeout waiting for ' + what);
    await sleep(5);
  }
}

const cases = [];
const add = (id, what, fn) => cases.push({ id, what, fn });

add('e01', 'empty lock file with a fresh mtime is treated as live (refused)', async d => {
  const f = join(d, 'o.json');
  setLock(f, '');
  assert.throws(() => new Outbox(f), HELD);
  return `refused; lock still empty=${readLock(f) === ''}`;
});
add('e02', 'non-JSON lock with a fresh mtime is treated as live (refused)', async d => {
  const f = join(d, 'o.json');
  setLock(f, 'not json at all');
  assert.throws(() => new Outbox(f), HELD);
  return 'refused';
});
add('e03', 'non-JSON lock older than LOCK_STALE_MS is taken over, no .stale-/.tmp- leftovers', async d => {
  const f = join(d, 'o.json');
  setLock(f, 'not json at all', STALE_MS + 1_000);
  const box = new Outbox(f);
  const owner = JSON.parse(readLock(f));
  assert.equal(owner.pid, process.pid);
  assert.equal(owner.host, hostname());
  assert.deepEqual(leftovers(d), []);
  box.close();
  return `taken over; new lock pid=${owner.pid} schema=${owner.schema}`;
});
add('e04', 'same-host lock of a live other process is refused; after that process dies it is taken over at once', async d => {
  const f = join(d, 'o.json');
  const holder = spawnChild([f, 'false']);
  await waitFor(() => holder.out.includes('OK'), 10_000, 'child lock');
  const childPid = JSON.parse(readLock(f)).pid;
  assert.throws(() => new Outbox(f), HELD);
  holder.kill('SIGKILL');
  await once(holder, 'exit');
  const t0 = Date.now();
  const box = new Outbox(f);
  const took = Date.now() - t0;
  assert.deepEqual(box.pending().map(r => r.certificate_id), ['child-' + childPid]);
  box.close();
  return `live pid ${childPid} refused; after SIGKILL taken over in ${took} ms; child record kept`;
});
add('e05', 'same-host lock with a dead pid but another schema is NOT fast-taken-over (refused until stale)', async d => {
  const f = join(d, 'o.json');
  setLock(f, JSON.stringify({ schema: 'postfiat-fastpay-certificate-outbox-lock-v0', pid: 2147483646,
    host: hostname(), token: 'x' }) + '\n');
  assert.throws(() => new Outbox(f), HELD);
  return 'refused (schema must match for the pid check)';
});
add('e06', 'same-host lock whose pid is a string is NOT fast-taken-over (refused until stale)', async d => {
  const f = join(d, 'o.json');
  setLock(f, jsonLock({ pid: String(2147483646), host: hostname() }));
  assert.throws(() => new Outbox(f), HELD);
  return 'refused (pid must be a safe integer)';
});
add('e07', 'same-host lock carrying our own pid but another token (container restart) is taken over at once', async d => {
  const f = join(d, 'o.json');
  setLock(f, jsonLock({ pid: process.pid, host: hostname() }));
  const box = new Outbox(f);
  const owner = JSON.parse(readLock(f));
  assert.ok(!String(owner.token).startsWith('review-'));
  box.close();
  return 'taken over; lock token replaced';
});
add('e08', 'foreign-host lock: refused at LOCK_STALE_MS-5s, taken over at LOCK_STALE_MS+5s', async d => {
  const f = join(d, 'o.json');
  setLock(f, jsonLock({ pid: 1, host: 'review-other-host' }), STALE_MS - 5_000);
  assert.throws(() => new Outbox(f), HELD);
  setLock(f, jsonLock({ pid: 1, host: 'review-other-host' }), STALE_MS + 5_000);
  new Outbox(f).close();
  return `refused at ${STALE_MS - 5_000} ms, taken over at ${STALE_MS + 5_000} ms`;
});
add('e09', 'close() twice is a no-op and never removes a lock another writer created after the first close', async d => {
  const f = join(d, 'o.json');
  const box = new Outbox(f);
  box.close();
  assert.equal(lockExists(f), false);
  const other = jsonLock({ pid: 1, host: 'review-other-host' });
  setLock(f, other);
  box.close();
  assert.equal(readLock(f), other);
  return 'second close kept the other lock';
});
add('e10', 'a writer that lost its lock stays failed even if the same lock content is put back', async d => {
  const f = join(d, 'o.json');
  const box = new Outbox(f);
  const mine = readLock(f);
  fs.rmSync(f + '.lock');
  assert.throws(() => box.enqueue(record('a')), /lost its writer lock/);
  fs.writeFileSync(f + '.lock', mine);
  assert.throws(() => box.enqueue(record('b')), /requires restart/);
  box.close();
  return 'lost -> requires restart (sticky)';
});
add('e11', 'refreshLock() renews a 50 s old lock mtime and keeps the writer healthy', async d => {
  const f = join(d, 'o.json');
  const box = new Outbox(f);
  const old = new Date(Date.now() - 50_000);
  fs.utimesSync(f + '.lock', old, old);
  box.refreshLock();
  const age = Date.now() - fs.statSync(f + '.lock').mtimeMs;
  assert.ok(age < 5_000, 'age ' + age);
  assert.ok(!box.failed);
  box.enqueue(record('after-refresh'));
  box.close();
  return `mtime age after refresh ${Math.round(age)} ms; enqueue ok`;
});
add('e12', 'refreshLock() after another writer replaced the lock marks the writer failed and leaves that lock', async d => {
  const f = join(d, 'o.json');
  const box = new Outbox(f);
  const other = jsonLock({ pid: 1, host: 'review-other-host' });
  setLock(f, other);
  const err = console.error;
  let logged = '';
  console.error = m => { logged += m; };
  try { box.refreshLock(); } finally { console.error = err; }
  assert.equal(box.failed, true);
  assert.equal(readLock(f), other);
  assert.match(logged, /stopped writing/);
  box.close();
  assert.equal(readLock(f), other);
  return 'failed=true, other lock untouched (also after close)';
});
add('e13', 'lock file is mode 0600 and carries schema, pid, host and a token', async d => {
  const f = join(d, 'o.json');
  const box = new Outbox(f);
  const mode = fs.statSync(f + '.lock').mode & 0o777;
  const owner = JSON.parse(readLock(f));
  box.close();
  assert.equal(mode, 0o600);
  assert.deepEqual(Object.keys(owner).sort(), ['host', 'pid', 'schema', 'token']);
  assert.equal(owner.schema, SCHEMA);
  return `mode ${mode.toString(8)}, keys ${Object.keys(owner).sort().join(',')}`;
});
add('e14', 'WAL checkpoint after the lock was lost is refused; the WAL file and dir are unchanged', async d => {
  const f = join(d, 'o.wal');
  const box = new Outbox(f, { wal: true });
  box.enqueue(record('w1'));
  const before = fs.readFileSync(f);
  fs.rmSync(f + '.lock');
  await assert.rejects(box.writeCheckpoint(), /lost its writer lock/);
  assert.ok(before.equals(fs.readFileSync(f)));
  assert.deepEqual(leftovers(d), []);
  box.close();
  return `checkpoint refused; WAL ${before.length} bytes unchanged`;
});
add('e15', 'a constructor that fails while loading releases its lock', async d => {
  const f = join(d, 'o.json');
  fs.writeFileSync(f, '{');
  let message = '';
  try { new Outbox(f); } catch (error) { message = error.message.split('\n')[0]; }
  assert.ok(message && !HELD.test(message), 'load error expected, got: ' + message);
  assert.equal(lockExists(f), false);
  fs.rmSync(f);
  new Outbox(f).close();
  return `load error "${message.slice(0, 60)}"; no lock left; next open ok`;
});
add('e16', 'locks are per file: two outboxes on two paths in one process both open', async d => {
  const a = new Outbox(join(d, 'a.json'));
  const b = new Outbox(join(d, 'b.wal'), { wal: true });
  a.enqueue(record('a'));
  b.enqueue(record('b'));
  a.close();
  b.close();
  return 'both opened and wrote';
});
async function race(d, wal, preLock) {
  const f = join(d, wal ? 'r.wal' : 'r.json');
  const go = join(d, 'go');
  if (preLock) setLock(f, jsonLock({ pid: 2147483646, host: hostname() }));
  const kids = Array.from({ length: 8 }, () => spawnChild([f, String(wal), go]));
  try {
    await waitFor(() => kids.every(k => k.out.includes('ready')), 20_000, 'children ready');
    fs.writeFileSync(go, '');
    await waitFor(() => kids.every(k => /(OK|HELD|LOST:.*|OTHER:.*)\n/.test(k.out.replace('ready\n', ''))), 20_000,
      'children result');
  } finally { for (const k of kids) k.kill('SIGKILL'); }
  await Promise.all(kids.map(k => (k.exitCode === null && k.signalCode === null ? once(k, 'exit') : null)));
  const res = kids.map(k => k.out.replace('ready\n', '').trim());
  const ok = res.filter(r => r === 'OK').length;
  const held = res.filter(r => r === 'HELD').length;
  const other = res.filter(r => r.startsWith('OTHER:'));
  const lost = res.filter(r => r.startsWith('LOST:')).length;
  return { ok, held, lost, other, res };
}
add('e17', '8 processes start on one JSON outbox at once: exactly one writer', async d => {
  const r = await race(d, false, false);
  assert.equal(r.ok, 1, JSON.stringify(r.res));
  assert.equal(r.ok + r.held + r.lost + r.other.length, 8);
  return `OK=${r.ok} HELD=${r.held} LOST=${r.lost} OTHER=${r.other.length} ${JSON.stringify([...new Set(r.other)])}`;
});
add('e18', '8 processes race to take over one dead-pid same-host WAL lock: at most one writes', async d => {
  const r = await race(d, true, true);
  assert.ok(r.ok <= 1, JSON.stringify(r.res));
  return `OK=${r.ok} HELD=${r.held} LOST=${r.lost} OTHER=${r.other.length} ${JSON.stringify([...new Set(r.other)])}`;
});
// e19/e20 force the two interleavings of removeStaleLock() deterministically in one process by wrapping
// fs.renameSync / fs.linkSync (the module calls them through the shared fs object).
function withHook(name, hook, fn) {
  const real = fs[name];
  fs[name] = function hooked(...args) { hook(args); return real.apply(fs, args); };
  try { return fn(); } finally { fs[name] = real; }
}
add('e19', 'takeover: another starter\'s new lock appears between the stale check and the move -> it is put back, we refuse', async d => {
  const f = join(d, 'o.json');
  setLock(f, jsonLock({ pid: 2147483646, host: hostname() }));       // stale: dead pid on this host
  const theirs = jsonLock({ pid: 1, host: 'review-other-starter' });
  let fired = false;
  let message = '';
  withHook('renameSync', ([from]) => {
    if (!fired && from === f + '.lock') { fired = true; fs.writeFileSync(f + '.lock', theirs); }
  }, () => { try { new Outbox(f).close(); } catch (error) { message = error.message; } });
  assert.ok(fired, 'hook did not fire');
  assert.match(message, /changed while it was being taken over|held by another writer/);
  assert.equal(readLock(f), theirs);
  assert.deepEqual(leftovers(d), []);
  return `refused ("${message.slice(0, 70)}"); the other starter's lock is back in place`;
});
add('e20', 'takeover: a third starter creates a lock while the moved lock is being put back -> we refuse, one lock remains', async d => {
  const f = join(d, 'o.json');
  setLock(f, jsonLock({ pid: 2147483646, host: hostname() }));
  const second = jsonLock({ pid: 1, host: 'review-second-starter' });
  const third = jsonLock({ pid: 1, host: 'review-third-starter' });
  let renamed = false;
  let linked = false;
  let message = '';
  withHook('renameSync', ([from]) => {
    if (!renamed && from === f + '.lock') { renamed = true; fs.writeFileSync(f + '.lock', second); }
  }, () => withHook('linkSync', ([, to]) => {
    if (!linked && to === f + '.lock') { linked = true; fs.writeFileSync(f + '.lock', third); }
  }, () => { try { new Outbox(f).close(); } catch (error) { message = error.message; } }));
  assert.ok(renamed && linked, 'hooks did not fire');
  assert.ok(message, 'the constructor must refuse');
  assert.equal(readLock(f), third);
  assert.deepEqual(leftovers(d), []);
  return `refused with "${message.slice(0, 50)}"; lock now = third starter; second starter's moved lock `
    + 'was deleted (that writer fails closed on its next write)';
});

async function main() {
  if (process.argv[2] === 'child') return child(process.argv[3], process.argv[4], process.argv[5]);
  const only = process.argv[2] ? new Set(process.argv[2].split(',')) : null;
  const root = fs.mkdtempSync(join(tmpdir(), 'review-pr795-'));
  let pass = 0;
  let fail = 0;
  try {
    for (const c of cases) {
      if (only && !only.has(c.id)) continue;
      const d = join(root, c.id);
      fs.mkdirSync(d);
      try {
        const detail = await c.fn(d);
        pass += 1;
        console.log(`CASE ${c.id} PASS ${c.what} :: ${detail}`);
      } catch (error) {
        fail += 1;
        const msg = String(error && error.message || error).split('\n')[0];
        console.log(`CASE ${c.id} FAIL ${c.what} :: ${msg.slice(0, 400)}`);
      }
    }
  } finally { fs.rmSync(root, { recursive: true, force: true }); }
  console.log(`EDGE_SUMMARY pass=${pass} fail=${fail}`);
  process.exit(fail === 0 ? 0 : 1);
}
main().catch(e => { console.error(e); process.exit(2); });
