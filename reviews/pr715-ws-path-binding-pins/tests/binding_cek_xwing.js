'use strict';
// Out-of-tree claim B/C/D tests (JavaScript side) for postfiatorg/postfiatl1v2 PR #715.
// Usage: node binding_cek_xwing.js <tree>/wallet-proxy
// Uses the tree's own message-protocol.js with real ML-DSA-65 / X-Wing keys generated
// in-process (throwaway, never written anywhere). No network, no server.
// Every binding case uses its own bindingPins Map. The parent API has no such option and
// ignores it, so pin-dependent cases are expected RED there.
// Prints one CASE line per expectation and exits with the number of failed ones.
const assert = require('assert');
const crypto = require('crypto');
const path = require('path');

const mp = require(path.join(path.resolve(process.argv[2] || ''), 'message-protocol.js'));

let failed = 0;
let total = 0;
// want: 'accept' or a RegExp the rejection message must match.
async function expect(id, label, want, fn) {
  total += 1;
  let got;
  try {
    await fn();
    got = 'accept';
  } catch (err) {
    got = `reject: ${String(err && err.message || err).replace(/\s+/g, ' ').slice(0, 90)}`;
  }
  const ok = want === 'accept' ? got === 'accept' : (got !== 'accept' && want.test(got));
  if (!ok) failed += 1;
  console.log(`CASE ${id} ${label} expect=${want === 'accept' ? 'accept' : `reject ${want}`} got=${got} -> ${ok ? 'PASS' : 'FAIL'}`);
}

const snapshot = pins => JSON.stringify([...pins].sort());

async function main() {
  const { mlDsa65 } = await mp.loadPqModules();
  const alice = mlDsa65.keygen(crypto.randomBytes(32));
  const carol = mlDsa65.keygen(crypto.randomBytes(32));
  const k1 = await mp.generateRotatableXWingKeypair();
  const k2 = await mp.generateRotatableXWingKeypair();
  const sign = (overrides = {}, who = alice) => mp.signMessageKeyBinding({
    chain_id: 'chain-a',
    account: mp.deriveAccountAddress(who.publicKey),
    account_pubkey: who.publicKey,
    account_secret_key: who.secretKey,
    created_at_unix_ms: 1000,
    key_epoch: 0,
    xwing_public_key: k1.publicKey,
    ...overrides,
  });
  const verify = (b, pins) => mp.verifyMessageKeyBinding(b, { bindingPins: pins });
  const badSig = b => ({ ...b, signature: Buffer.from(b.signature).map((x, i) => (i === 0 ? x ^ 1 : x)) });

  const e0 = await sign();
  const e0key2 = await sign({ xwing_public_key: k2.publicKey });
  const e0time = await sign({ created_at_unix_ms: 1001 });
  const e1 = await sign({ key_epoch: 1, xwing_public_key: k2.publicKey });
  const e5 = await sign({ key_epoch: 5, xwing_public_key: k2.publicKey });

  // Control: unchanged input on a fresh store.
  await expect('CTRL1', 'control: valid epoch-0 binding, fresh pin store', 'accept', () => verify(e0.bytes, new Map()));

  // A: identical replay.
  {
    const pins = new Map();
    await verify(e0.bytes, pins);
    await expect('A1', 'identical replay (wire bytes)', 'accept', () => verify(e0.bytes, pins));
    await expect('A2', 'identical replay (decoded object)', 'accept', () => verify(e0.binding, pins));
  }
  // B: same-epoch conflicting bindings; the pin must not be replaced.
  {
    const pins = new Map();
    await verify(e0.bytes, pins);
    await expect('B1', 'same epoch, different X-Wing key', /key_epoch conflict/, () => verify(e0key2.bytes, pins));
    await expect('B2', 'same epoch, changed signed created_at', /key_epoch conflict/, () => verify(e0time.binding, pins));
    await expect('B3', 'original still accepted after both conflicts', 'accept', () => verify(e0.bytes, pins));
  }
  // C: lower epoch after a higher one (rollback); forward rotation is the control.
  {
    const pins = new Map();
    await verify(e0.bytes, pins);
    await expect('C0', 'forward rotation epoch 0 -> 1', 'accept', () => verify(e1.bytes, pins));
    await expect('C1', 'rollback epoch 1 -> 0', /rollback/, () => verify(e0.bytes, pins));
  }
  // D: a failed signature leaves the pin unchanged, then valid input behaves as before.
  {
    const pins = new Map();
    await expect('D1', 'bad signature on empty store', /signature invalid/, () => verify(badSig(e0key2.binding), pins));
    await expect('D2', 'store still empty after D1', 'accept', () => assert.strictEqual(pins.size, 0));
    await verify(e0.bytes, pins);
    const before = snapshot(pins);
    await expect('D3', 'bad signature at higher epoch 5', /signature invalid/, () => verify(badSig(e5.binding), pins));
    await expect('D4', 'bad signature same-epoch conflict', /signature invalid/, () => verify(badSig(e0key2.binding), pins));
    await expect('D5', 'pin store byte-identical after D3/D4', 'accept', () => assert.strictEqual(snapshot(pins), before));
    await expect('D6', 'valid epoch-0 replay after failed signatures', 'accept', () => verify(e0.bytes, pins));
    await expect('D7', 'valid epoch-0 conflict still rejected after failures', /key_epoch conflict/, () => verify(e0key2.bytes, pins));
  }
  // E: independent chains and accounts do not share a pin.
  {
    const pins = new Map();
    await verify(e1.bytes, pins);
    await expect('E1', 'same account, other chain, epoch 0', 'accept', async () => verify((await sign({ chain_id: 'chain-b' })).bytes, pins));
    await expect('E2', 'other account, same chain, epoch 0', 'accept', async () => verify((await sign({}, carol)).bytes, pins));
    await expect('E3', 'first account still pinned at epoch 1', /rollback/, () => verify(e0.bytes, pins));
  }
  // F: a persisted pin store restored from JSON keeps enforcing.
  {
    const pins = new Map();
    await verify(e1.bytes, pins);
    const restored = new Map(JSON.parse(JSON.stringify([...pins])));
    await expect('F0', 'persisted store is non-empty', 'accept', () => assert.ok(restored.size >= 1));
    await expect('F1', 'restored: identical replay', 'accept', () => verify(e1.bytes, restored));
    await expect('F2', 'restored: same-epoch conflict', /key_epoch conflict/,
      async () => verify((await sign({ key_epoch: 1, xwing_public_key: k1.publicKey })).bytes, restored));
    await expect('F3', 'restored: rollback to epoch 0', /rollback/, () => verify(e0.bytes, restored));
  }

  // Claim D: X-Wing public-key width, with key_id recomputed and a VALID signature,
  // so only a width check can refuse the off-by-one keys.
  for (const [id, delta, want] of [['X1', -1, /1216 bytes/], ['X2', +1, /1216 bytes/], ['X0', 0, 'accept']]) {
    const key = delta < 0 ? k1.publicKey.subarray(0, 1216 + delta)
      : Buffer.concat([Buffer.from(k1.publicKey), Buffer.alloc(delta)]);
    const obj = { ...e0.binding, chain_id: `width-${id}`, xwing_public_key: Buffer.from(key), key_id: mp.computeRecipientKeyId(Buffer.from(key)) };
    obj.signature = Buffer.from(mlDsa65.sign(mp.computeKeyBindingPreimage(obj), alice.secretKey));
    await expect(id, `X-Wing key ${key.length} bytes (validly signed)`, want, () => verify(obj, new Map()));
  }

  // Claim C: CEK commitment on PRIVATE and SEALED readers.
  const bob = k1;
  const header = {
    protocol_version: 1,
    chain_id: 'postfiat-devnet-2',
    sender_account: mp.deriveAccountAddress(alice.publicKey),
    created_at_unix_ms: 1764201600000,
    kind: mp.ContentKind.CHAT,
    cipher_suite: mp.CipherSuite.XWING_XCHACHA20_POLY1305,
    body_encoding: mp.BodyEncoding.PROTOBUF,
    schema_id: mp.SCHEMA_ID.TEXT_V1,
    schema_name: 'pf.msg.text.v1',
  };
  const keys = { recipientKeyId: bob.keyId, recipientXWingSecretKey: bob.secretKey };
  // Re-sign an envelope after replacing its commitment (the sender is the signer, so the
  // signature stays valid and only the commitment check can refuse it).
  const withCommitment = (sealed, commitment) => {
    const enc = mp.decodeXWingEncryptionHeader(sealed.envelope.encryption_header_bytes);
    const encBytes = mp.encodeXWingEncryptionHeader({ ...enc, cek_commitment: commitment });
    const pre = mp.envelopeSigningPreimage(1, sealed.envelope.header_bytes, encBytes, sealed.envelope.body_bytes);
    return mp.encodeEnvelope({
      ...sealed.envelope,
      encryption_header_bytes: encBytes,
      signature: Buffer.from(mlDsa65.sign(pre, alice.secretKey)),
    });
  };
  for (const [vis, tag] of [[mp.Visibility.PRIVATE, 'PRIVATE'], [mp.Visibility.SEALED, 'SEALED']]) {
    const seal = emit => mp.sealEnvelope({
      header: { ...header, visibility: vis },
      bodyPlaintext: Buffer.from(`cek-${tag}`),
      senderPubkey: alice.publicKey,
      senderSecretKey: alice.secretKey,
      recipients: [{ xwingPublicKey: bob.publicKey, account: 'bob' }],
      emitCekCommitment: emit,
    });
    const good = await seal(true);
    const legacy = await seal(false);
    const goodCommit = mp.decodeXWingEncryptionHeader(good.envelope.encryption_header_bytes).cek_commitment;
    const flipped = Buffer.from(goodCommit).map((x, i) => (i === 31 ? x ^ 1 : x));
    const opens = (env, opts) => async () => {
      const r = await mp.openEnvelope(env, { ...keys, ...opts });
      assert.strictEqual(r.plaintextBody.toString(), `cek-${tag}`);
    };
    await expect(`K${tag[0]}0`, `${tag} control: commitment present, default options`, 'accept', opens(good.envelopeBytes, {}));
    await expect(`K${tag[0]}1`, `${tag} no commitment, default options`, /cek_commitment missing/, opens(legacy.envelopeBytes, {}));
    await expect(`K${tag[0]}2`, `${tag} no commitment, requireCekCommitment=true`, /cek_commitment missing/, opens(legacy.envelopeBytes, { requireCekCommitment: true }));
    await expect(`K${tag[0]}3`, `${tag} no commitment, legacy requireCekCommitment=false`, 'accept', opens(legacy.envelopeBytes, { requireCekCommitment: false }));
    await expect(`K${tag[0]}4`, `${tag} wrong 32-byte commitment, default`, /cek_commitment mismatch/, opens(withCommitment(good, flipped), {}));
    await expect(`K${tag[0]}5`, `${tag} wrong 32-byte commitment, legacy mode`, /cek_commitment mismatch/, opens(withCommitment(good, flipped), { requireCekCommitment: false }));
    await expect(`K${tag[0]}6`, `${tag} 31-byte commitment, legacy mode`, /cek_commitment mismatch/, opens(withCommitment(good, goodCommit.subarray(0, 31)), { requireCekCommitment: false }));
    await expect(`K${tag[0]}7`, `${tag} 33-byte commitment, legacy mode`, /cek_commitment mismatch/, opens(withCommitment(good, Buffer.concat([Buffer.from(goodCommit), Buffer.alloc(1)])), { requireCekCommitment: false }));
  }

  console.log(`JSBINDING total=${total} failed=${failed}`);
  process.exitCode = Math.min(failed, 100);
}

main().catch(err => { console.error(`ERROR ${err && err.stack || err}`); process.exitCode = 101; });
