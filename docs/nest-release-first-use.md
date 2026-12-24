# First use without a retained release

When there is no admissible predecessor, keep [ordinary promotion](nest-release-publication.md)
closed. Legacy tags and directories supply rollback material only. They do not
establish provenance. Never construct a previous manifest or seed a pointer from them.

## Offline review

```sh
python3 scripts/nest-release-first-use.py --manifest manifest.json --plan first-use.json \
  --expectations-digest "$FROZEN_EXPECTATIONS_DIGEST" --absent-pointer "$AGREED_POINTER"
```

Supply the independently frozen expectations digest and agreed absolute pointer
path, not values derived from the proposed inventory. Only the two JSON inputs
are opened as data. Success prints a canonical plan digest for review, not a
promotion receipt. There is no apply mode. See `FirstUseTest` in
`spec/files/nest_release_promote_test.py` for a disconnected working example.

Use exactly these JSON fields. Digests use `sha256:` and 64 lowercase hex digits;
JSON object digests follow [manifest canonicalization](nest-release-manifest.md).
Evidence fields digest separately retained records, not credentials or host contents.

- `schema`: integer `1`; `kind`: `nest_release_first_use`; `manifest_digest`:
  digest of the complete validated manifest; `absent_pointer`: the agreed path
  required to be absent, **not** an observed absence.
- `aliases`: one row per OS image role. `member` is the member ID, `artifact`
  is `normal` or `debug` for Stage 0/1 and `image` for Stage 2. `new` is the
  exact candidate repository@digest; `old` is the same repository@digest of the
  pre-cutover image. `alias` explicitly names the production tag under
  `registry.gitlab.joyfullee.me/nest/`: `stage0:CPU`, `stage1/VARIANT:CPU`
  (insert `/debug` before the colon for debug), or `stage2/VARIANT:PLATFORM`.
  `retained` is a unique independent `rollback-…` tag in that repository;
  `retention_evidence` identifies the record tying that tag to `old` and its
  protection against deletion and garbage collection. No candidate, aggregate,
  executor or tool aliases. A manifest publishing tools is unsupported, not filtered.
- `snapshot`: one shared legacy export snapshot. `name` is
  `data/crypt/export/hosts@NAME`; `dataset_guid` and `snapshot_guid` are distinct
  positive decimal strings. `hold` names the protection; `evidence` identifies
  the record of identity, consistency, hold, coverage and recovery checks.
- `hosts`: one row per Stage 3 member, with `member` ID, exact `host`,
  `legacy_path` (`/nest/hosts/HOST` within the shared export), `boot_target`
  naming the retained boot choice, and unique `boot_evidence` identifying a
  host-specific record of that choice, root, kernel, modules, initramfs,
  firmware and recovery access. Both image and host inventories must be nonempty.

## Gates outside this check

1. Have Joy accept the legacy rollback boundary and separately authorize any
   preservation or storage work. Verify independent backups and recoverability.
   Verify snapshot GUIDs and hold, export mapping, host directories, nested
   mounts and consistency at capture. Confirm each old boot choice remains
   usable independently of the candidate. Open and verify every evidence record;
   the checker validates digest syntax, not truth, age or availability.
2. Reconcile frozen scope, native jobs, sources, executor and compatibility.
   Check every candidate root seal and content, image manifest bytes, platforms,
   layers and pullability. Confirm old tags and protected copies by digest.
   Obtain Joy's explicit promotion approval for this exact plan and candidate.
3. A separately reviewed and interruption-tested cutover is still required.
   Exclude concurrent writers, verify the pointer really is absent (including
   dangling links), and repeat all comparisons under exclusion. Journal intent
   before each move, compare immediately before writing and verify afterward.
   Recheck the whole set before creating the canonical pointer atomically last,
   without replacement. Stop on drift or uncertainty.
4. On interruption inspect the actual pointer, journal and every alias before
   retrying. If published, stop for explicit recovery review. If unpublished,
   leave old aliases alone; under authorized reversal restore only confirmed
   moves from `new` to `old` using the retained references. Stop on any third
   value. Verify the entire reverse map and absent pointer; preserve all holds.
   Rehearse partial failure and recovery before live use. Registry reversal
   does not restore hosts. Host rollout, reboot, interruption, destructive
   restore and Kestrel maintenance remain separate decisions.
