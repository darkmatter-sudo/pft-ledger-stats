import Lean.Data.Json
import FeeScheduleV1.Schedule

/-! Read the shared JSONL inputs on stdin and print the Lean model's numbers (unbounded `Nat`). -/

open Lean FeeScheduleV1

def family : String → Except String TxFamily
  | "TransparentTransfer" => .ok .transparentTransfer
  | "FastPayCert" => .ok .fastPayCert
  | "FastPayUnwrap" => .ok .fastPayUnwrap
  | "FastPayDeposit" => .ok .fastPayDeposit
  | "FastLaneCertificate" => .ok .fastLaneCertificate
  | "FastSwapSettlement" => .ok .fastSwapSettlement
  | "Sp1Groth16Asset" => .ok .sp1Groth16Asset
  | "NavCoinMint" => .ok .navCoinMint
  | "OrchardNative" => .ok .orchardNative
  | "AssetOrchardSwap" => .ok .assetOrchardSwap
  | "AssetOrchardPrivateEgress" => .ok .assetOrchardPrivateEgress
  | "AssetOrchardPrivatePrimary" => .ok .assetOrchardPrivatePrimary
  | "PqBiniusShielded" => .ok .pqBiniusShielded
  | "NftMint" => .ok .nftMint
  | "NftOfferAccept" => .ok .nftOfferAccept
  | "GovernanceQuorumBatch" => .ok .governanceQuorumBatch
  | "GovernanceRelayedBatch" => .ok .governanceRelayedBatch
  | s => .error s!"unknown family {s}"

def scheme : String → Except String SigScheme
  | "MlDsa65" => .ok .mlDsa65
  | "MlDsa87" => .ok .mlDsa87
  | "SlhDsaRoot" => .ok .slhDsaRoot
  | "SlhDsaRootWithEveryday" => .ok .slhDsaRootWithEveryday
  | s => .error s!"unknown scheme {s}"

def metrics (j : Json) : Except String TxMetrics := do
  let n (k : String) : Except String Nat := j.getObjValAs? Nat k
  let b (k : String) : Except String Bool := j.getObjValAs? Bool k
  return { family := ← family (← j.getObjValAs? String "family")
           sigScheme := ← scheme (← j.getObjValAs? String "sig_scheme")
           payloadBytes := ← n "payload_bytes", createsNewAccount := ← b "creates_new_account"
           creationReserve := ← n "creation_reserve", quorumVotes := ← n "quorum_votes"
           inputCount := ← n "input_count", outputCount := ← n "output_count", proofCount := ← n "proof_count"
           orchardActionCount := ← n "orchard_action_count", governanceWork := ← n "governance_work"
           amendmentCount := ← n "amendment_count", fastPayPruningActive := ← b "fastpay_pruning_active"
           pqMultiplierBps := ← n "pq_multiplier_bps" }

partial def loop (stdin : IO.FS.Stream) (stdout : IO.FS.Stream) : IO Unit := do
  let line ← stdin.getLine
  if line.isEmpty then return
  let j ← IO.ofExcept (Json.parse line.trimRight)
  let m ← IO.ofExcept (metrics j)
  let row := Json.mkObj [("id", j.getObjValD "id"),
    ("minimumFee", toJson (minimumFee v1Params m)),
    ("txProofUnits", toJson (txProofUnits v1Params m)),
    ("canonicalStateBytes", toJson (canonicalStateBytes m))]
  stdout.putStrLn row.compress
  loop stdin stdout

def main : IO Unit := do
  loop (← IO.getStdin) (← IO.getStdout)
