# Rule: All File Mutations Must Use Atomic Transactions

## Principle
Direct, unversioned in-place file overwrites are strictly prohibited on user design repositories. All file modifications, additions, and deletions must execute through Logic2Board's atomic transaction engine (`src.core.transactions`).

## Enforcement
1. **Transaction Lifecycle**:
   - **Plan**: Create an immutable, self-describing `TransactionPlan` using `plan_transaction()`.
   - **Preview**: Validate preconditions and inspect the planned diff via `preview_mutation()`.
   - **Apply**: Execute atomic write via `apply_transaction()` with staging copy and file locking.
   - **Rollback**: If native validation (DRC, ERC, outline) fails post-apply, revert cleanly using `rollback_transaction()`.

2. **Strict Boundary Confinement**:
   - Path arguments must pass `path_policy()` containment checks.
   - Symlinks, null-byte injections, parent directory traversal (`..`), and external system path escapes are strictly blocked.

3. **Stale Source Rejection**:
   - The transaction engine verifies cryptographic SHA-256 pre-hashes before applying any changes. If the underlying file has diverged concurrently, abort and re-synchronize.
