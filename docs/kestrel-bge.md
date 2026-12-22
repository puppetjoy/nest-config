# Honcho embedding service on Kestrel

Keep `http://honcho-embeddings/v1` private. Kestrel listens on 172.22.4.3:18083
for cluster node addresses and local checks only. Both inference processes have
no network. The only external data path is the scheduler. Do not route callers
until `/health` returns ready after both warmups. `/metrics` reports counts,
not prompts. Watch pending work, failures, retries and speech waits alongside
`systemctl status bge{,-long,-short}` and the kernel GPU fault counters.

Retries of the same UTF-8 string share a pending inference or reuse its committed
result for up to a minute. This is logical reconciliation, not exactly-once GPU
execution. Encrypted local `/var/lib/bge` is private to the scheduler. Do not
export its database or include it in backups. Pending text expires after 59 s
and is removed on success. Recheck after a restart before retrying. Interactive
clients can set `X-Nest-Interactive: 1` for a short deadline; clients must drop
late context at their own turn boundary even if the HTTP call continues.

## Provision

Use an isolated copy of `scripts/bge-m3` on Owl. Provide llama.cpp archive
7b923e60af99239b876f33c192b736623ab573cf as `llama.tar.gz` and the original
Q8_0 weights as `bge.gguf`. Run `python3 -IB nest-vk.py --stage vk`, then
`python3 -IB shaders.py`, copy the Nest `/usr/include/spirv` tree under
`vk/include/`, and run `bash builder.sh cross-vk.sh c920 llama.tar.gz out2`
then `bash package.sh`. Never bypass the SDK, ELF or hash checks.

The private image is `registry.gitlab.joyfullee.me/nest/config/bge-m3@sha256:29fc117fbc513574d82d8a78fff64ec2f8447a2bd691f367f3cd69e402b63151`.
On a fresh host use Podman OCI export from the authenticated build host and
inventory Bolt file upload, verify archive checksum and load with Podman via
Bolt. Match the full image ID in `bge-worker.epp` before applying through
`nest::puppet::run`. Never install registry credentials in a unit. There is
no dependency on a registry, Owl or shared storage during service startup.

## Manual cutover rollback

The last Owl-serving configuration is `7d08603bcdbbc8ae36f996bc4cb09a40952f4f2b`
(Helm revision 9). `e09b0637d8fd3072ba15f90519a1ad858f536bda` restores the pod
without routing to it. Restore only `data/kubernetes/{app,service}/honcho-embeddings.yaml`
through reviewed changes and `bolt plan run nest::eyrie::ai::deploy_honcho_embeddings`.
Keep the model PVC. If qualification fails,
leave the Service unchanged. If a switched path fails, first restore the Owl
Deployment from that revision through the ordinary KubeCM embedding plan
with the current routing retained. Verify the Ready pod directly using a
synthetic singleton, then restore the original Service selector and port and
remove the external EndpointSlice through the same plan. Check EndpointSlices,
Honcho retrieval and ingestion, then drain Kestrel before stopping it. Revert
source through GitLab to match. Do not change Honcho, Qwen, indexes or storage;
never keep both backends in the serving endpoint set or auto-fail over.
