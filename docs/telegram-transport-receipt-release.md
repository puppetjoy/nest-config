# Telegram transport-receipt pin preparation (historical)

The [original release record](https://gitlab.joyfullee.me/nest/config/-/blob/2b507d71e391c6d07199d7c45e2c2f0a2469192f/docs/telegram-transport-receipt-release.md)
records the source pins, qualification and proposed rollout for ^2380 and ^2341.
Its pinned commands, runtime observations and approval scope are not current
instructions. For current verification and recovery, use
[Routine Owl delivery](hermes-managed-source-transition.md#routine-owl-delivery).

This change recorded prospective transport acknowledgements. It did not
recover missing historical IDs or resolve uncertain sends. Keep that history
and the original mixed canary evidence; do not replay input, tool actions or
sends to reconstruct a receipt.
