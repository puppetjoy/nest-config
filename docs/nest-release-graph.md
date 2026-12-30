# Native same-source release graph

## Later Config roots

Prefer one complete graph per architecture. A queued job or artifact-backed
child of that graph already inherits the frozen commit. Only a **new** graph
root for the same release needs this exception. Executor bootstrap, the first
real graph and input verification stay on `main`. Never backfill a tag for an
old tip. The kernel freshness, executor receipt, base, source and promotion
checks still apply. A successful submission is not build acceptance.

### Trust boundary

This is a trusted Maintainer procedure, not an authorization service. Use a
trusted clean checkout of the reviewed merge and authenticated `glab` on
`gitlab.joyfullee.me` outside CI. Review the actual MR, merge SHA, successful
main CI, release and operator authority independently. `--reviewed-sha` is
the operator's attestation, not an inferred approval. The helper verifies the
merged MR target and exact merge commit, not human review. It does not change
settings, issue tags, retry pipelines or promote anything.

Before issuance, an authorized administrator must have restricted pipeline
variable overrides to trusted Maintainers or Owners and installed **one
literal** protected tag rule `nest-release/<40 lowercase hex characters>`
for this SHA, with only the Maintainer role (40) allowed to create. No
wildcard substitute, overlapping grant, individual, group or deploy key.
A full page of 100 rules fails closed. Reserve the namespace against branch
creation; exclude other writers during issuance and retain that policy for
the release. Check inherited rules, schedules, trigger credentials, pipeline
policies, project/group variables, runner settings and protected secrets.
Do not enable if a less trusted actor can supply variables, run arbitrary
code on the protected ref, or obtain protected credentials. Rules are
scheduling filters: GitLab permits overriding predefined variables, including
ref and job IDs. No YAML rule can isolate a hostile privileged pipeline.

CI uses `GET /job` with the current job token and exact GitLab pipeline reads
(including project 3, source, tag boolean, ref and SHA), not a pipeline ID
from the request as proof of the caller. Snapshot reads additionally require
`READ_REPOSITORIES` for the exact tag and branch search. The graph compiler,
freezers and acceptance recheck the same main publication; discovery checks
the two Config children and the scoped freezer separately from the downstream
project. A missing field, denied token, expired artifact or branch/tag
ambiguity is a stop, not a reason to inject a PAT. The job token cannot audit
protected-tag grants or historical main tips. A lightweight tag contains no
release metadata. The local receipts are trusted operator records, **not**
signed capabilities. Keep them under change control. GitLab administrators
and Maintainers who can change policy, delete tags or override variables are
inside this trust boundary. Never delete, recreate, retarget or reuse a tag
for another release. A delete/recreate at the same SHA cannot be detected
from the lightweight ref alone.

### Issuance and later submission

1. While the reviewed protected `main` tip is still current, run the normal
   authorized first graph. Retain its successful `Compile release graph` job
   artifacts and the exact main pipeline ID. The main pipeline must be running
   or successful at every acquisition. Copy its request to `issue.json` and add
   exactly one top-level field `"snapshot":{"pipeline":P,"job":J}` using
   those positive JSON integers. This anchor must be a real graph publication,
   not verification or another snapshot. Keep the same release ID and Config
   SHA across later requests; nodes and their reviewed inputs may differ.
2. Set `SHA`, `MR` (numeric IID) and `RELEASE` from that review. In a private
   evidence directory with new filenames, serialize changes to main, tag,
   branch and permissions for the short preflight/create/seal interval.
   GitLab has no atomic compare-and-create across those resources. Stop if
   serialization is unavailable. With separate tag authority only:

   ```sh
   set -euC
   tool=scripts/nest-release-snapshot.py
   python3 "$tool" preflight issue.json --reviewed-sha "$SHA" --mr "$MR" --release "$RELEASE" > preflight.json
   # Creation boundary: authorized Maintainer only, once, no message or force.
   glab api --hostname gitlab.joyfullee.me --method POST projects/3/repository/tags \
     -f "tag_name=nest-release/$SHA" -f "ref=$SHA" > creation.json
   python3 "$tool" seal issue.json --reviewed-sha "$SHA" --mr "$MR" --release "$RELEASE" --receipt preflight.json > sealed.json
   ```

   Preflight rejects existing tags. Seal repeats admission and verifies the
   protected lightweight target and peeled commit while main is still at the
   reviewed SHA. If anything races, fails or times out, stop and inspect the
   actual state; never adopt a pre-existing tag or blindly retry. Release the
   short exclusion after sealing. Ordinary main merges may now continue.
3. For each independently authorized later root, prepare `later.json` with
   the same `snapshot` pair, release and Config source. Review the graph and
   run once: `python3 scripts/nest-release-snapshot.py submit later.json --release "$RELEASE" --receipt sealed.json`.
   This action **creates a pipeline** via the API using only `RELEASE_GRAPH=true`,
   `RELEASE_GRAPH_SNAPSHOT` equal to the release ID and the graph file variable.
   It checks the POST response and exact pipeline GET. On any ambiguous result
   inspect GitLab before proceeding; creation may already have occurred. Verify
   the reported pipeline, both Config child refs, downstream SHAs and final
   acceptance as usual. Tag pushes, web/trigger runs, standalone routes,
   fixtures, executor builds and deployments are not snapshot entry points.

## Required Linux refresh before freezing inputs

Review Linux separately from Portage for **every** release, including partial
builds. Keep all active platforms in scope, including Kestrel even when its
maintenance is deferred. A package snapshot is not a kernel security review.

1. Check [kernel.org longterm releases](https://www.kernel.org/releases.json),
   [stable changelogs](https://cdn.kernel.org/pub/linux/kernel/v6.x/) since the
   last pins, Linux CVE announcements and the Raspberry Pi downstream branch.
   Take suitable supported patch releases promptly. Assess downstream lag
   against enabled features, especially storage integrity; resolve material
   gaps before admitting affected consumers. Plan a supported series change
   before EOL, not an automatic jump to a new major kernel.
2. Run the Linux fork's normal pinned stable and Raspberry Pi syncs. Inspect
   each upstream-to-stack log and compare carried changes against the previous
   stack (including Pioneer PCI/DMA, Hawk vmwgfx and external module exports).
   Check Makefile versions, tags and commits. Pin the full stack SHAs in common
   and Raspberry Pi 5 Hiera. Do not add a host pin for an inherited fix.
3. Capture running `/proc/config.gz` via inventory-backed Bolt, verify against
   installed `.config`, and compare both upgrade and clean defconfig paths on
   the pinned trees. Use the target ARCH and compiler, `make listnewconfig`,
   apply merged role/platform/host settings, then `make LOCALVERSION= olddefconfig`
   and `scripts/diffconfig`. Run `make LOCALVERSION= syncconfig` before a
   separate `make -s LOCALVERSION= kernelrelease` check: `olddefconfig` alone
   can leave the previous suffix in `include/config/auto.conf`.
   Review additions and removals, not just requested
   lines. Keep initiator and target roles separate. Check TLS/auth, WireGuard,
   NFS/Kerberos and boot drivers. Fold temporary variants into standard settings.
4. Update `data/release/kernels.json` with the review date, security disposition,
   config evidence and exact pins. From the committed checkout run
   `python3 scripts/nest-release-kernels.py` with upstream HTTPS and ordinary
   GitLab Git access. Repeat immediately before freeze. A changed upstream or
   tag requires renewed review. Record the result with release evidence.
   The offline graph compiler and input publisher independently require a
   committed review less than seven UTC dates old, matching canonical Hiera
   declarations, no extra suffix/pin overrides and matching Stage 2/3
   `compatibility.kernel` (plain release string). The freshness limit bounds
   reuse, not the frequency of checking upstream. Long-running graphs must
   allow for each node's freeze. Never refresh just the date to pass admission.
5. Before promotion separately qualify each exact image, modules ABI, ZFS and
   other external module rebuilds, firmware, DTBs, initramfs and boot entries.
   Retain the previous generation, matching modules, initramfs and boot path.
   Verify the running release and live services after authorized boot. Kestrel
   needs separate maintenance authorization; a source pin grants none.

Scheduled Puppet leaves boot selection and kernel build inputs alone, even
when the running kernel matches the candidate. During a pending reboot or
rollback, the selected boot entry can differ from both `uname -r` and Hiera.
Stage 2, Stage 3, `build=kernel` and explicit `force_kernel_install` retain
boot management. The last option installs an already prepared payload; only
use it with matching source, image, modules and configuration.

Current admission: explicit candidate graph compilation is supported. Actual
nonpublishing pipelines 11573 and 11574 rejected the former same-project
multi-project node edge with `invalid_bridge_trigger`. Lint did not prove
scheduling. The compiler now flattens member freezers into the graph child,
and the freezer, predecessor and final acceptance readers use that direct
lineage. Actual independent compiler/freezer input observation and mirrored
required-leaf failure propagation are verified as described below. Predecessor
resolution and final graph acceptance have cross-job offline coverage, not live
OS-build acceptance. The CLI emits the reviewed graph rather than unconditionally
refusing it. This is a supported source interface, not new build authorization.
Standalone frozen-input routes remain available. The accepted native input and
failure-propagation runs are retained; do not repeat them merely for receipts.

`scripts/nest-release-graph.py` extends the existing frozen-input publisher,
base discovery/binder, candidate route and final assembler. It is a GitLab CI
compiler, not an agent shell scheduler or a new update service. It does not
promote aliases, deploy configuration, reset/reboot hosts or restore backups.

This implements the same-source scheduling boundary. It does not complete the
separate old executor -> OpenBolt -> distinct successor config bootstrap, the
multi-architecture program envelope, production resource/ISA/ABI acceptance,
source-owned specialized executor admission or the host transaction lifecycle.

## Operator input

After reviewed source is installed at `main`, an explicitly authorized build
may select `RELEASE_GRAPH=true` and the GitLab file variable
`RELEASE_GRAPH_FILE`. Supported initial sources are API, web and trigger, never
push, MR, schedule, native downstream or parent pipeline. Source publication
alone does not select graph execution. Do not run a candidate build merely to
test this interface or infer build/rollout authority from these instructions.

Explicit untagged API, web and trigger runs selecting `RELEASE_GRAPH=true` or
`RELEASE_GRAPH=verify-inputs` with the graph file omit the unrelated Joyride
access and three Firefox fixture jobs. The early graph-selection check,
compiler and required bridge still apply. A graph result does not replace
ordinary configuration CI or prove equivalent inputs for post-merge validation.

The ordinary JSON request has exactly (see the [later-root exception](#later-config-roots) below):

- `schema`: integer 1.
- `kind`: `nest_release_graph`.
- `expectations`: the existing complete schema-1 release expectations, including
  all known consumer rebuild/reuse/defer/retire decisions, immutable seeds,
  selected source closure, member compatibility and exact executor image.
- `executor_job`: exactly `pipeline` and `job`, positive integer identities of
  the already accepted config executor resource.
- `nodes`: one node for every rebuilt member, no reused/deferred/retired node.
  The graph is bounded to 32 rebuilt members and one executor architecture.
  Use separate architecture graphs; never relabel another architecture receipt.

Every node has exactly:

- `member`: an existing member ID; it is also the deterministic node name.
- `job_name`: the actual required native downstream candidate job name, beginning
  with `Candidate `. Select it from reviewed repository CI, not an inferred CPU
  convention. The actual pipeline must contain exactly one matching job.
- `placement`: null except for Stage 3, where it is the canonical absolute
  runner-local placement-file path used by the existing Stage 3 contract.
  This is not a file upload, dataset allocator or GUID substitution. The file
  must still match the final, rebound expectations digest when execution starts.
- `bindings`: an empty list for independently pinned seed inputs, or the complete
  set of this member's base slots. Each edge has exactly `base`, `producer`
  (another rebuilt member ID) and `artifact` (`normal`, `debug` or `image`).

For example, a fresh Stage 1 node binds both `normal` and `debug` slots to those
roles from the same Stage 0 producer. A fresh Stage 2 node binds `image` to its
Stage 1 producer's `debug`; a fresh tool binds `image` to Stage 1 `normal`.
Stage 3 uses the matching Stage 2 image/platform/compatibility. Existing recipe
CPU/variant/fresh/refresh checks apply; graph edges cannot override them.

Partial pairs, duplicate/unknown nodes, incomplete rebuilt coverage, cycles,
unsupported projects, incompatible bases, mixed architectures and variable
expansion in input are refused. Seed digests remain reviewed immutable inputs,
not guessed future output digests. No build job is emitted for reuse, defer or
retire decisions, and no new compatibility claim is made for those consumers.

## Native topology and failure handling

### Member-scoped freezer compatibility

The accepted input-producer naming contract is now either the exact legacy
name `Freeze release inputs` or `Freeze release inputs MEMBER`, where MEMBER
is the exact validated result member ID. There is no caller-supplied job-name
override, prefix match, wildcard or fallback to another member. For example,
the input for member `stage0-haswell` may use
`Freeze release inputs stage0-haswell`, but never the freezer for
`stage0-cortex-a53`.

Config's binder, native discovery and distinct-source OpenBolt bootstrap
share this contract. Discovery requires exactly one matching legacy/scoped
producer in the selected input pipeline. A legacy/scoped pair is ambiguous,
even if the bytes match. Sibling member freezers may be running: discovery
selects only this member's successful, required resource. Job names are
rechecked between the pipeline listing and exact job acquisition. All existing
source SHA, project/pipeline/job, artifact hash, result member, executor and
prepublication race checks still apply. Artifact paths and schemas are unchanged.

This is a compatibility prerequisite, not scheduler enablement. The compiler's
topology is root compiler -> config graph child containing distinct
member freezer jobs -> per-member route child -> Stage/tool native pipeline.
Each freezer waits only for its predecessor route bridges. There is no separate
config node pipeline. Each job's isolated workspace can keep the existing
`release-inputs/` artifact paths. Native discovery and final acceptance must
resolve that flattened lineage rather than the old node layer.

Stage/tool repository consumers must implement the same exact member-scoped
name admission in reviewed source before the executing graph is enabled.
All four Stage consumers and OpenBolt, PDK, Agent, Firefox, Camofox and
llama.cpp have passed independent parent acceptance of the scoped-input and
schema-2 source prerequisites. This is source/offline contract acceptance,
not native scheduling or production job-token permission acceptance. No
consumer check is bypassed here; specialized executor pins remain enforced.
Ordinary source publication never selects the build graph. A caller must supply
the explicit operator selection and complete pinned request described above.
Do not replay the previously accepted status fixtures as proof of those new
contracts, and do not use real candidate builds merely to test scheduling.

The compiler job writes, fsyncs and reopens `release-graph/request.json`,
`graph.yml` and `receipt.json`. The receipt binds their byte hashes and exact
source/pipeline/job, with execution explicitly not started. Existing CI retains
only successful publication. No previous job-local directory is overwritten.

`Run release graph` includes the generated artifact as the first config child.
Each ordinary `Freeze release inputs MEMBER` job waits only on predecessor
`Release node MEMBER` bridges. Each member bridge waits on its own freezer and
includes that exact job's `release-inputs/candidate.yml` as the second and final
config child. Its direct multi-project bridge starts the Stage/tool pipeline.
There is no config node pipeline or same-project multi-project edge. Independent
siblings can run concurrently. Every bridge requires success, uses
`strategy: mirror`, and disables caller pipeline-variable forwarding.

Each freezer acquires the exact compiler artifact by successful job ID and byte
hash, verifies its running required job identity in the graph child and the
compiler -> graph edge, then resolves successful predecessor graph/freezer ->
route child -> Stage/tool edges. The graph's input pipeline is shared but every
member's input job is distinct. Legacy/scoped ambiguity, sibling substitution,
changed job identity and old node-layer lineage refuse. Unrelated running
sibling freezers do not block a successful predecessor. Volatile runner/user
metadata is not identity. Parent-pipeline route compilation is admitted only
for the exact scoped freezer job name; ordinary parent jobs remain refused.

Existing discovery rejects failed, erased, moved, retried, ambiguous, tolerated
or incomplete producer resources, outgoing leaf triggers, changed artifacts
and wrong source/executor inputs. It binds actual immutable predecessor output
references, not mutable latest-success lookups.

Immediately before publication, a graph-specific guard reacquires the parent
lineage as well as the ordinary discovery/route checks. A retried graph-parent
bridge during result acquisition cannot escape leaf-only race checks. The
node then retains the ordinary expectations, discovery evidence, candidate
route and exact input receipt before the native candidate can start.

A failed predecessor cannot admit descendants. GitLab owns status propagation;
there is no polling loop, retry API, orphan build launcher or global queue in
the compiler. Ambiguous/failed work remains a native failed pipeline. A retry
requires deliberate existing CI/operator recovery; do not replay the entire
release to manufacture missing receipts or retry an unknown host operation.

## Final graph acceptance

The generated `Accept release graph` job depends on every rebuilt node. Green
bridges alone are insufficient. It reacquires all native producer/input/result
resources, reconstructs every selected member's expected bases from the graph's
seed pins plus its actual predecessor outputs, and verifies the original frozen
closure was changed only at that member's declared base slots.

The existing assembler independently verifies the exact executor job/receipt,
all rebuilt member outputs, unique producers, paired normal/debug images,
source/compatibility/root identities and changed resources across acquisition.
The graph reader also compares the assembler's complete outputs, raw input/result
hash selectors and stable inner native-edge observations with the earlier reads
used to reconstruct the descendant bases. A changed predecessor, a self-consistent
replacement input/result, or an inner bridge retry cannot substitute between
those two independently valid acquisitions. This is bounded read consistency,
not a server-side transaction or a lease on later artifacts.
Final graph lineage and original compiler bytes are read again. The job then
fsyncs and reopens `release-graph-acceptance/receipt.json`, retained on success.
The acceptance writer must itself be the unique running, required, unerased
`Accept release graph` job in that exact graph pipeline, bound to the caller's
job ID and the config source in both pipeline and commit observations. It is
reacquired immediately before publication; a missing, replaced, retried,
tolerated or completed writer refuses without publishing a receipt. Unrelated
sibling jobs and volatile display metadata do not affect this identity. The
receipt records `acceptance_job` alongside `graph_pipeline` for exact readback.
It includes the complete original graph, the assembled rebuilt subset and
explicit unbuilt consumer decisions. It is not an accepted complete release
including reused artifacts, an image existence/ISA/ABI certificate, an alias
promotion receipt or a host acceptance record.

### Check the same-release OS inventory offline

Freeze `selection.json` independently of the results. Use schema `1`, kind
`nest_os_selection`, one `release` and `sources` map shared by every graph,
and a `graphs` array. Each entry pairs the original native graph `request`
(including pinned external bases) with its complete `executor_receipt`.
Authenticate that selection and the executor receipts independently. Verify
in GitLab that each acceptance job succeeded for the intended pipeline and
revision, then retain its exact JSON artifact. Do not reconstruct the selection
from those artifacts or trust success fields in a supplied file.

```sh
python3 scripts/nest-release-os-inventory.py selection.json acceptances/*.json > inventory.json
```

Supply exactly one acceptance per graph, in any order. Use the output only
on exit zero. The validator checks the complete Stage 0–2 rebuild matrix,
including normal and debug predecessor bindings across graphs. It excludes
Cortex-A53 OS members but requires ARM32 and ARM64 graphs to share the same
`cortex-a53` executor receipt. Each executor architecture has its own canonical
receipt digest across all graphs. Matching images alone are insufficient:
the job, pipeline and build inputs must also match. A mixed release, changed
source map or missing acceptance fails the check.

`nest_os_inventory` records offline consistency only. It does not authenticate
jobs, inspect registry bytes, establish image compatibility or bootability,
or admit Stage 3, tools or a complete release manifest. It neither moves
aliases nor authorizes promotion or deployment.

## Source, access and rollback boundaries

Opt-in [expectations schema 2](nest-release-source-contract.md) separates the
config orchestration/input source from the exact executor build source. Schema
1 retains the same-source rule. Native graph lineage always binds the actual
config orchestration checkout; build plans/modules still come from the pinned
executor. This does not make old schema-1-only images or consumers support
schema 2, and does not enable the executing graph.

Initial compilation requires the actual clean `main` checkout at the graph's
Config source. Native children inherit their parent ref and SHA. Stage/tool
projects keep their own `main` routes and source checks even when Config uses
[the later-root exception](#later-config-roots). A changed downstream checkout
still fails closed. Never substitute an uninstalled feature branch.

Artifact acquisition uses only fixed allowlisted GitLab GETs. Local reads use
existing `glab` authentication; CI uses only its ephemeral job token with the
same fixed-origin, no-redirect transport for pipeline, job, bridge and compiler
artifact reads. Public project identity is independently read unauthenticated.
This replaces inherited CI paths that still invoked unauthenticated `glab`;
it does not relax lineage checks or prove native permission admission.
`READ_PIPELINES` is required for pipeline/bridge metadata and `READ_JOBS` for
job inventories/artifacts; no permission settings change here.
Production runner job-token access and all required
registry/private module/runner-local resources must be separately admitted;
no user token is injected to make an inaccessible CI boundary look successful.
Stage 3 trust policy is source-checked before graph publication and again by
the ordinary input publisher. No private identity bytes enter the graph.

Graph and node mode fields, including partial, false and whitespace values,
suppress ordinary executor build and deployment jobs. Test-stage selection
checks reject conflicting modes. Existing nonpublishing status fixtures reject
graph fields as conflicts and cannot launch an executing graph. Default human
and ordinary managed-delivery interfaces remain unchanged without graph fields.

Rollback omits graph fields and uses the existing exact input/discovery/route
interfaces. Preserve all published inputs/results/receipts and prior digests;
never relabel old outputs, erase useful failure evidence, promote aliases or
rebuild an old release from mutable source to approximate rollback.

Offline tests exercise actual CLI acquisition with fake glab, all architecture
selections, sibling dependency fanout, explicit reuse, Stage 3 placement,
malformed modes, source/resource/lineage failures, digest-named results,
readback/no-clobber and parent/result races.
Regression fixtures also change upstream output, reseal changed original input,
or retry an inner native bridge immediately before independent assembly. All
three must refuse before the graph acceptance receipt is published. These tests
do not enable executing graph compilation or prove native candidate acceptance.
Real GitLab merged-YAML dry runs
validate default isolation, whitespace guards, root/node source admission,
fixture conflicts and generated child job/needs/trigger syntax without creating
pipelines. These are not real candidate build/resource/host acceptance.

`GraphArtifactFlowTest` in `spec/files/nest_release_graph_test.py` additionally
carries the compiler function's emitted request and generated job variables
through separate disposable Git checkouts and real `--freeze-node` and
`--accept` subprocesses. The root freezer's actual projection becomes the
simulated Stage 0 input; its digest-named fixture result binds the descendant's
actual bases and projection. Final acceptance reopens both emitted inputs and
assembles those exact simulated outputs. Changed compiler bytes, a failed
predecessor and a self-consistent changed descendant policy refuse publication.
The compiler CLI also has a regression that emits the actual graph without
starting a pipeline; the cross-job test exercises its freezer and assembler.

These GitLab resources, executor receipts and leaf outputs are explicitly fake
and confined to the disposable test. The closed fake `glab` serves only fixture
GET replies. The test performs no image build, publication, host operation or
live job-token acquisition. Run it with `python3 spec/files/nest_release_graph_test.py`;
the existing release fixture CI job includes it. This closes an offline
cross-job artifact-flow gap, not live OS-build acceptance. Stage consumers'
existing status-only fixture cannot supply real output artifacts. Another
status-only topology run would add no useful coverage. Do not invent output
digests or launch OS builds merely to replace these fixtures with live receipts.

## Nonpublishing nested topology exercise

### Actual flattened freezer input observation

`RELEASE_GRAPH=verify-inputs` with the existing `RELEASE_GRAPH_FILE` selects a
bounded nonexecuting use of the actual compiler and scoped freezer. The request
uses the ordinary graph schema but must contain exactly one independent Stage 0
server `refresh` node. Predecessor graphs, other stages, multiple rebuilt members
and conflicting modes refuse before publication. The same API/web/trigger and
clean `main` source checks apply. This mode is not candidate graph enablement.

The real compiler retains `release-graph/request.json`, `graph.yml` and its
distinct `nest_release_graph_input_verification_publication` receipt, with exact
hashes and execution not started. Its first config child contains the actual
`Freeze release inputs MEMBER` job and artifact-backed `Release node MEMBER`
bridge. The freezer acquires the real compiler artifact and exact native
pipeline/job/bridge identities, including its active writer and prepublication
race checks. It then emits the existing `RELEASE_ROUTE=verify-inputs` projection
and second config child. Stage 0 receives only the existing input-observation
selection, never `RELEASE_CANDIDATE`; no result digest or predecessor output is
invented. All native bridge layers mirror failure and disable caller pipeline
variable forwarding.

No `Accept release graph` job is emitted: an input observation is not a member
result and cannot satisfy the assembler. Retain and independently reopen the
actual compiler, freezer, projection and Stage 0 observation artifacts after the
native run. The supported source and offline tests do not themselves prove live
job-token permissions. Even a successful live run covers only the independent
flattened freezer/compiler path; predecessor resolution, final graph acceptance,
failure propagation and distinct executor bootstrap remain separate obligations.
Do not replay a previously accepted standalone observation as proof of this path.
Omit graph selectors to roll back; preserve exact artifacts and prior executor
digests. No OS build, alias promotion or host operation is authorized by this mode.

#### Verified native scope and remaining admission

The existing nonexecuting run rooted at config pipeline 11988 traversed actual
config graph child 11989, artifact-backed route child 11990 and Stage 0 pipeline
11991. Independently reopened compiler job 50423, scoped freezer job 50425 and
input-observation job 50430 bind the original request, projection, source and
executor to that exact lineage. This proves the independent input path and its
actual native artifact/job-token access, not predecessor outputs or final release
acceptance.

The separate negative run rooted at config pipeline 12003 traversed graph child
12004, route child 12005 and Stage 0 pipeline 12006. Compiler job 50509 and scoped
freezer job 50511 succeeded. Required verifier job 50516 failed with exit 1;
all three required bridges and the root failed. No candidate job, final graph
acceptance job, outgoing leaf bridge or leaf output archive was present. Exact
compiler/freezer artifact bytes and their hashes, projected source and selected
immutable old executor were independently reopened. The leaf trace emits only
the generic Stage 0 refusal: it does not establish the precise internal failure
cause, even though the selected old parser independently rejects schema 2.
Keep this intentional failure as evidence, not a release fault to retry.

Neither run built a member output. They do not prove predecessor discovery,
final assembly, distinct old-executor/OpenBolt/successor bootstrap, multi-ISA
execution, production resource/ABI compatibility or any host lifecycle gate.
Candidate graph compilation is now available by explicit selection. Do not replay these accepted runs,
substitute observations for member results, invent output digests or launch a
real candidate build merely to fill an evidence gap.

### Status-only nesting fixture

After this source is installed at `main`, the existing status fixture also
accepts `NEST_DAG_FIXTURE=nested-stage1-pass` or `nested-stage1-fail` from API
or web pipelines. Do not combine it with any build, route, bootstrap, graph,
host or executor selector. False and whitespace conflict values also refuse.
Only the selection check, nested compiler and required artifact-backed bridge
are selected; ordinary tests, executor builds and deployments are suppressed.

The compiler retains and reopens `nested-dag-fixture/child.yml` and a receipt
bound to its actual checkout, pipeline, job and child bytes. Its native config
child includes the same reviewed local CI with only the fixed
`node-stage1-pass` or `node-stage1-fail` fixture mode. That child contains the
freezer job directly, not another same-project multi-project bridge. It
compiles the second and final artifact-backed route child with one Stage 1
bridge with the existing `RELEASE_DAG=true`, `RELEASE_VALIDATE_ONLY=true` and
exact pass/fail fixture outcome. Node modes accept `parent_pipeline` source
only, so the nesting terminates
rather than compiling another graph root or a third same-project child.
Every bridge uses `strategy: mirror`, forbids tolerated failure and disables
caller pipeline-variable forwarding. No API launcher or retry loop is used.

Read back the root -> config child/freezer -> route child -> Stage 1 leaf
resources and both compiler artifacts. Passing requires successful status at
every layer. The failing fixture deliberately fails its Stage 1 leaf and must
fail every bridge and root, with no builds, publications or host actions.
Retain that intentional failed pipeline as test evidence, not a broken release
or a reason to retry the leaf. A successful pipeline creation is not acceptance.

This is a bounded supported-topology/status exercise. It is not acceptance
of the candidate graph compiler. It does not execute its input discovery,
lineage guards, candidate jobs, executor bootstrap, resource access or ISA/ABI
checks, and must not be presented as those contracts' live acceptance. It
does not replace the remaining full program or separately approved host canary.
