// SPDX-License-Identifier: MIT OR Apache-2.0
pragma solidity ^0.8.24;

// Throwaway edge tests for the PR #743 review; not part of the PR.
// KILLS M17 testEdgeFeeOnTransferRejected

import {ArcUsdcPullProbe} from "../src/ArcUsdcPullProbe.sol";

/// Six-decimal token that keeps a one-atom fee on every transferFrom.
contract FeeOnTransferToken {
    uint8 public decimals;
    mapping(address => uint256) public balanceOf;
    mapping(address => mapping(address => uint256)) public allowance;

    constructor(uint8 decimals_) {
        decimals = decimals_;
    }

    function mint(address to, uint256 amount) external {
        balanceOf[to] += amount;
    }

    function approve(address spender, uint256 amount) external returns (bool) {
        allowance[msg.sender][spender] = amount;
        return true;
    }

    function transferFrom(address from, address to, uint256 amount) external returns (bool) {
        allowance[from][msg.sender] -= amount;
        balanceOf[from] -= amount;
        balanceOf[to] += amount - 1;
        return true;
    }
}

contract PR743EdgeArcUsdc {
    ArcUsdcPullProbe private probe = new ArcUsdcPullProbe();

    function testEdgeFeeOnTransferRejected() public {
        FeeOnTransferToken token = new FeeOnTransferToken(6);
        token.mint(address(this), 1_000_000);
        token.approve(address(probe), 1_000_000);
        (bool ok, bytes memory reason) =
            address(probe).call(abi.encodeCall(ArcUsdcPullProbe.pull, (address(token), 500_000)));
        require(!ok, "fee-on-transfer pull succeeded");
        require(
            keccak256(reason)
                == keccak256(abi.encodeWithSelector(ArcUsdcPullProbe.BalanceDeltaMismatch.selector, 500_000, 499_999)),
            "wrong revert reason"
        );
        require(token.balanceOf(address(probe)) == 0, "probe balance changed");
    }

    function testEdgeWrongDecimalsRejected() public {
        FeeOnTransferToken token = new FeeOnTransferToken(18);
        (bool ok, bytes memory reason) = address(probe).call(abi.encodeCall(ArcUsdcPullProbe.pull, (address(token), 1)));
        require(!ok, "18-decimal token accepted");
        require(
            keccak256(reason) == keccak256(abi.encodeWithSelector(ArcUsdcPullProbe.WrongDecimals.selector, uint8(18))),
            "wrong revert reason"
        );
    }
}
