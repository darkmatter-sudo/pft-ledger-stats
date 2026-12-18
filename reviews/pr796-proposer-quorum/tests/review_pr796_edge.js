'use strict';
// Review-only edge cases for postfiatl1v2 PR #796 (proposer height from a quorum of fleet validators).
// Not part of the PR. Copied into wallet-proxy/ of a scratch tree by review-run.sh and removed afterwards.
// Each case prints "CASE eNN PASS|FAIL <what> :: expected=<..> actual=<..>"; exit 1 if any case FAILs.
// "pref:<id>" = every one of 2*N resolveRpcTarget calls picked <id>; "rotate" = the calls covered every
// fleet validator (no preference); "throw:<msg>" = create() refused the config.
const assert = require('node:assert/strict');
const net = require('node:net');
const { once } = require('node:events');
const { create } = require('./rpc-routing');

const SUBMIT = 'mempool_submit_signed_transfer_finality';

// servers: name -> status height; fleet: [validatorId, serverName] pairs (two ids may share a server)
async function setup({ servers, fleet, replicas = [], ttl } = {}) {
  const state = { now: 100_000, heights: new Map(Object.entries(servers)), socks: new Map() };
  for (const name of [...Object.keys(servers), ...replicas]) {
    if (!state.heights.has(name)) state.heights.set(name, 0);
    const srv = net.createServer(socket => socket.once('data', data => {
      const req = JSON.parse(data);
      const result = req.method === 'status' ? { block_height: state.heights.get(name) } : { validatorId: name };
      socket.end(JSON.stringify({ id: req.id, ok: true, result }) + '\n');
    }));
    srv.listen(0, '127.0.0.1');
    await once(srv, 'listening');
    state.socks.set(name, srv);
  }
  const ep = name => ({ host: '127.0.0.1', port: state.socks.get(name).address().port });
  const rpcFleet = fleet.map(([validatorId, name]) => ({ validatorId, ...ep(name) }));
  const replicaSpec = replicas.map((name, i) => `r${i}=127.0.0.1:${ep(name).port}`).join(',');
  const runtime = { net, RPC_FLEET: rpcFleet, RPC_FLEET_CONFIGURED: true, FINALITY_METHODS: new Set([SUBMIT]),
    PROPOSER_REFRESH_ENABLED: false, upstreamClockMs: () => state.now, RPC_READ_REPLICAS: replicaSpec,
    TCP_TIMEOUT_MS: 1000, ...(ttl ? { PROPOSER_TIP_TTL_MS: ttl } : {}) };
  const close = () => state.socks.forEach(s => s.close());
  let proxy;
  try { proxy = create(runtime); } catch (e) { close(); throw e; }
  const report = async (name, height) => { // one status read answered by server <name>
    if (height !== undefined) state.heights.set(name, height);
    const { host, port } = ep(name);
    await proxy.rpcTcpRequest(host, port, { id: `s-${name}-${state.now}`, method: 'status' });
  };
  const choice = async () => {
    const seen = [];
    for (let i = 0; i < 2 * rpcFleet.length; i += 1) seen.push((await proxy.resolveRpcTarget(SUBMIT)).endpoint.validatorId);
    const uniq = [...new Set(seen)];
    if (uniq.length === 1 && rpcFleet.length > 1) return `pref:${uniq[0]}`;
    if (rpcFleet.length === 1) return `pref:${uniq[0]}`;
    return uniq.length === rpcFleet.length ? 'rotate' : `mixed:${seen.join('/')}`;
  };
  const done = () => { proxy.stopUpstreamRpc(); close(); };
  return { state, report, choice, done };
}

let failed = 0;
function result(id, what, expected, actual) {
  const ok = expected === actual;
  if (!ok) failed += 1;
  console.log(`CASE ${id} ${ok ? 'PASS' : 'FAIL'} ${what} :: expected=${expected} actual=${actual}`);
}

const FOUR = { servers: { a: 10, b: 10, c: 10, d: 10 }, fleet: [['v0', 'a'], ['v1', 'b'], ['v2', 'c'], ['v3', 'd']] };

const CASES = [
  ['e01', 'fleet of 1 (quorum 1): one report at 10 -> next 11 % 1 = v0', 'pref:v0', async () => {
    const h = await setup({ servers: { a: 10 }, fleet: [['v0', 'a']] });
    try { await h.report('a'); return await h.choice(); } finally { h.done(); }
  }],
  ['e02', 'fleet of 3 (quorum 3): 2 fresh reports -> no preference', 'rotate', async () => {
    const h = await setup({ servers: { a: 10, b: 10, c: 10 }, fleet: [['v0', 'a'], ['v1', 'b'], ['v2', 'c']] });
    try { await h.report('a'); await h.report('b'); return await h.choice(); } finally { h.done(); }
  }],
  ['e03', 'fleet of 3 (quorum 3): 3 reports at 10 -> 11 % 3 = v2', 'pref:v2', async () => {
    const h = await setup({ servers: { a: 10, b: 10, c: 10 }, fleet: [['v0', 'a'], ['v1', 'b'], ['v2', 'c']] });
    try { for (const s of ['a', 'b', 'c']) await h.report(s); return await h.choice(); } finally { h.done(); }
  }],
  ['e04', 'fleet of 2 (quorum 2): 1 fresh report -> no preference', 'rotate', async () => {
    const h = await setup({ servers: { a: 10, b: 10 }, fleet: [['v0', 'a'], ['v1', 'b']] });
    try { await h.report('a'); return await h.choice(); } finally { h.done(); }
  }],
  ['e05', 'duplicate endpoint: v0+v1 share one host:port; reports from 2 distinct endpoints (a, c) of 4 entries, quorum 3 -> spec: no preference', 'rotate', async () => {
    const h = await setup({ servers: { a: 10, c: 10, d: 10 }, fleet: [['v0', 'a'], ['v1', 'a'], ['v2', 'c'], ['v3', 'd']] });
    try { await h.report('a'); await h.report('c'); return await h.choice(); } finally { h.done(); }
  }],
  ['e06', 'read replica that is also a fleet endpoint -> create() refuses the config', 'throw:overlaps', async () => {
    try {
      const h = await setup({ servers: { a: 10, b: 10, c: 10, d: 10 }, fleet: FOUR.fleet, replicas: ['a'] });
      h.done();
      return 'created';
    } catch (e) { return /overlaps validator endpoint/.test(e.message) ? 'throw:overlaps' : `throw:${e.message}`; }
  }],
  ['e07', 'read replica (not in fleet) reporting 11 while the quorum is at 10 -> ignored, stays 11 % 4 = v3', 'pref:v3', async () => {
    const h = await setup({ ...FOUR, replicas: ['r'] });
    try { for (const s of ['a', 'b', 'c']) await h.report(s); await h.report('r', 11); return await h.choice(); } finally { h.done(); }
  }],
  ['e08', 'backward clock step of 5 s after 3 reports -> reports dropped, no preference (also after the clock returns)', 'rotate/rotate', async () => {
    const h = await setup(FOUR);
    try {
      for (const s of ['a', 'b', 'c']) await h.report(s);
      h.state.now -= 5000; const x = await h.choice();
      h.state.now += 5000; const y = await h.choice();
      return `${x}/${y}`;
    } finally { h.done(); }
  }],
  ['e09', 'report age exactly PROPOSER_TIP_TTL_MS (15000) -> still fresh; 15001 -> no preference', 'pref:v3/rotate', async () => {
    const h = await setup(FOUR);
    try {
      for (const s of ['a', 'b', 'c']) await h.report(s);
      h.state.now += 15_000; const x = await h.choice();
      h.state.now += 1; const y = await h.choice();
      return `${x}/${y}`;
    } finally { h.done(); }
  }],
  ['e10', 'height regression: v0 reports 11 then 10 (5 s later, others re-report 10) -> the 11 is kept until it expires', 'pref:v0/pref:v0/pref:v3', async () => {
    const h = await setup(FOUR);
    try {
      for (const s of ['b', 'c', 'd']) await h.report(s); await h.report('a', 11);
      const x = await h.choice();                     // quorum 10, a=11 (lead 1) -> 12 % 4 = v0
      h.state.now += 5000; await h.report('a', 10); for (const s of ['b', 'c', 'd']) await h.report(s);
      const y = await h.choice();                     // a's lower report is not recorded; 11 still fresh
      h.state.now += 10_001; for (const s of ['b', 'c', 'd']) await h.report(s);
      const z = await h.choice();                     // a's 11 (t0) expired, a has no entry; quorum 10 -> v3
      return `${x}/${y}/${z}`;
    } finally { h.done(); }
  }],
  ['e11', 'lead of exactly 1 block via status: quorum at 10, v3 reports 11 -> 12 % 4 = v0', 'pref:v0', async () => {
    const h = await setup(FOUR);
    try { for (const s of ['a', 'b', 'c']) await h.report(s); await h.report('d', 11); return await h.choice(); } finally { h.done(); }
  }],
  ['e12', 'lead of 2 blocks via status: quorum at 10, v3 reports 12 -> ignored, 11 % 4 = v3', 'pref:v3', async () => {
    const h = await setup(FOUR);
    try { for (const s of ['a', 'b', 'c']) await h.report(s); await h.report('d', 12); return await h.choice(); } finally { h.done(); }
  }],
  ['e13', 'spread heights 10/11/12/13 (quorum 3): 3rd highest 11 + 1 lead = 12 -> 13 % 4 = v1', 'pref:v1', async () => {
    const h = await setup(FOUR);
    try { await h.report('a', 10); await h.report('b', 11); await h.report('c', 12); await h.report('d', 13); return await h.choice(); } finally { h.done(); }
  }],
  ['e14', 'steady chain: a quorum re-reports the same height 10 s later -> report time refreshed, preference still set at 16 s', 'pref:v3', async () => {
    const h = await setup(FOUR);
    try {
      for (const s of ['a', 'b', 'c']) await h.report(s);
      h.state.now += 10_000; for (const s of ['a', 'b', 'c']) await h.report(s);
      h.state.now += 6000; return await h.choice();
    } finally { h.done(); }
  }],
];

async function main() {
  assert.ok(CASES.length >= 8);
  const only = process.argv[2];
  for (const [id, what, expected, fn] of CASES) {
    if (only && only !== id) continue;
    let actual;
    try { actual = await fn(); } catch (e) { actual = `error:${e.message}`; }
    result(id, what, expected, actual);
  }
  console.log(`EDGE_SUMMARY cases=${only ? 1 : CASES.length} failed=${failed}`);
  process.exit(failed === 0 ? 0 : 1);
}
main().catch(e => { console.error(e); process.exit(2); });
