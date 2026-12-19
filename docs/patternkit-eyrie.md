# Pattern Kit on Eyrie

`https://patternkit.eyrie` is the canonical daily Pattern Kit Studio entrypoint.
It runs a compatible Pattern Kit and Atelier pair from a concrete, read-only
staged directory on Owl. Studio alone mounts the existing writable profile
directories from the authoring checkouts. Collaborative sessions remain on the
`patternkit-sessions` PVC; the workbench is a separate deployment. Updating an
authoring checkout does not advance the staged release.

The source status bar above Studio shows each checkout's branch, abbreviated
revision, and dirty state. The machine-readable equivalent is
`/__patternkit/status`. The deployment refuses to start when either checkout is
not at the selected compatible revision tuple.

Both user-facing endpoints use the `Pattern Kit Eyrie` public GitLab OAuth/PKCE
application. The in-pod proxy strips caller-supplied identity headers and passes
only the authenticated GitLab username to Studio. The pod has no Git private
key, token, credential helper, or registry credential mounted into either source
checkout.

Any account accepted by the private GitLab instance is authorized; there is no
second Pattern Kit-specific user or group allowlist.

## Workbench isolation

`https://patternkit-workbench.eyrie` is a supplementary persistent Firefox/Kasm
workbench. It has its own Deployment, PVC, browser profile, OAuth session, bridge
state, labels, and Service. It does not mount or reuse the `browser.eyrie` PVC,
tabs, cookies, CDP ingress, or secure-browser transient target file. The ordinary
proxy still permits only `patternkit.eyrie` and the GitLab OAuth origin. Egress
is restricted to DNS, that proxy and a dedicated TLS CONNECT service. The latter
accepts only the Workbench pod, a separate route capability and the exact vault
authority on port 443. It never terminates the inner TLS session. Update its
NetworkPolicy with the gateway addresses if the vault moves.

The desktop requires the configured GitLab owner ID. Workbench alone appends
trusted JavaScript to Firefox AutoConfig (not sandboxed preference code). It
selects the isolated proxy only for direct requests from the active signed
Bitwarden extension, checking both Firefox principals, not headers. Other
extensions are blocked. The pinned browser image supplies the same signed XPI
as the secure browser. Do not widen the ordinary proxy or enable system access
on the automation listener. Recheck the filter in disposable Firefox on upgrades.

In the extension choose self-hosted `https://vault.thesatelliteoflove.net`.
Settings and encrypted local state live on the profile PVC; leave timeout action
on Lock. Unlock, provider reauthentication, Workbench login, Studio login and
explicit tab sharing are separate. Expiry or revocation can require login again.

On phones, tap a field and tap the keyboard icon. Tap the same icon once
to reopen after system dismissal. The remote display has no editable-target
signal. Swipe to scroll; hold briefly before dragging on a canvas.

Kasm resizes the remote desktop in CSS pixels. Workbench AutoConfig relaxes
Firefox’s main window minimum so a narrow desktop does not clip a wider page.
Keyboard occlusion shifts the last tap into view without resizing an extension
popup. When upgrading the image, verify the pinned Kasm UI, X geometry and
Firefox `innerWidth` on a disposable profile, not just the displayed canvas.

A fresh or restarted workbench opens a local page with one visible action:
`Open and share Pattern Kit Studio`. That action creates a nonce in the visible
Pattern Kit URL and records the active Firefox target ID plus browser process
generation before redirecting that same tab. The private bridge reports a binding
only while the exact target remains active, its URL contains that nonce, and the
browser generation still matches. A browser restart, tab switch, origin change,
or stale context therefore fails closed as `explicit-share-required`; URL order
and last nonblank context are never accepted as proof.

The bridge is cluster-private on `service/patternkit-workbench:8766`. Its visible
landing and share action are loopback-only, while remote status requires a
constant-time checked bearer from the Pattern Kit secret. Nest installs the
native `patternkit-session` Hermes plugin only in Star's profile plugin
directory on owl, and enables it only in Star's managed config. Its availability
check fails closed unless the exact runtime profile is `star` and the managed
broker socket is present. The plugin has no Kubernetes client or bridge
credential. A root-owned fixed-function broker holds the dedicated eyaml-backed
credential, limits routes and queries, verifies the calling gateway process in the
`hermes-gateway.service` cgroup, and forwards only through a loopback
port-forward to the dedicated workbench Service. The credential is distinct
from the synthetic smoke credential and stays out of Star's environment, tool
results, and command arguments.

The Star tool surface provides binding/status, redacted semantic snapshot,
canvas-only PNG evidence, bounded structured diagnostics, visible control-lease
acquire/release/handoff, and controlled click/type/key operations. Every attach
revalidates active target ID, browser generation, exact origin, and visible
share nonce plus the one session named in that visible URL. Mutations additionally
require Star to hold the supported Studio control lease and supply the exact
current session revision. Selectors are
literal DOM IDs and source/Git/export/profile/credential/private-measurement
controls are refused. There is no raw JavaScript, arbitrary URL, browser storage,
cookie, credential, source-write, or Git operation in the plugin schema.

Studio's OAuth proxy accepts the exact bridge credential as the fixed actor
`star`, strips that credential before forwarding, and continues to strip all
caller-supplied identity headers. Bridge-to-Studio API traffic is forced through
the hostname-aware workbench egress proxy. Semantic evidence uses Studio's
supported redacted diagnostic-capture API, and visual evidence clips to the
render canvas; private measurements therefore do not enter ordinary tool logs
or evidence artifacts. Browser diagnostics expose only allowlisted operational
words and redact arbitrary literals, numbers, URLs, identifiers, and sensitive
terms. For browser control, the bridge installs a bounded BiDi intercept only
for Studio's collaborative-state POST, injects Star's credential at the network
boundary, and requires the exact successful response plus post-action
lease/revision state before reporting success. Direct render actions remain
inspect-only because Studio's render API does not atomically enforce the
collaboration lease and expected revision. The bridge never forwards Star's
identity to another origin or to render, source, profile, or Git operations.

## Deployment and verification

### Stage and verify a paired source update

Review source changes in ordinary GitLab MRs in the owning repository.
Pattern Kit runs its pytest job there; Atelier runs its full suite and the
compatibility verifier against the declared Pattern Kit revision. Keep
resulting-main validation. Atelier CI against the declared revision does not
qualify a different pair of revisions for Studio.

First compare each remote `main` with its mounted revision. If the only
differences are CI configuration, leave the healthy pair serving; a new SHA
alone is not a reason to recreate Studio. When runtime inputs change, stage
and verify both exact revisions together using the procedure below.

Do not advance the two live development checkouts separately as a release
mechanism. Use the authenticated Git remotes from Owl to clone both `main`
branches into a fresh, private sibling staging directory. Compare both resolved
heads with the intended GitLab revisions. Do not copy credentials, local
changes, or private profile data from the development checkouts. In the staged
Pattern Kit checkout, build dependencies with the distribution Python and
`UV_PYTHON_DOWNLOADS=never uv sync --locked --no-install-project --no-dev --python /usr/bin/python3.13`.

Use the exact deployed image, with networking disabled and the entire staged
pair mounted read-only, to check both HEADs, refuse `.git-credentials` in either
checkout, import Studio with `python -B` from the staged virtual environment, and
run Atelier's `scripts/verify_patternkit_compatibility.py` with the staged
Pattern Kit root and exact revision. Allow ephemeral writable `/tmp` for the
verifier. Only after these checks pass, rename the staging directory to a new,
concrete pair directory on the same filesystem, and repeat the checks at that
path. Never replace an existing pair directory or a live selector in this
step. Keep Git access on the host; there is no pod-side clone.

The Studio mount configuration can be rendered with a concrete pair root. Do
not use a mutable symlink as the hostPath: kubelet must present the same source
pair to the verifier, Studio, and proxy when each starts. Preserve the existing
writable `profiles/` paths in Studio, not in the proxy, and leave the existing
session PVC and workbench untouched. Staging alone does not deploy the pair.
The authoring-checkout smoke CronJob below is not for the staged deployment.

To render a reviewed pair without applying it, pass both full revisions as
`preview_pair=<patternkit-sha>-<atelier-sha>` to `deploy_patternkit` together
with `render_to=build/<private-dir>/patternkit.yaml`. The output expects a
concrete directory `/var/lib/patternkit/source-pairs/<patternkit-sha>-<atelier-sha>`
on Owl; rendering neither creates nor validates that host directory. This
preview does not make the staged pair eligible for live deployment. Keep the
render directory private because the output contains Kubernetes Secrets.

After staging the pair at that concrete path on Owl, run `bolt plan run
nest::eyrie::ai::check_patternkit_pair pair=<patternkit-sha>-<atelier-sha>
image=<pinned-runtime-image>` using the digest from the candidate render.
This requires the image to be present in the invoking user's Podman store;
it does not pull an image, stage files, or deploy Studio. It checks both clean
Git roots and runs the compatibility verifier with read-only source mounts
and no network. A missing or rejected pair leaves the existing deployment
untouched.

To verify the deploy path without applying it, pass `staged_pair` and
`staged_image` to `deploy_patternkit` with `render_to` set. Unlike `preview_pair`,
this runs the Owl host preflight. Both the preflight and the catalog image
match must pass. Omitting `render_to` on this path requests a live rollout;
use it only for a scoped Studio rollout. Omitting both pair arguments keeps
the original pinned deployment path available for rollback. Do not run the
authoring-checkout smoke CronJob against a staged-pair deployment.

### Roll out Studio or restore the authoring mounts

From a worktree of the published Nest Config revision, use the verified pair
and image with the existing `deploy_patternkit` plan. First render the exact
candidate and check it against installed Helm intent and live templates: only
Studio should change. Once the Studio-only restart is in scope, invoke the
same arguments without `render_to`. No Nest Config commit or compiler
publication is needed to select a new application pair.

```sh
./bin/bolt-wrapper plan run nest::eyrie::ai::deploy_patternkit \
  "staged_pair=$pair" "staged_image=$image" --stream
```

Here `$pair` is the two verified full SHAs separated by a hyphen, and `$image`
is the pinned runtime image from the reviewed render. For later releases,
prefer rolling back to a previously verified staged pair with these same
arguments rather than switching back to the authoring mounts.

Verify Studio Ready, init acceptance of both revisions, the concrete mounted
pair, internal `/api/health`, and the expected HTTPS sign-in redirect. Check
that workbench and egress generations and profile/session mounts are unchanged.
Studio uses Recreate; clients may need to sign in again after the restart.

For a read-only check of an already-Ready Studio pod, run:

```sh
kubectl -n ai exec deployment/patternkit -c studio -- sh -ec '
  for checkout in /home/joy/projects/patternkit /home/joy/projects/patternkit-atelier; do
    GIT_OPTIONAL_LOCKS=0 git -C "$checkout" rev-parse HEAD
  done
'
health=$(kubectl -n ai exec deployment/patternkit -c studio -- \
  curl -fsS --max-time 5 http://127.0.0.1:8765/api/health) || exit 1
printf '%s\n' "$health" | jq -ce '{status, collaboration}'
kubectl -n ai get pvc patternkit-sessions -o jsonpath='{.status.phase}{"\n"}'
curl -sS --max-time 5 -o /dev/null -w '%{http_code}\n' https://patternkit.eyrie/
```

The revisions are printed in Studio, then Atelier order. Compare both against
the selected pair; expect `status: ok`, collaboration enabled, a `Bound`
claim, and HTTP 302 for an unauthenticated request. These reads do not test a
new OAuth login or a session write. Do not run the disruptive CronJob for this
check.

For rollback to the original authoring mounts, verify both development
checkouts without advancing them. The pods intentionally have no Git
credentials and fail their revision init gate rather than updating source
themselves. Confirm Pattern Kit is at
`2717eca2ea84863d2cafb179dcc74e097b9829cd` and Atelier is at
`986befb94bc941fcaeebdd3e35d28b96453888bd` before applying the workload.

```sh
./bin/bolt-wrapper plan run nest::eyrie::ai::deploy_patternkit --stream
```

The suspended `patternkit-smoke-test` CronJob is for the original authoring
mounts only. It is intentionally disruptive. It verifies unauthenticated GitLab redirects,
synthetic authenticated Studio and Atelier catalog access, exact revision
parity, and refusal of synthetic desktop access without loading or printing
private profiles or measurements. It opens an authenticated event stream, touches
`studio.py` without changing its contents, and requires that stream to close and
recover within seconds as behavioral proof of hot reload. Its namespace Role can
only get, watch, and patch the named Pattern Kit Deployment; it changes one pod
template annotation to exercise a Recreate rollout, then proves that the
sanitized PVC-backed collaboration session retains the same `created_at` value.
The smoke also runs the bridge's fail-closed lifecycle contract for restart, tab
switch, copied URL, stale target, duplicate nonce, and wrong-origin cases.

```sh
kubectl -n ai create job --from=cronjob/patternkit-smoke-test \
  patternkit-smoke-test-$(date +%s)
```
