# Firefox input verification and tab provenance repair (historical)

The [complete incident record](https://gitlab.joyfullee.me/nest/config/-/blob/555f39dade62b9750ec298fc2ccac48b4be12a92/docs/firefox-input-verification-repair.md)
retains the source changes, disposable-image test results (including failed
attempts), receipt names, and artifact identities for ^2016 and its original
Joyride client ^1981. The [original build and retest handoff](https://gitlab.joyfullee.me/nest/config/-/blob/a6c589998d00b8d99885e73cf3092e7383acea52/docs/firefox-input-verification-repair.md#bolt-preflight-and-deployment-boundary)
retains the historical deployment instructions; do not use the old pin or
replay the rollout.

Both tasks are terminal. The disposable checks did not establish production
acceptance or settle the original tab or action outcomes. Preserve existing
journals, unknown outcomes, and owner or unproven tabs; do not replay input.

For current operations, use [reusable Firefox request windows](firefox-reusable-browser-lifecycle.md)
and [generation reconciliation](firefox-generation-reconciliation.md).
