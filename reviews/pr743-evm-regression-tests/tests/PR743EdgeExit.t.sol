// SPDX-License-Identifier: MIT OR Apache-2.0
pragma solidity ^0.8.24;

// Throwaway edge tests for the PR #743 review; not part of the PR.
// KILLS M07 testEdgeFailedBatchKeepsNonceForAnotherBatch
// KILLS M05 testEdgeLongRevertDataPreserved
// KILLS M21 testEdgeDeadlineIsInclusive

import {ExitExecutorV1} from "../src/ExitExecutorV1.sol";
import {ExitExecutorV1Test, MockVenue, MockWETH} from "./ExitExecutorV1.t.sol";

contract LongReverter {
    function boom() external pure {
        revert("venue paused for maintenance: retry after the next settlement window closes");
    }
}

contract PR743EdgeExit is ExitExecutorV1Test {
    // A failed batch leaves the nonce unused, so the owner can sign a different batch for it;
    // the failed batch's signature is then dead (BadNonce).
    function testEdgeFailedBatchKeepsNonceForAnotherBatch() public {
        uint256 deadline = block.timestamp + 1 hours;
        ExitExecutorV1.Call[] memory failing = _lighterBatch(1 ether);
        bytes memory failingSig = _sign(PK, failing, 0, deadline);
        venue.setUnavailable(true);
        vm.prank(relayer);
        (bool ok,) = eoa.call(abi.encodeCall(ExitExecutorV1.execute, (failing, 0, deadline, failingSig)));
        require(!ok, "unavailable venue batch succeeded");
        require(_exec(eoa).nonce() == 0, "failed batch consumed the nonce");

        ExitExecutorV1.Call[] memory other = new ExitExecutorV1.Call[](1);
        other[0] =
            ExitExecutorV1.Call({to: address(weth), value: 0, data: abi.encodeCall(MockWETH.withdraw, (2 ether))});
        bytes memory otherSig = _sign(PK, other, 0, deadline);
        vm.prank(relayer);
        _exec(eoa).execute(other, 0, deadline, otherSig);
        require(_exec(eoa).nonce() == 1, "nonce did not advance exactly once");
        require(weth.balanceOf(eoa) == 8 ether, "other batch did not unwrap");

        venue.setUnavailable(false);
        vm.expectRevert(abi.encodeWithSelector(ExitExecutorV1.BadNonce.selector, 1, 0));
        vm.prank(relayer);
        _exec(eoa).execute(failing, 0, deadline, failingSig);
    }

    // CallFailed must carry the callee's whole revert data, not only a 36-byte custom error.
    function testEdgeLongRevertDataPreserved() public {
        LongReverter r = new LongReverter();
        ExitExecutorV1.Call[] memory calls = new ExitExecutorV1.Call[](1);
        calls[0] = ExitExecutorV1.Call({to: address(r), value: 0, data: abi.encodeCall(LongReverter.boom, ())});
        uint256 deadline = block.timestamp + 1 hours;
        bytes memory sig = _sign(PK, calls, 0, deadline);
        bytes memory inner = abi.encodeWithSignature(
            "Error(string)", "venue paused for maintenance: retry after the next settlement window closes"
        );
        require(inner.length > 36, "inner revert data is not long");
        vm.expectRevert(abi.encodeWithSelector(ExitExecutorV1.CallFailed.selector, 0, address(r), inner));
        vm.prank(relayer);
        _exec(eoa).execute(calls, 0, deadline, sig);
    }

    // The deadline second itself is still valid; only deadline + 1 is Expired.
    function testEdgeDeadlineIsInclusive() public {
        uint256 deadline = block.timestamp + 1 hours;
        ExitExecutorV1.Call[] memory calls = _lighterBatch(1 ether);
        bytes memory sig = _sign(PK, calls, 0, deadline);
        vm.warp(deadline);
        vm.prank(relayer);
        _exec(eoa).execute(calls, 0, deadline, sig);
        require(venue.credited(eoa) == 1 ether, "batch at the deadline second did not run");
    }
}
