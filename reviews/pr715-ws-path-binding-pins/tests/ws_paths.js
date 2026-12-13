'use strict';
// Out-of-tree claim A test for postfiatorg/postfiatl1v2 PR #715: raw WebSocket upgrade paths.
// Usage: node ws_paths.js <tree>/wallet-proxy
// Starts the tree's own proxy-test-fixture (localhost only, fixture RPC on localhost),
// sends exact request targets over a raw TCP socket (no URL normalisation by a client
// library) and compares the HTTP status line with the expected status per path.
// Prints one CASE line per expectation and exits with the number of failed ones.
const net = require('net');
const path = require('path');

const WP = path.resolve(process.argv[2] || '');
const { startProxyFixture } = require(path.join(WP, 'proxy-test-fixture.js'));
const ORIGIN = 'http://localhost:5173'; // default allowed origin used by the tree's own tests

// [id, raw request target, expected status, why]
const PATHS = [
  ['P01', '/', 101, 'allowed path'],
  ['P02', '/rpc', 101, 'allowed path'],
  ['P03', '/ws', 101, 'allowed path'],
  ['P04', '/rpc/', 404, 'trailing slash is not in the set'],
  ['P05', '//rpc', 404, 'double slash'],
  ['P06', '/%2e%2e/rpc', 404, 'encoded dot-dot is compared raw'],
  ['P07', '/./rpc', 404, 'dot segment is compared raw'],
  ['P08', '/RPC', 404, 'comparison is case-sensitive'],
  ['P09', '/rpc?x=1', 101, 'query is ignored by the path check'],
  ['P10', '/rpc#x', 404, 'fragment stays part of the raw target'],
  ['P11', '/other', 404, 'unknown path'],
];

function upgradeRequest(target) {
  return `GET ${target} HTTP/1.1\r\nHost: 127.0.0.1\r\nOrigin: ${ORIGIN}\r\n`
    + 'Upgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Version: 13\r\n'
    + 'Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n\r\n';
}

// Resolve with { status, socket } once the status line has arrived. The socket stays
// open so an accepted (101) connection keeps holding its slot until we close it.
function rawUpgrade(port, target) {
  return new Promise((resolve, reject) => {
    const socket = net.connect(port, '127.0.0.1');
    let buf = '';
    const timer = setTimeout(() => { socket.destroy(); resolve({ status: 'timeout', socket }); }, 5000);
    socket.on('error', err => { clearTimeout(timer); reject(err); });
    socket.on('close', () => { clearTimeout(timer); resolve({ status: statusOf(buf) || 'closed', socket }); });
    socket.on('data', chunk => {
      buf += chunk.toString('latin1');
      const status = statusOf(buf);
      if (status) { clearTimeout(timer); resolve({ status, socket }); }
    });
    socket.on('connect', () => socket.write(upgradeRequest(target)));
  });
}

function statusOf(buf) {
  const m = /^HTTP\/1\.1 (\d{3}) /.exec(buf);
  return m ? Number(m[1]) : null;
}

let failed = 0;
let total = 0;
function expect(id, label, want, got) {
  total += 1;
  const ok = want === got;
  if (!ok) failed += 1;
  console.log(`CASE ${id} ${label} expect=${want} got=${got} -> ${ok ? 'PASS' : 'FAIL'}`);
}

async function main() {
  // 1. Each path alone on a fresh pool large enough that capacity never interferes.
  let fx = await startProxyFixture({ env: { MAX_WS_CONNECTIONS: '64', MAX_WS_CONNECTIONS_PER_IP: '64' } });
  try {
    for (const [id, target, want, why] of PATHS) {
      const { status, socket } = await rawUpgrade(fx.port, target);
      socket.destroy();
      expect(id, `path=${JSON.stringify(target)} (${why})`, want, status);
    }
  } finally { await fx.close(); }

  // 2. Full pool: hold both slots, then an allowed path must get 429 and a bad path 404.
  fx = await startProxyFixture({ env: { MAX_WS_CONNECTIONS: '2', MAX_WS_CONNECTIONS_PER_IP: '2' } });
  const held = [];
  try {
    for (const target of ['/rpc', '/ws']) {
      const r = await rawUpgrade(fx.port, target);
      held.push(r.socket);
      expect(`F0${held.length}`, `fill slot ${held.length}/2 path=${JSON.stringify(target)}`, 101, r.status);
    }
    for (const [id, target, want] of [['F03', '/rpc', 429], ['F04', '/other', 404], ['F05', '/%2e%2e/rpc', 404], ['F06', '/', 429]]) {
      const { status, socket } = await rawUpgrade(fx.port, target);
      socket.destroy();
      expect(id, `pool full path=${JSON.stringify(target)}`, want, status);
    }
  } finally {
    held.forEach(s => s.destroy());
    await fx.close();
  }

  // 3. Control: a bad path does not consume a slot (pool of 1 still admits /rpc afterwards).
  fx = await startProxyFixture({ env: { MAX_WS_CONNECTIONS: '1', MAX_WS_CONNECTIONS_PER_IP: '1' } });
  try {
    for (let i = 0; i < 3; i += 1) {
      const { socket } = await rawUpgrade(fx.port, '/other');
      socket.destroy();
    }
    const r = await rawUpgrade(fx.port, '/rpc');
    r.socket.destroy();
    expect('S01', 'pool of 1 after 3x /other still admits /rpc', 101, r.status);
  } finally { await fx.close(); }

  console.log(`WSPATHS total=${total} failed=${failed}`);
  process.exitCode = Math.min(failed, 100);
}

main().catch(err => { console.error(`ERROR ${err && err.stack || err}`); process.exitCode = 101; });
