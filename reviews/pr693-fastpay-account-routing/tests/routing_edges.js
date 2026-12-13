'use strict';
// Out-of-tree edge cases for postfiatorg/postfiatl1v2 PR #693 ("Preserve FastPay account routing
// on the Wave D proxy"). Usage: node routing_edges.js <tree>/wallet-proxy
// Loads the tree's own rpc-routing.js and drives it against mock RPC servers on 127.0.0.1:
//   replicas   answer every method with a STALE view (balance 100, trustline 5)
//   validators answer with the FRESH view after a FastPay unwrap (balance 150, trustline 9)
// Results are identical per role so majority grouping sees one group; the answering server's
// name rides in an extra envelope field `served_by` (outside `result`).
// E06/E07 use a stale replica trustline to show WHERE the read goes; whether a real replica can
// lag on trustlines is a code-read question (README, classification table), not proven here.
// Each case prints "CASE <id> <text> expected=<e> actual=<a> -> PASS|FAIL". Cases tagged
// [residual] record the CURRENT behaviour of a FastPay-mutable method that still goes to a
// replica; they pass when the behaviour matches what the code says, they are not a verdict.
// Ends with "EDGES total=N failed=F"; exit code = F (0 = every expectation met).
const net = require('net');
const path = require('path');

const dir = process.argv[2];
if (!dir) { console.error('usage: node routing_edges.js <tree>/wallet-proxy'); process.exit(100); }
const { create } = require(path.resolve(dir, 'rpc-routing.js'));

function mockServer(name, view) {
  return new Promise((resolve, reject) => {
    const requests = [];
    const sockets = new Set();
    const server = net.createServer((socket) => {
      sockets.add(socket);
      socket.on('close', () => sockets.delete(socket));
      let buf = '';
      socket.on('data', (chunk) => {
        buf += chunk.toString('utf8');
        let i;
        while ((i = buf.indexOf('\n')) >= 0) {
          const raw = buf.slice(0, i).trim();
          buf = buf.slice(i + 1);
          if (!raw) continue;
          const req = JSON.parse(raw);
          requests.push(req.method);
          let result;
          if (req.method === 'account') result = { address: 'pf1', balance: view.balance };
          else if (req.method === 'account_assets' || req.method === 'account_lines') {
            result = { account: 'pf1', assets: [{ asset_id: 'pfUSDC', balance: view.line }] };
          } else if (req.method === 'owned_objects') {
            result = { objects: view.objects, truncated: false };
          } else result = { method: req.method };
          socket.write(JSON.stringify({
            version: 'postfiat-local-rpc-v1', id: req.id, ok: true, result, error: null, events: [], served_by: name,
          }) + '\n');
        }
      });
    });
    server.on('error', reject);
    server.listen(0, '127.0.0.1', () => resolve({
      name, port: server.address().port, requests,
      close: () => new Promise((done) => { for (const s of sockets) s.destroy(); server.close(() => done()); }),
    }));
  });
}

// A port that refuses connections: listen, read the port, close.
function deadPort() {
  return new Promise((resolve) => {
    const s = net.createServer();
    s.listen(0, '127.0.0.1', () => { const { port } = s.address(); s.close(() => resolve(port)); });
  });
}

const STALE = { balance: '100', line: '5', objects: [] };
const FRESH = { balance: '150', line: '9', objects: [{ object_id: 'o1', amount: '50' }] };
let total = 0;
let failed = 0;
function record(id, text, expected, actual) {
  total += 1;
  const ok = JSON.stringify(expected) === JSON.stringify(actual);
  if (!ok) failed += 1;
  console.log(`CASE ${id} ${text} expected=${JSON.stringify(expected)} actual=${JSON.stringify(actual)} -> ${ok ? 'PASS' : 'FAIL'}`);
}
async function attempt(id, text, expected, fn) {
  let actual;
  try { actual = await fn(); } catch (e) { actual = `threw: ${e && e.message ? e.message : String(e)}`; }
  record(id, text, expected, actual);
}
const servedBy = (fwd) => JSON.parse(fwd.line).served_by;
const kind = (id) => (id || '').replace(/-\d+$/, '');

async function main() {
  const r0 = await mockServer('replica-0', STALE);
  const r1 = await mockServer('replica-1', STALE);
  const v = [await mockServer('validator-0', FRESH), await mockServer('validator-1', FRESH),
    await mockServer('validator-2', FRESH)];
  const replicaHits = () => r0.requests.length + r1.requests.length;
  const fleet = v.map((s) => ({ validatorId: s.name, host: '127.0.0.1', port: s.port }));
  const opts = (rpcFleet) => ({
    ENABLE_UPSTREAM_KEEPALIVE: true, RPC_FLEET: rpcFleet, RPC_FLEET_CONFIGURED: true,
    RPC_HOST: '127.0.0.1', RPC_PORT: rpcFleet[0].port,
    RPC_READ_REPLICAS: `replica-0=127.0.0.1:${r0.port},replica-1=127.0.0.1:${r1.port}`,
    TCP_TIMEOUT_MS: 2000, WALLET_SUBSCRIPTION_READ_TIMEOUT_MS: 2000, net,
  });
  const routing = create(opts(fleet));
  const routings = [routing];
  try {
    // Controls: replica routing itself still works for a block-derived method.
    await attempt('CTRL1', 'control: tx resolves to a replica', 'replica',
      async () => kind((await routing.resolveRpcTarget('tx')).endpoint.validatorId));
    await attempt('CTRL2', 'control: owned_objects resolves to a validator (not a replica method on any tree)', 'validator',
      async () => kind((await routing.resolveRpcTarget('owned_objects')).endpoint.validatorId));

    // E01-E03 direct account reads (the PR's claim).
    await attempt('E01', 'account: resolveRpcTarget picks a validator, not a replica', 'validator',
      async () => kind((await routing.resolveRpcTarget('account')).endpoint.validatorId));
    await attempt('E02', 'account: direct forward via the resolved target returns the post-unwrap balance', '150',
      async () => {
        const t = await routing.resolveRpcTarget('account');
        const fwd = await routing.rpcForwardLine({ id: 'e02', method: 'account', params: { address: 'pf1' } }, 2000, 'default', t.endpoint);
        return JSON.parse(fwd.line).result.balance;
      });
    await attempt('E03', 'account: a replica passed as preferredEndpoint (target resolved before an upgrade) is not used', 'validator',
      async () => {
        const replica = routing.READ_REPLICAS[0];
        const fwd = await routing.rpcForwardLine({ id: 'e03', method: 'account', params: { address: 'pf1' } }, 2000, 'default', { ...replica });
        return kind(servedBy(fwd));
      });

    // E04-E05 majority reads and the wallet subscription snapshot.
    await attempt('E04', 'account: readFleetRpcMajority = fresh balance from all 3 validators, no read_replica flag', ['150', 3, 3, null],
      async () => {
        const m = await routing.readFleetRpcMajority('account', { address: 'pf1' });
        return [m.result.balance, m.source.consensus_count, m.source.fleet_count, m.source.read_replica ?? null];
      });
    await attempt('E05', 'wallet_subscribe snapshot (address + owner key): account and owned both from validators, 0 replica requests', ['150', 1, null, null, 0],
      async () => {
        const before = replicaHits();
        const s = await routing.fetchWalletSnapshot({ address: 'pf1', owner_public_key_hex: 'aa'.repeat(32) });
        return [s.account.balance, s.owned.objects.length, s.sources.account.read_replica ?? null,
          s.sources.owned.read_replica ?? null, replicaHits() - before];
      });

    // E06-E07 residual: issued-asset trustlines are FastPay-mutable (an issued unwrap credits
    // the recipient's trustline) but account_assets / account_lines stay replica methods.
    await attempt('E06', '[residual] wallet_subscribe include_assets: assets read from a replica (stale trustline 5, validators have 9)', ['5', true],
      async () => {
        const s = await routing.fetchWalletSnapshot({ address: 'pf1', include_assets: true });
        return [s.assets.assets[0].balance, s.sources.assets.read_replica ?? null];
      });
    await attempt('E07', '[residual] account_lines direct read: resolves to a replica (trustlines; FastPay-mutable only in the code-read cases of the README)', 'replica',
      async () => kind((await routing.resolveRpcTarget('account_lines')).endpoint.validatorId));

    // E08-E09 method casing and unknown methods: exact Set membership, so anything else goes to validators.
    for (const [id, m] of [['E08a', 'Account'], ['E08b', 'ACCOUNT'], ['E08c', 'account_LINES'], ['E08d', ' account']]) {
      await attempt(id, `casing/whitespace '${m}': not a replica method, resolves to a validator`, 'validator',
        async () => kind((await routing.resolveRpcTarget(m)).endpoint.validatorId));
    }
    await attempt('E09', 'unknown method account_balance_v9: resolves to a validator, never a replica', ['validator', 0],
      async () => {
        const before = replicaHits();
        const t = await routing.resolveRpcTarget('account_balance_v9');
        const fwd = await routing.rpcForwardLine({ id: 'e09', method: 'account_balance_v9', params: {} }, 2000, 'default', t.endpoint);
        return [kind(servedBy(fwd)), replicaHits() - before];
      });

    // E10-E12 failover and majority with one validator down.
    const dead = await deadPort();
    const downFleet = [{ validatorId: 'validator-down', host: '127.0.0.1', port: dead }, fleet[1], fleet[2]];
    const rd = create(opts(downFleet));
    routings.push(rd);
    await attempt('E10', 'moved-method failover: account with validator 0 refusing connections fails over to another validator, not a replica', ['validator', '150', 0],
      async () => {
        const before = replicaHits();
        const fwd = await rd.rpcForwardLine({ id: 'e10', method: 'account', params: { address: 'pf1' } }, 2000, 'default', downFleet[0]);
        return [kind(servedBy(fwd)), JSON.parse(fwd.line).result.balance, replicaHits() - before];
      });
    await attempt('E11', 'majority read account, 3 validators, 1 down: ok, fresh, consensus 2 of 3, no replica', [true, '150', 2, 3, null],
      async () => {
        const m = await rd.readFleetRpcMajority('account', { address: 'pf1' });
        return [m.ok, m.result.balance, m.source.consensus_count, m.source.fleet_count, m.source.read_replica ?? null];
      });
    const twoFleet = [{ validatorId: 'validator-down', host: '127.0.0.1', port: dead }, fleet[1]];
    const r2 = create(opts(twoFleet));
    routings.push(r2);
    await attempt('E12', 'majority read account, 2 validators, 1 down: answered by 1 of 2 (ok, consensus 1) - recorded, pre-existing', [true, '150', 1, 2],
      async () => {
        const m = await r2.readFleetRpcMajority('account', { address: 'pf1' });
        return [m.ok, m.result.balance, m.source.consensus_count, m.source.fleet_count];
      });

    // E13 replica request count: account / owned_objects reads add none.
    await attempt('E13', 'account + owned_objects direct and majority reads add 0 replica requests', 0,
      async () => {
        const before = replicaHits();
        for (const method of ['account', 'owned_objects']) {
          const t = await routing.resolveRpcTarget(method);
          await routing.rpcForwardLine({ id: `e13-${method}`, method, params: {} }, 2000, 'default', t.endpoint);
          await routing.readFleetRpcMajority(method, {});
        }
        return replicaHits() - before;
      });
  } finally {
    for (const r of routings) r.stopUpstreamRpc();
    for (const s of [r0, r1, ...v]) await s.close();
  }
  console.log(`EDGES total=${total} failed=${failed}`);
  process.exitCode = failed;
}

main().catch((e) => { console.error(e); process.exitCode = 100; });
