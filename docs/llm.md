# Local inference on Owl

Use `https://llm.eyrie/v1` and the case-sensitive model `Qwen4-35B-A3B`.
Beryl uses `custom:llm` with a 262144-token context and a 4096-token
output cap. Honcho API and deriver use `http://llm-honcho/v1` in `ai`;
the adapter reserves one of two sessions for interactive use by limiting Honcho to one request and forwards to `http://llm:80`.
Embeddings use a separate BGE-M3 service.

Deploy with `bolt plan run nest::eyrie::ai::deploy_llm` after checking
`/metrics` for processing and deferred requests. Gufo uses Recreate, two
sessions, native MTP, an 8 GiB RAM cache and a 2048-token reasoning budget.
Check `/health`, `/v1/models` and a real chat completion after rollout.

Storage has an independent lifecycle. The `llama-qwen` Helm release owns
only storage and registry metadata, not a server. Its `llm-storage` app
retains both original PVCs. Gufo mounts `llama-qwen-gufo`; leave the
older `llama-qwen-cache` unmounted. Do not uninstall or roll back the
storage release to deploy inference. An old revision could start a second
model on the same GPU.
