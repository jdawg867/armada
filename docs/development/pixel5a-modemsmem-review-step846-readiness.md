# Step 846 — Pixel 5a modemsmem deferred-probe review readiness

**Status:** source and ARM64 compile review complete for the narrow RFC; **not cleared for device use, merge, or upstream submission**.

## Exact subject

- Review branch: `review/kernel-modemsmem-probe-defer-832` (draft PR #19, isolated from main Armada phone-function work in draft PR #18).
- Pinned downstream source: `LineageOS/android_kernel_google_redbull@929e7e2f3658867d51a1d423c7e000f5cf1d4043`.
- Original `drivers/soc/qcom/modemsmem/modemsmem.c` Git blob: `428143562894e6d8ca7b656174c72ee4b096f510`.
- RFC patch: `research/pixel5a-modemsmem/review-only/0001-modemsmem-preserve-smem-deferred-probe.patch`.
- Narrow behavior: forward only actual `-EPROBE_DEFER` results from SMEM allocation and pointer acquisition to the Linux driver core. Preserve `-EEXIST`, ordinary failure-to-`-ENOMEM` mapping, size mismatch rejection, and existing SMEM contents. No modem-start sequencing or boot logic changes.

## Verified results

| Evidence | Run | Observed result | Scope |
|---|---|---|---|
| Pinned source / exact reviewed patch and host C model | [45350893578](https://github.com/jdawg867/armada/actions/runs/45350893578) | 79/79 job steps success | Source-only tests, including synthetic defer/retry and negative mutation guards |
| Pinned Redbull original-versus-patched ARM64 Kbuild | [45350893970](https://github.com/jdawg867/armada/actions/runs/45350893970) | 10/10 job steps success | Compiles both ARM64 `modemsmem.o` objects, checks differing bytes and matching defined symbol names |
| Previous explicit driver-core trigger model | [45318012989](https://github.com/jdawg867/armada/actions/runs/45318012989) | Completed successfully | A host-side approximation of scheduling, **not** a real in-kernel timing test |
| Mutation guards for trigger scheduling | [45324044447](https://github.com/jdawg867/armada/actions/runs/45324044447) | Completed successfully | Reject intentionally broken mock queue behaviors |

The two legacy `module_init`/`module_exit` missing-attributes warnings in pinned Redbull 4.19 require the narrowly scoped CI `KCFLAGS=-Wno-error=missing-attributes` compatibility option. This exception is only in the **CI compile command**; it is not part of the kernel RFC diff.

## Unresolved gates before any device discussion

1. **Runtime provider ordering unknown:** source evidence does not demonstrate that the Pixel 5a experiences either SMEM `-EPROBE_DEFER` failure during real startup. There is no field reproduction.
2. **Modem first-start safety unknown:** this patch is not a fence ensuring SMEM vendor item 134 is published before firmware/MPSS access. Successful probe return does not establish consumer synchronization.
3. **Telephony preservation untested:** no call, SMS, mobile-data, emergency-call, reboot, SSR recovery, or suspend/resume validation on an actual phone.
4. **Kernel deployment integration untested:** standalone `modemsmem.o` compilation is not a full boot image, signed module, or loadable installation; no device/vendor ABI or recovery strategy has been validated.
5. **Upstream policy:** no general Linux patch submission or PR merge until primary Armada integration is complete and the user explicitly approves batch review.

## Decision

**REVIEW_ONLY — NO_DEVICE_ACTIONS.** Maintain the isolated patch and successful source/compile CI as reproducible evidence. Do not flash, boot, install, start modem firmware, write SMEM, alter Android telephony, merge PR #19, or submit upstream. Continue primary integration work separately in draft PR #18; defer device validation until the user explicitly chooses a safe test plan after reviewing recovery and phone-function risks.

This report describes the scope of verified evidence; it does not assert that the proposed patch is necessary for a running Pixel 5a.
