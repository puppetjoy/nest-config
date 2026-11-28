# Firefox scrolling and owner window visibility (historical)

The [original source handback](https://gitlab.joyfullee.me/nest/config/-/blob/4f57179ca21451b9da4fa3d0cac106e469b40e7f/docs/firefox-scroll-read-owner-switcher.md)
records ^2378’s investigation, security boundaries, and candidate checks.
[Nest !761](https://gitlab.joyfullee.me/nest/config/-/merge_requests/761) merged
the repair; the completed request retains separate installed verification.
Do not use the candidate pins or rollout instructions for a current release.

A transport acknowledgement alone does not prove scroll movement. A stale
text cursor requires a fresh read, not replay of a prior input. Keep unknown
action outcomes and owner/agent window boundaries intact; this archive
neither changes their disposition nor authorizes browser actions or restarts.
