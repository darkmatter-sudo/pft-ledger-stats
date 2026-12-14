// SPDX-License-Identifier: MIT OR Apache-2.0
pragma solidity ^0.8.24;

// Throwaway edge tests for the PR #743 review; not part of the PR.
// KILLS M19 testEdgeParameterPinIsPerVenue
// KILLS M20 testEdgeParameterPinIsPerVenue

import {PolicyRegistry} from "../src/PolicyRegistry.sol";

contract PR743EdgePolicy {
    bytes32 private constant PROGRAM_ID = bytes32(uint256(0x31));
    bytes32 private constant POLICY_HASH = bytes32(uint256(0x32));
    bytes32 private constant P1 = bytes32(uint256(0x33));
    bytes32 private constant P2 = bytes32(uint256(0x34));
    bytes32 private constant VENUE_A = bytes32(uint256(0x37));
    bytes32 private constant VENUE_B = bytes32(uint256(0x47));
    bytes32 private constant POOL_CONFIG_HASH = bytes32(uint256(0x38));
    bytes32 private constant HOOK_CODE_HASH = bytes32(uint256(0x39));

    // Venue B may pin its own parameter hash, and doing so must not re-pin venue A:
    // A still rejects P2 with ParameterHashChanged.
    function testEdgeParameterPinIsPerVenue() public {
        PolicyRegistry registry = new PolicyRegistry(address(this));
        registry.registerPolicy(PROGRAM_ID, POLICY_HASH, P1, VENUE_A, POOL_CONFIG_HASH, HOOK_CODE_HASH, 10, 0);
        registry.registerPolicy(PROGRAM_ID, POLICY_HASH, P2, VENUE_B, POOL_CONFIG_HASH, HOOK_CODE_HASH, 10, 0);
        require(registry.eligibleVenueCount() == 2, "two venues expected");
        (bool ok, bytes memory reason) = address(registry)
            .call(
                abi.encodeCall(
                    PolicyRegistry.registerPolicy,
                    (PROGRAM_ID, POLICY_HASH, P2, VENUE_A, POOL_CONFIG_HASH, HOOK_CODE_HASH, 10, 0)
                )
            );
        require(!ok, "venue A accepted a second parameter hash");
        require(bytes4(reason) == PolicyRegistry.ParameterHashChanged.selector, "wrong revert reason");
    }
}
