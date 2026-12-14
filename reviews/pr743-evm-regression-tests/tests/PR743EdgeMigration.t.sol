// SPDX-License-Identifier: MIT OR Apache-2.0
pragma solidity ^0.8.24;

// Throwaway edge tests for the PR #743 review; not part of the PR.
// KILLS M13 testEdgeMigrationDustBoundary

import {A651ToA666MigrationV1} from "../src/A651ToA666MigrationV1.sol";
import {A651SupplyControllerMock, MigrationTokenMock} from "./A651ToA666MigrationV1.t.sol";

contract PR743EdgeMigration {
    uint256 private constant N = 31_386_197_455;
    uint256 private constant D = 4_000e18;

    // ceil(D / N) legacy atoms is the smallest input that releases one successor atom;
    // one legacy atom less must revert ZeroMigrationOutput and burn nothing.
    function testEdgeMigrationDustBoundary() public {
        MigrationTokenMock a651 = new MigrationTokenMock(18);
        MigrationTokenMock a666 = new MigrationTokenMock(6);
        A651SupplyControllerMock controller = new A651SupplyControllerMock(a651);
        A651ToA666MigrationV1 migration = new A651ToA666MigrationV1(controller, address(a651), a666, N, D);
        controller.authorize(address(migration));
        a666.mint(address(migration), N);

        uint256 minIn = (D + N - 1) / N;
        a651.mint(address(this), 2 * minIn);
        (bool ok, bytes memory reason) =
            address(migration).call(abi.encodeCall(A651ToA666MigrationV1.migrate, (minIn - 1, address(this))));
        require(!ok, "below-boundary input released a successor atom");
        require(bytes4(reason) == A651ToA666MigrationV1.ZeroMigrationOutput.selector, "wrong revert reason");
        require(a651.balanceOf(address(this)) == 2 * minIn, "dust was burned");

        require(migration.migrate(minIn, address(this)) == 1, "boundary input did not release exactly one atom");
        require(a666.balanceOf(address(this)) == 1, "successor balance");
        require(a651.balanceOf(address(this)) == minIn, "legacy burn");
    }
}
