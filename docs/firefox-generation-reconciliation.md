# Explicit Firefox generation reconciliation

The [original ^2085 incident record](https://gitlab.joyfullee.me/nest/config/-/blob/854951e97095837cabc80446a01ee309e9b155db/docs/firefox-generation-reconciliation.md) preserves the historical
approvals, exact action dispositions, and delivery evidence. Those approvals
are not current authority. Use the live recovery path below only for a
freshly verified lost generation with current, exact authorization.

The resident server accepts a local administrator JSON grant through
--reconcile-generation or FIREFOX_GENERATION_RECONCILIATION_GRANT. Neither the
public authenticated API nor the owner viewer accepts this operation. The
exclusive controller lease must already be held. Grant fields are approval,
scope and journal_sha256, with optional retire_unresolved; scope must be the
single authorized request, not owner.
The approval receipt is an audit reference, not an authorization mechanism:
the administering operator must verify the actual owner approval separately.

The journal hash is SHA256 of a sorted JSON object mapping every top-level
state-directory *.json filename to its byte SHA256. Every such journal is
archived byte-for-byte in a read-only, content-addressed generation-history
bundle. The bundle is fsynced before the replacement controller journal is
committed. Existing history must match; conflicts refuse rather than overwrite.

Every native and legacy action must be delivered. Started, pending, uncertain
or unrecognized states refuse before any native operation or archive write.
The native driver must report ready; an occupied session is not terminated.
Reconciliation is permitted only for an unconnected, lost generation. It never
closes or navigates any existing window. Old request bindings are retired, not
reported closed. Old viewer capabilities no longer appear in the live registry.
Only the owner and the explicitly named acceptance request can acquire fresh
bindings. Other requests remain refused without replacement. Action keys stay
non-replayable and complete prior bindings remain in immutable history.

Fresh owner binding uses existing native active-window identity and selected
context observation, never URL/title matching. Ambiguous active-window identity
stops acquisition. Native session creation still uses the existing single-shot
reservation. Repeated same-grant reconciliation is a no-op, including after a
crash between the grant commit and native connection. It cannot retire the new
generation a second time. Another generation loss requires a new decision and
implementation, not reuse of the old grant.

## Native input before pod replacement

From a verified Nest Config checkout on the supervisor, run
`bin/firefox-controller-refresh --check-native-maintenance` **alone** immediately
before separately authorized maintenance. This mode streams only the read-only
Python checker into the existing container. It does not install an overlay,
contact Firefox, signal a process, issue a grant or change a journal.

`historical_uncertain_fenced` reconciles only the native input prerequisite:
there is one uncertain owner key, not an outstanding send by this browser.
The same key, scope, input digest and uncertainty survived a proven prior
process exit in content-addressed generation history. The current journal
still fences it. Delivery remains unknown; never repeat the input, even
with a different key. Neither an open owner window nor a matching page
proves delivery. A current-only uncertainty or a started action must stop.

The checker requires an exclusive endpoint lock, a live leased controller,
matching process and owner generations, and two consistent reads within ten
seconds. It accepts no saved evidence. A failure, delay or intervening activity
requires a new check; do not edit records or permissions. This observation
is not a lock across deployment, a check for human desktop activity, or a
substitute for the separate session, interruption and rollout gates. Ordinary
controller refresh and generation recovery still refuse uncertain native input.

## Historical retirement

The [original retirement record](https://gitlab.joyfullee.me/nest/config/-/blob/854951e97095837cabc80446a01ee309e9b155db/docs/firefox-generation-reconciliation.md#approved-exact-historical-retirement)
retains the exact historical exceptions and their unresolved outcomes. Do not
reuse those grants or replay any input.

## Later native-process restarts

A new explicit local grant may now reconcile a later *lost* generation. It
cannot retire a resumable/occupied native session, replay the previous grant,
change the required journal hash, reopen terminal scopes or excuse additional
uncertain input. Prior closed/retired records and action keys remain fenced;
every prior receipt and full journal is retained in immutable generation
history. An old grant is still idempotent and cannot recover a new loss.

The local operator may reference either an existing approval or a current typed
owner instruction as `owner-instruction:<event id>:<revision>`. This is not an
invented approval identifier. `bin/firefox-controller-refresh` independently
reads the canonical request/instruction, checks its revision, expiry and exact
scope, and refuses terminal requests before supplying the grant. The public
bridge and viewer still cannot install grants.

For a lost generation, the existing controller-refresh utility accepts
`--generation-recovery-request` and `--generation-recovery-grant`. It checks the
expected retained epoch and installed source, requires exactly one existing
Firefox process for the managed profile and an unoccupied native driver, then
restarts only the observer/controller with image-extracted source. Firefox,
geckodriver, KasmVNC and the profile are not restarted. The new leased controller
performs the full journal verification before committing. Readback verifies the
same live native PID/generation, current source and working protocol. Failure
preserves the browser and does not automatically replay recovery or input.

The [historical image-drift and delivery notes](https://gitlab.joyfullee.me/nest/config/-/blob/854951e97095837cabc80446a01ee309e9b155db/docs/firefox-generation-reconciliation.md#later-native-process-restarts)
are archived. For any current delivery, verify installed source against the
managed image; a temporary controller overlay does not survive pod replacement.
