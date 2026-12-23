# Step 851 — Pixel 5a first-modem-start evidence boundary (source-only)

**Branch:** `feature/pixel5a-phone-function-gates` (main Armada phone-preservation integration, draft PR #18).

## Existing pinned evidence cross-checked

- `validation/pixel5a-android-init-modem-start-event-graph.json` (Step 808): Android init has no verified `modemsmem` completion-to-first-start edge or explicit wait before `per_mgr`. Module-loader readiness properties are not proof of successful driver probe. Peripheral manager proprietary call graph and actual modem start are not established.
- `validation/pixel5a-android-peripheral-manager-first-start-audit.json` (Step 807): `pm-service` ordering is inferred from init triggers only; binary first-start call trace is unverified. Non-destructive item 134 reuse is a **requirement**, not an implemented protocol.
- `validation/pixel5a-modemsmem-item134-first-start-barrier-audit.json` (Step 828): Item `SMEM_ID_VENDOR0` (134) is allocated/obtained by the downstream probe. Its publication does not signal a demonstrated ready property, Android acknowledgement, modem consumer acknowledgement, or first-start barrier.
- `validation/pixel5a-modem-publication-order-audit.json`: source-only ordering evidence does **not** prove item 134 publication before MPSS first start or payload visibility.
- `validation/pixel5a-phone-capabilities.json`: the Pixel 5a is to remain a daily-driver smartphone; voice calls/VoLTE, SMS, MMS, cellular data, emergency calls, and Android recovery are all still `not_tested`. Hardware, driver activation, firmware changes, and release remain unauthorized.

## New validation

`tests/pixel5a-modem-first-start-phone-evidence-851-test.py` checks these five existing committed records together and rejects inconsistent or premature claims about Android init ordering, item 134 acknowledgement, proprietary peripheral manager behavior, phone capability PASS, or device activation. The test modifies only in-memory JSON copies for its negative cases.

The test runs in the Android phone validation workflow on GitHub. It is a metadata consistency gate, not a hardware demonstration or a new modem implementation.

## Source-only conclusion

First-start ordering and telephony preservation are **not proven**. Continue reviewing pinned source and vendor provenance before discussing real modem start or installation. The separate deferred-probe RFC in draft PR #19 does not supply the missing ordering/consumer acknowledgement guarantee, and was not copied into this main branch.

**Safety:** no ADB, fastboot, device reads, SMEM access, modem starts, driver activation, flash, release, merge, or upstream submission.
