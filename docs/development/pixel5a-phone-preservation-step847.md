# Step 847 — resume the main Pixel 5a phone-preservation integration track

This checkpoint deliberately moves from the isolated modemsmem review branch back to Armada OS `feature/pixel5a-phone-function-gates` (draft PR #18). It does **not** cherry-pick, merge, or deploy the deferred-probe RFC from draft PR #19.

## Existing source-only state

The committed `validation/pixel5a-phone-capabilities.json` declares `Google Pixel 5a` (`barbet`, SM7250), `daily-driver smartphone`, and `source-research`. All 19 capabilities remain `not_tested`, including voice and VoLTE, SMS, MMS, packet data, emergency-call behavior, Wi-Fi, Bluetooth, GNSS, touchscreen, display, audio, cameras, charging, suspend/resume, sensors, fingerprint, NFC, notifications and Android recovery. All four authorization gates remain false: hardware testing, driver activation, firmware modification and release readiness.

These states are accurate evidence limits; source-level knowledge about SMEM or the kernel must not silently promote any phone capability to PASS.

## Step 847 source-only regression

The new `tests/pixel5a-phone-preservation-source-gate-847-test.py` reads the existing capability manifest, checks the full set and mandatory classification, and rejects fabricated or premature claims of telephony readiness, emergency-call success, recovery readiness, firmware modifications, driver activation or release authorization. Negative cases modify temporary in-memory copies only.

The GitHub Android validation workflow runs the new Python unit tests alongside the existing phone-readiness contract.

## Review branch remains separate

Pinned Redbull `modemsmem.o` compilation and synthetic retry validation are documented on `review/kernel-modemsmem-probe-defer-832`. No proof currently establishes that the patch is necessary on a stock Pixel 5a, that SMEM vendor item 134 is synchronized with modem startup, or that telephony remains operational after a kernel change. Draft PR #19 remains review-only and is not submitted upstream.

## Decision and next gate

Continue source-only main branch checks and GitHub CI. Do not access or alter the device, enable modem firmware, flash or install kernels, or assert calling/SMS/data readiness. Any future hardware plan requires separate explicit user authorization and a recovery strategy preserving working Android phone functionality.

Step 847 is a **source-only fail-closed preservation gate**, not evidence of phone hardware testing.
