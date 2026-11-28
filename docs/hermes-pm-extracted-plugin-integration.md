# Managed Hermes PM and extracted-plugin integration (historical)

The [original acceptance record](https://gitlab.joyfullee.me/nest/config/-/blob/062a791fb9e481a923723402bb3641de7eda4c01/docs/hermes-pm-extracted-plugin-integration.md)
covers ^2205 and ^2206. The one-time PM
[integration harness](https://gitlab.joyfullee.me/nest/config/-/blob/062a791fb9e481a923723402bb3641de7eda4c01/scripts/test-hermes-managed-integration.py)
its [registration probe](https://gitlab.joyfullee.me/nest/config/-/blob/062a791fb9e481a923723402bb3641de7eda4c01/scripts/test-hermes-managed-registration.py),
and its [PM runtime fixture](https://gitlab.joyfullee.me/nest/config/-/blob/062a791fb9e481a923723402bb3641de7eda4c01/spec/files/extracted_plugins/test_pm_runtime.py)
remain available at that revision. Their source pins, test results and
approvals described the old PM rollout, not the current Owl runtime.

For the [Nest-owned external runtime](hermes-external-toolchains.md), follow
[Routine Owl delivery](hermes-managed-source-transition.md#routine-owl-delivery).
Keep the current recovery and rollback safeguards. Verify the published ref
and compiler environment before selecting an exceptional rollback; do not
reuse historical pins or approvals or restore user data as part of a routine
source revert.
