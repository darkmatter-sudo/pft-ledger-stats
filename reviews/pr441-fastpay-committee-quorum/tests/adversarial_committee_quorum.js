'use strict';
// Out-of-tree adversarial checks for postfiatl1v2 PR #441 (issue #381):
// the wallet proxy must take the FastPay certificate quorum and membership
// from the governed committee, not from its own RPC_FLEET list.
//
// Usage: node adversarial_committee_quorum.js <wallet-proxy dir>
// Runs offline: every validator is a local TCP stub on 127.0.0.1.
// Prints one "CASE <id> ... -> PASS|FAIL" line per case and exits with the
// number of FAIL lines (0 = all expectations met).

const assert = require('assert');
const fs = require('fs');
const net = require('net');
const os = require('os');
const path = require('path');

const WP = path.resolve(process.argv[2] || '');
if (!fs.existsSync(path.join(WP, 'server.js')) || !fs.existsSync(path.join(WP, 'rpc-routing.js'))) {
  console.error(`usage: node ${path.basename(__filename)} <wallet-proxy dir> (no server.js/rpc-routing.js in ${WP})`);
  process.exit(2);
}

function loadFreshProxy(env) {
  const saved = {};
  for (const [key, value] of Object.entries(env)) {
    saved[key] = process.env[key];
    process.env[key] = String(value);
  }
  for (const id of Object.keys(require.cache)) {
    if (id.startsWith(WP + path.sep) && !id.includes(`${path.sep}node_modules${path.sep}`)) {
      delete require.cache[id];
    }
  }
  const proxy = require(path.join(WP, 'server.js'));
  return {
    proxy,
    restore() {
      proxy.closeUpstreamRpcConnections();
      for (const [key, value] of Object.entries(saved)) {
        if (value === undefined) delete process.env[key];
        else process.env[key] = value;
      }
    },
  };
}

function committeeReport(epoch, memberIds) {
  return {
    schema: 'postfiat-fastpay-recovery-committee-v1',
    active: true,
    committee: {
      committee_epoch: epoch,
      registry_root: `root-epoch-${epoch}-${memberIds.join('.')}`,
      quorum: Math.floor((memberIds.length * 2) / 3) + 1,
      validators: memberIds.map((validatorId) => ({ validator_id: validatorId })),
    },
  };
}

// Answers status (all on one tip), owned_apply (applied) and, per `committeeFor`,
// fastpay_recovery_committee / owned_recovery_capabilities.
async function startStubFleet(ids, committeeFor) {
  const servers = [];
  const fleet = [];
  const applied = [];
  for (const validatorId of ids) {
    const server = net.createServer((socket) => {
      let buffer = '';
      socket.on('data', (chunk) => {
        buffer += chunk.toString('utf8');
        let nl;
        while ((nl = buffer.indexOf('\n')) >= 0) {
          const request = JSON.parse(buffer.slice(0, nl));
          buffer = buffer.slice(nl + 1);
          let reply;
          let delayMs = 0;
          if (request.method === 'status') {
            reply = { ok: true, result: { block_height: 100, block_tip_hash: 'tip', state_root: 'root', validator_id: validatorId, validator_count: ids.length } };
          } else if (request.method === 'owned_apply') {
            applied.push(validatorId);
            reply = { ok: true, result: { schema: 'postfiat-owned-apply-report-v1', summary: `applied on ${validatorId}`, created_objects: [] } };
          } else if (request.method === 'fastpay_recovery_committee' || request.method === 'owned_recovery_capabilities') {
            const answer = committeeFor(validatorId, request.method);
            delayMs = answer.delayMs || 0;
            reply = answer.ok === false ? { ok: false, error: answer.error } : { ok: true, result: answer.result };
          } else {
            reply = { ok: false, error: { code: 'unknown_method', message: request.method } };
          }
          const write = () => socket.write(`${JSON.stringify({
            version: 'postfiat-local-rpc-v1', id: request.id, ok: reply.ok,
            result: reply.ok ? reply.result : null, error: reply.ok ? null : reply.error, events: [],
          })}\n`);
          if (delayMs > 0) setTimeout(write, delayMs); else write();
        }
      });
    });
    await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
    servers.push(server);
    fleet.push({ validatorId, host: '127.0.0.1', port: server.address().port });
  }
  return {
    fleet,
    applied,
    fleetEnv: fleet.map((e) => `${e.validatorId}=${e.host}:${e.port}`).join(','),
    close: () => Promise.all(servers.map((s) => new Promise((resolve) => s.close(resolve)))),
  };
}

function certificate(voterIds, committeeEpoch) {
  return JSON.stringify({
    order: {
      ...(committeeEpoch != null ? { recovery: { lock_id: 'lock-adv', committee_epoch: committeeEpoch } } : {}),
      inputs: [{ id: 'lock-adv', version: 1 }],
      outputs: [{ owner_pubkey_hex: 'recipient', value: 1, asset: 'PFT' }],
      fee: 0, nonce: 1, memos: [],
    },
    owner_pubkey_hex: 'owner',
    owner_signature_hex: 'signature',
    votes: voterIds.map((id, i) => ({ validator_id: id, signature_hex: `sig-${id}-${i}` })),
  });
}

// Returns 'accepted' when the proxy reports a final certificate, else 'rejected: <reason>'.
async function submitCertificate(fleetIds, committeeFor, voterIds, committeeEpoch = 1) {
  const tempDir = fs.mkdtempSync(path.join(os.tmpdir(), 'pr441-adv-'));
  const stub = await startStubFleet(fleetIds, committeeFor);
  const loaded = loadFreshProxy({
    RPC_FLEET: stub.fleetEnv,
    ENABLE_UPSTREAM_KEEPALIVE: 'false',
    FASTPAY_CERTIFICATE_FINALITY_ENABLED: 'true',
    FASTPAY_CERTIFICATE_OUTBOX_PATH: path.join(tempDir, 'outbox.json'),
    FASTPAY_ROUTE_TIMEOUT_MS: '300',
    FASTPAY_ROUTE_RETRY_MS: '20',
  });
  try {
    const response = await loaded.proxy.broadcastFastpayMutation({
      version: 'postfiat-local-rpc-v1',
      id: 'pr441-adversarial',
      method: 'owned_apply',
      params: { cert_json: certificate(voterIds, committeeEpoch) },
    });
    if (response && response.ok === true && response.result && response.result.certificate_final === true) {
      return `accepted (quorum ${response.result.certificate_quorum}, votes ${response.result.certificate_vote_count})`;
    }
    return `rejected: ${JSON.stringify(response && response.error ? response.error.message || response.error : response).slice(0, 140)}`;
  } catch (error) {
    return `rejected: ${String(error && error.message ? error.message : error).slice(0, 140)}`;
  } finally {
    await new Promise((resolve) => setTimeout(resolve, 50));
    loaded.restore();
    await stub.close();
    fs.rmSync(tempDir, { recursive: true, force: true });
  }
}

const ids = (prefix, n, from = 0) => Array.from({ length: n }, (_, i) => `${prefix}-${from + i}`);
const fixedCommittee = (members, epoch = 1) => () => ({ result: committeeReport(epoch, members) });

const CASES = [
  {
    id: 'A1-fleet6-committee4-3votes',
    what: 'fleet of 6, committee of 4 (quorum 3), 3 committee votes',
    expect: 'accepted',
    run: () => submitCertificate(ids('validator', 6), fixedCommittee(ids('validator', 4)), ids('validator', 3)),
  },
  {
    id: 'A2-fleet3-committee6-3votes',
    what: 'fleet of 3, committee of 6 (quorum 5), 3 committee votes (below committee quorum)',
    expect: 'rejected',
    run: () => submitCertificate(ids('validator', 3), fixedCommittee(ids('validator', 6)), ids('validator', 3)),
  },
  {
    id: 'A3-noncommittee-votes',
    what: 'fleet v0,v1,x4,x5; committee v0..v3 (quorum 3); votes v0,x4,x5 (2 of 3 from non-members)',
    expect: 'rejected',
    run: () => submitCertificate(['validator-0', 'validator-1', 'validator-4', 'validator-5'],
      fixedCommittee(ids('validator', 4)), ['validator-0', 'validator-4', 'validator-5']),
  },
  {
    id: 'A3b-noncommittee-votes-at-vote-filter',
    what: 'fleet of 7, committee v0..v4 (quorum 4, all converged); votes v0,v1,v2,v5,v6 (2 non-members)',
    expect: 'rejected',
    run: () => submitCertificate(ids('validator', 7), fixedCommittee(ids('validator', 5)),
      ['validator-0', 'validator-1', 'validator-2', 'validator-5', 'validator-6']),
  },
  {
    id: 'A4-duplicate-votes',
    what: 'fleet = committee of 4 (quorum 3); votes v0,v0,v0,v1 (2 distinct)',
    expect: 'rejected',
    run: () => submitCertificate(ids('validator', 4), fixedCommittee(ids('validator', 4)),
      ['validator-0', 'validator-0', 'validator-0', 'validator-1']),
  },
  {
    id: 'A5a-committee-failed-everywhere',
    what: 'every endpoint answers fastpay_recovery_committee_failed; 4/4 votes',
    expect: 'rejected',
    run: () => submitCertificate(ids('validator', 4),
      () => ({ ok: false, error: { code: 'fastpay_recovery_committee_failed', message: 'registry read failed' } }),
      ids('validator', 4)),
  },
  {
    id: 'A5b-committee-split-2-2',
    what: 'committee answers split 2/2 between two member sets; no strict majority; 4/4 votes',
    expect: 'rejected',
    run: () => submitCertificate(ids('validator', 4),
      (validatorId, method) => (method === 'owned_recovery_capabilities'
        ? { ok: false, error: { code: 'owned_recovery_capabilities_failed', message: 'down' } }
        : { result: committeeReport(1, ['validator-0', 'validator-1'].includes(validatorId)
          ? ids('validator', 4) : ['validator-0', 'validator-1', 'validator-2', 'other-9']) }),
      ids('validator', 4)),
  },
  {
    id: 'A5c-minority-unsupported-no-fallback',
    what: '1/4 endpoints say unknown_method, 3/4 committee_failed: must not fall back to the fleet; 4/4 votes, no epoch',
    expect: 'rejected',
    run: () => submitCertificate(ids('validator', 4),
      (validatorId) => (validatorId === 'validator-0'
        ? { ok: false, error: { code: 'unknown_method', message: 'unknown rpc method' } }
        : { ok: false, error: { code: 'fastpay_recovery_committee_failed', message: 'registry read failed' } }),
      ids('validator', 4), null),
  },
  {
    id: 'C1-control-fleet-equals-committee',
    what: 'control: fleet = committee of 4 (quorum 3), 3 distinct member votes',
    expect: 'accepted',
    run: () => submitCertificate(ids('validator', 4), fixedCommittee(ids('validator', 4)), ids('validator', 3)),
  },
  {
    id: 'C2-control-below-quorum',
    what: 'control: fleet = committee of 4 (quorum 3), 2 distinct member votes',
    expect: 'rejected',
    run: () => submitCertificate(ids('validator', 4), fixedCommittee(ids('validator', 4)), ids('validator', 2)),
  },
];

// A6: a stale in-flight committee answer must not overwrite a newer one.
// Order: slow epoch-1 query starts -> cache cleared (rotation) -> fast epoch-2
// query completes and is cached -> slow epoch-1 query completes -> a third
// lookup (cache only, no refresh) must still see epoch 2.
async function staleCacheCase() {
  const fleetIds = ids('validator', 4);
  let epoch = 1;
  let delayMs = 150;
  let queries = 0;
  const stub = await startStubFleet(fleetIds, (_id, method) => {
    if (method !== 'fastpay_recovery_committee') return { ok: false, error: { code: 'down', message: 'down' } };
    queries += 1;
    return { delayMs, result: committeeReport(epoch, fleetIds) };
  });
  const loaded = loadFreshProxy({ RPC_FLEET: stub.fleetEnv, ENABLE_UPSTREAM_KEEPALIVE: 'false', FASTPAY_COMMITTEE_CACHE_MS: '60000' });
  try {
    const { resolveFastpayCommittee, clearFastpayCommitteeCache } = loaded.proxy;
    if (typeof resolveFastpayCommittee !== 'function' || typeof clearFastpayCommitteeCache !== 'function') {
      return 'no committee resolver/cache exported (proxy has no governed-committee lookup)';
    }
    const slowOld = resolveFastpayCommittee(stub.fleet);
    await new Promise((resolve) => setTimeout(resolve, 20));
    epoch = 2;
    delayMs = 0;
    clearFastpayCommitteeCache();
    const fresh = await resolveFastpayCommittee(stub.fleet);
    const old = await slowOld;
    const queriesBefore = queries;
    const after = await resolveFastpayCommittee(stub.fleet);
    assert.strictEqual(old.committee_epoch, 1, 'slow query answers epoch 1');
    assert.strictEqual(fresh.committee_epoch, 2, 'post-clear query answers epoch 2');
    return `fresh=${fresh.committee_epoch} late_old=${old.committee_epoch} cached_after=${after.committee_epoch} requeried=${queries - queriesBefore}`;
  } finally {
    loaded.restore();
    await stub.close();
  }
}

async function main() {
  let failures = 0;
  for (const c of CASES) {
    const got = await c.run();
    const ok = got.startsWith(c.expect);
    if (!ok) failures += 1;
    console.log(`CASE ${c.id} expect=${c.expect} got=${got} -> ${ok ? 'PASS' : 'FAIL'}`);
    console.log(`     ${c.what}`);
  }
  let got;
  try {
    got = await staleCacheCase();
  } catch (error) {
    got = `error: ${error.message}`;
  }
  const ok = /cached_after=2 requeried=0$/.test(got);
  if (!ok) failures += 1;
  console.log(`CASE A6-stale-inflight-after-rotation expect=cached_after=2 requeried=0 got=${got} -> ${ok ? 'PASS' : 'FAIL'}`);
  console.log(`ADVERSARIAL total=${CASES.length + 1} failed=${failures}`);
  process.exit(Math.min(failures, 100));
}

main().catch((error) => {
  console.error(error);
  process.exit(101);
});
