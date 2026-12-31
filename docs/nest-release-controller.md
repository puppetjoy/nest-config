# Disconnected public controller check

Run in the public39 tree with the freeze39 release bind/manifest and
`bin/ci-executor-receipt` dependencies, Python 3 and the same libsodium as
`nest-release-payload-auth.py`:

```
python3 -ISB spec/files/nest_release_controller_test.py --inventory /path/to/attempt39/inventory.json -v
```

Omit `--inventory PATH` for synthetic tests only. The inventory check pins the
retained r39 file for regression, joins each Stage 2 output to its unique
accepted graph and tests refusal by digest, including a repository alias.
The inventory is not an original result receipt, an authenticated observer or
proof of registry/platform suitability. Only the synthetic case constructs a
member. No image is run or qualified.

## Boundary and assumptions

Use `construct(policy, *, inputs, inventory, worker, observation, signature)`
from **already trusted** immutable code, before passing any data to a worker.
Policy is an out-of-band, per-job selection including the observer public key,
not a file or key from the checkout, compiler, job variables, worker or signed
statement. An attacker who chooses policy or replaces this module controls
the check. The observer must independently measure the frozen launch and read
native resources; never sign `expected_observation` or a job's report on trust.
That helper describes the required exact canonical record for comparison.
Sign the Nest canonical JSON bytes including LF. Unknown fields, integer/boolean
aliases, alternate encodings and duplicate jobs/bridges fail byte comparison.
`worker` is the exact measured program bytes; the pinned image covers the
interpreter and dependencies. The controller digest covers the trusted code
closure. Public input digest means the complete independently qualified input
set, not a static requirements floor. The hard byte limit is a positive signed
64-bit value selected by protected policy, not an allocation recommendation.

The model uses Config project 3, protected main API compilation and one
artifact-backed `Run release graph` child per host. It fixes runner 126 for
the controller only. The already accepted predecessor is linked by inventory,
request, acceptance, producer and result pins, not a cross-pipeline `needs`.
Inventory `graph_sha256` means the historical request digest; the new
publication `graph_sha256` means the canonical child graph bytes. The proposed
one-node graph is a **test contract**, not accepted by the existing compiler.
It stops at the scoped freezer instead of invoking the legacy `Release node`
/ `Build frozen member` route. Historical Config sources stay in the payload;
the new protected controller source is the distinct public executor pin.

## Missing before integration

* Produce and review a protected public image and code closure, independent
  build evidence, per-attempt policy provisioning and observer key custody.
  No existing digest or synthetic key is enrolled. Enforce protected scheduling
  before runner pickup; a script checking itself after checkout cannot do this.
* Add a reviewed continuation to the native compiler. Authenticate exact
  compiler artifacts, required bridge, child, active bearer and runner from
  independent reads, including complete listings, effective commands, hooks,
  variables, image entrypoint and measured image. Reject ambiguity. Recheck
  liveness and consume a single-use job binding atomically at launch; this
  stateless offline comparison alone does not prevent replay or races.
* Prove the isolated worker can actually be confined with existing privileges:
  private namespaces, no inherited host mounts/network/sockets/credentials,
  read-only root, bounded private scratch, measured public-only bytes and
  controlled output pipes. Verify and lock the exact measured launch through
  execution or stop. The synthetic worker is not a package assembler.
* Revalidate full Stage 2 receipts, registry layers, platform and dependency
  closure. Keep post-build executable provenance, archive and immutable
  generation checks in the separate payload authority path. Preflight returns
  only the unchanged public member, not a build, seal or deployment authority.
