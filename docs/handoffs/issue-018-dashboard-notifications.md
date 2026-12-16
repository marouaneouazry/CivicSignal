# Issue 018 — Dashboard notification interface

Yazid implementation, Marouane review. [Issue #18](https://github.com/marouaneouazry/CivicSignal/issues/18). Based on 17ae6a6580a6ad369f318e1ef18a4a8bcd27090f.

Adds a staff-protected notification page using existing Gateway routes for paging, read state and delivery preferences. The fetch-based stream uses bearer and cursor headers, retries with capped backoff and refreshes the active page from the authoritative list. On a stale cursor it clears the cursor and reloads. Stream payloads are not rendered directly, and navigation cancels reads. No new roles, backend routes, migrations or broker operations. Citizen portal integration remains separate.

Dashboard API test checks that access tokens and replay cursors are sent in headers rather than URLs. Verify hosted Angular CI and run a browser smoke against a disposable application stack before rollout. No persistent broker operation or automatic merge.
