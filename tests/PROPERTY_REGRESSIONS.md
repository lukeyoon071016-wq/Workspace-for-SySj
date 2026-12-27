# Brown Project — historical-fix property regression contract

Baseline: main `5c6a381ef0943bf5be11091d3d0a84cbf0fda3c7` (invariant audit).
Scope: changes reviewed in `90cc220`, `3cf49bf`, `322eb33`, `b3dc70f` and merge `bc66ce2`. Existing regression tests remain intact. This adds 37 deterministic, generated property families; it does not change production behavior or claim to fix the audit's open counterexamples/assumptions.

## Run

From the repository root, with existing prototype/robot/product Python dependencies installed (see the module requirements and READMEs), Python 3.9+ and Node.js 20+:

```sh
python tests/run_properties.py
python tests/run_properties.py --mutations --json tests/property_results.json
```

No raw robot corpus download or internet connection is needed for these suites. The HTTP integration tests bind a temporary loopback port. Each property checks multiple generated inputs, fixed seeds or a bounded truth table against independent expected relations. A seed/subtest identifies a reproduction where available; this is bounded deterministic property testing, not automated shrinking or formal proof. Test files also run directly through unittest or node:test from their own module directories.

The runner requires the exact number of passing tests per suite, no skips, and returns nonzero on failure. Mutations are applied one at a time in a temporary copy, not to the working files. A named assertion failure is required to count a kill; an anchor mismatch, crash, timeout or cancellation is not a kill.

## Historical fix → regression map

| Property | Invariant tested | Historical fix area |
|---|---|---|
| P01 | Cumulative carry displacement, invariant under world translation and sampled trajectory resolution | 3cf49bf |
| P02 | Missing pose/held evidence, release and long gaps reset carry | 3cf49bf |
| P03 | Equivalent source formats preserve normalized values, masks and provenance | 90cc220, 3cf49bf |
| P04 | Repeated or backwards timestamps rejected at any position | 90cc220 |
| P05 | Inventory/manifest ordering does not change inventory result | 3cf49bf |
| P06 | Holdout membership is exact, source disjoint, non-test source excluded | 3cf49bf |
| P07 | Assessment ceiling distinguishes prospective and retrospective evidence | 3cf49bf |
| P08 | CSV source spans count physical lines, malformed widths fail | 90cc220 |
| P09 | Sentinels/reserved data remain masked and gaps preserved | 90cc220 |
| P10 | Failure summary includes only eligible primary records; counts unique records and confusion correctly | 3cf49bf |
| P11 | TLS retry eligibility truth table; failure never caches context | 322eb33 |
| P12 | Server-auth roots only, hostname verification and instance-local successful cache | 322eb33 |
| P13 | Certificate errors never retry unverified | 322eb33 |
| P14 | Offline native members match pinned metadata, length and SHA-256 | b3dc70f, bc66ce2 |
| P15 | Offline pose archive rejects bit flips, truncation and appended bytes | b3dc70f, bc66ce2 |
| P16 | Failed/incomplete acquisition does not overwrite prior manifest | b3dc70f, bc66ce2 |
| P17 | Source replay rejects corrupted fields, values, masks, split and robot mismatches | 90cc220, 3cf49bf |
| P18 | Supervision/replay evidence gates across eligibility combinations | 90cc220 |
| P19 | Source evidence lifecycle and stale/missing verification | 90cc220 |
| P20 | User-declared measured/command roles or unknown hashes cannot bless data | 90cc220 |
| P21 | Mixed or unqualified selected batch rejected for command supervision | 90cc220 |
| P22 | Invalid arrays, masks, role, widths, timestamps and row indices rejected | 90cc220 |
| P23 | Duplicate registration idempotent; conflicting identity/corrupted bytes rejected | 90cc220 |
| P24 | Chart extrema, source rows, nulls, masked gaps and requested ranges preserved | 90cc220 |
| P25 | Filtered pages collectively equal independent exact filtered set | 90cc220, 3cf49bf |
| P26 | Experience export preserves nulls, deduplication and role uncertainty | 90cc220 |
| P27 | Frame audit is scoped to relevant source-checked recording groups | 3cf49bf |
| P28 | Ingestion reports missing JSON/NPZ pairs and upstream failures | 90cc220 |
| P29 | Repeated catalog operations and database rename/reopen | 90cc220 |
| P30 | Stale catalog, detail and chart responses cannot overwrite current state | 3cf49bf |
| P31 | Group selection retains all filters across pages; reset cancels selection | 3cf49bf |
| P32 | Export preview preserves requested IDs, eligibility and reset invalidation | 3cf49bf |
| P33 | Chart canvas path never connects across gap flags | 90cc220, 3cf49bf |
| P34 | Source-root boundary and content digest verified | 90cc220 |
| P35 | HTTP exact selection, invalid command export and nonlocal origin rejection | 90cc220 |
| P36 | Redirected non-UTF-8 output and Unicode store paths do not prevent serving | 90cc220 |
| P37 | Range read rejects wrong status, offset, total and response length | b3dc70f, bc66ce2 |

## Evidence and limits

- The machine-readable result is [property_results.json](property_results.json).
- Targeted mutation checks M01–M10 cover per-step carry, original holdout split, CSV source rows, retrospective filtering, explicit TLS directory override, member digest, replay equality, chart gap, export split and stale catalog state.
- The 119 preexisting tests (13 prototype, 20 real-data, 16 contact, 25 observability, 45 product) passed earlier in the same work session using the actual local corpus (1,441 catalog records). The execution workspace restarted before commit, removing local corpus/log files; the new property suite and mutation results are generated again in the restored environment. Do not interpret the old count as a second corpus run or the attached JSON as its log.
- The JavaScript UI suite executes the actual app.js in a Node VM with a controlled DOM, canvas and asynchronous fetch double. It is not a browser rendering test. TLS certificate-store and Windows-specific behavior are controlled/mocked; actual Windows filesystem/OS behavior is not certified.
- No real robot execution, cross-embodiment transfer accuracy, data-efficiency improvement or complete invariant proof is established by this suite.
- The baseline audit's 17 concrete open counterexamples and two unresolved assumptions are not relabeled as passing properties. In particular, checking rejected range response lengths is not a proof of a hard byte budget. These require product fixes and their own regression properties.
