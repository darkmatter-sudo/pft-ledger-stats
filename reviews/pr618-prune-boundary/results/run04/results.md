| case | command | file base | file head | redb base | redb head |
|---|---|---|---|---|---|
| C1 boundary 0, never pruned | plan | exit 0, allowed **true**, eligible 0, diff empty | exit 0, allowed **false**, eligible 0, diff empty | exit 0, allowed **true**, eligible 0, diff redb-close-only | exit 0, allowed **false**, eligible 0, diff redb-close-only |
| C1 boundary 0, never pruned | prune | exit 1, diff empty | exit 1, diff empty | exit 1, diff redb-close-only | exit 1, diff redb-close-only |
| C2 above retention (7 > 6) | plan | exit 0, allowed **false**, eligible 6, diff empty | exit 0, allowed **false**, eligible 6, diff empty | exit 0, allowed **false**, eligible 6, diff redb-close-only | exit 0, allowed **false**, eligible 6, diff redb-close-only |
| C2 above retention (7 > 6) | prune | exit 1, diff empty | exit 1, diff empty | exit 1, diff redb-close-only | exit 1, diff redb-close-only |
| C3 valid positive (2) | plan | exit 0, allowed **true**, eligible 2, diff empty | exit 0, allowed **true**, eligible 2, diff empty | exit 0, allowed **true**, eligible 2, diff redb-close-only | exit 0, allowed **true**, eligible 2, diff redb-close-only |
| C3 valid positive (2) | prune | exit 0 | exit 0 | exit 0 | exit 0 |
| C4 equal to checkpoint (2) | plan | exit 0, allowed **true**, eligible 0, diff empty | exit 0, allowed **false**, eligible 0, diff empty | exit 0, allowed **true**, eligible 0, diff redb-close-only | exit 0, allowed **false**, eligible 0, diff redb-close-only |
| C4 equal to checkpoint (2) | prune | exit 1, diff empty | exit 1, diff empty | exit 1, diff redb-close-only | exit 1, diff redb-close-only |
| C5 below checkpoint (1) | plan | exit 0, allowed **true**, eligible 0, diff empty | exit 0, allowed **false**, eligible 0, diff empty | exit 0, allowed **true**, eligible 0, diff redb-close-only | exit 0, allowed **false**, eligible 0, diff redb-close-only |
| C5 below checkpoint (1) | prune | exit 1, diff empty | exit 1, diff empty | exit 1, diff redb-close-only | exit 1, diff redb-close-only |
| C6 checkpoint + 1 (3) | plan | exit 0, allowed **true**, eligible 1, diff empty | exit 0, allowed **true**, eligible 1, diff empty | exit 0, allowed **true**, eligible 1, diff redb-close-only | exit 0, allowed **true**, eligible 1, diff redb-close-only |

Refusal reasons (plan) and errors (prune) per label; one line when both backends agree:

- C1 history-prune-plan base: reasons `[]` error `-`
- C1 history-prune-plan head: reasons `["prune height 0 removes no block: local history already starts after height 0"]` error `-`
- C1 history-prune base: reasons `-` error `error: history-prune failed: checkpoint boundary block is missing from local history`
- C1 history-prune head: reasons `-` error `error: history-prune failed: history prune refused: prune height 0 removes no block: local history already starts after height 0`
- C2 history-prune-plan base: reasons `["requested prune height 7 exceeds computed safe boundary 6"]` error `-`
- C2 history-prune-plan head: reasons `["requested prune height 7 exceeds computed safe boundary 6"]` error `-`
- C2 history-prune base: reasons `-` error `error: history-prune failed: history prune refused: requested prune height 7 exceeds computed safe boundary 6`
- C2 history-prune head: reasons `-` error `error: history-prune failed: history prune refused: requested prune height 7 exceeds computed safe boundary 6`
- C3 history-prune-plan base: reasons `[]` error `-`
- C3 history-prune-plan head: reasons `[]` error `-`
- C3 history-prune base: reasons `-` error `-`
- C3 history-prune head: reasons `-` error `-`
- C4 history-prune-plan base: reasons `[]` error `-`
- C4 history-prune-plan head: reasons `["prune height 2 removes no block: local history already starts after height 2"]` error `-`
- C4 history-prune base: reasons `-` error `error: history-prune failed: history prune would not remove any blocks`
- C4 history-prune head: reasons `-` error `error: history-prune failed: history prune refused: prune height 2 removes no block: local history already starts after height 2`
- C5 history-prune-plan base: reasons `[]` error `-`
- C5 history-prune-plan head: reasons `["prune height 1 removes no block: local history already starts after height 2"]` error `-`
- C5 history-prune base: reasons `-` error `error: history-prune failed: history prune boundary is older than the existing checkpoint`
- C5 history-prune head: reasons `-` error `error: history-prune failed: history prune refused: prune height 1 removes no block: local history already starts after height 2`
- C6 history-prune-plan base: reasons `[]` error `-`
- C6 history-prune-plan head: reasons `[]` error `-`

CHECK ok   C1 history-prune-plan file base
CHECK ok   C1 history-prune-plan file head
CHECK ok   C1 history-prune-plan redb base
CHECK ok   C1 history-prune-plan redb head
CHECK ok   C1 history-prune file base
CHECK ok   C1 history-prune file head
CHECK ok   C1 history-prune redb base
CHECK ok   C1 history-prune redb head
CHECK ok   C2 history-prune-plan file base
CHECK ok   C2 history-prune-plan file head
CHECK ok   C2 history-prune-plan redb base
CHECK ok   C2 history-prune-plan redb head
CHECK ok   C2 history-prune file base
CHECK ok   C2 history-prune file head
CHECK ok   C2 history-prune redb base
CHECK ok   C2 history-prune redb head
CHECK ok   C3 history-prune-plan file base
CHECK ok   C3 history-prune-plan file head
CHECK ok   C3 history-prune-plan redb base
CHECK ok   C3 history-prune-plan redb head
CHECK ok   C3 history-prune file base
CHECK ok   C3 history-prune file head
CHECK ok   C3 history-prune redb base
CHECK ok   C3 history-prune redb head
CHECK ok   C4 history-prune-plan file base
CHECK ok   C4 history-prune-plan file head
CHECK ok   C4 history-prune-plan redb base
CHECK ok   C4 history-prune-plan redb head
CHECK ok   C4 history-prune file base
CHECK ok   C4 history-prune file head
CHECK ok   C4 history-prune redb base
CHECK ok   C4 history-prune redb head
CHECK ok   C5 history-prune-plan file base
CHECK ok   C5 history-prune-plan file head
CHECK ok   C5 history-prune-plan redb base
CHECK ok   C5 history-prune-plan redb head
CHECK ok   C5 history-prune file base
CHECK ok   C5 history-prune file head
CHECK ok   C5 history-prune redb base
CHECK ok   C5 history-prune redb head
CHECK ok   C6 history-prune-plan file base
CHECK ok   C6 history-prune-plan file head
CHECK ok   C6 history-prune-plan redb base
CHECK ok   C6 history-prune-plan redb head
UNEXPECTED 0
