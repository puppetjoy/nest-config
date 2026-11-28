# Owl Firefox and PatternKit memory investigation (historical)

The [original investigation](https://gitlab.joyfullee.me/nest/config/-/blob/4547f053d7d82f47a31a7c8941de82dd452e01c0/docs/owl-browser-memory-investigation.md)
records the pre-rollout measurements, diagnosis, and continuity evidence for
^2240. [Nest !667](https://gitlab.joyfullee.me/nest/config/-/merge_requests/667)
merged the repair; the completed request retains the separate deployed
verification. The old image pins and rollout instructions are not current.

The VNC memory growth was reproduced and corrected. The earlier Firefox
media-decoder residency was not independently reproduced or explained.
Do not attribute the full memory decline to the fix or replay uncertain
browser actions. The managed image's permanent memory regression remains
in `files/firefox-browser/smoke-kasmvnc-memory.py`.
