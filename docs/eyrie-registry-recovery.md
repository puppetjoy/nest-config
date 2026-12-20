# Restoring registry.eyrie bucket access

Keep Distribution writers and garbage collection stopped during a restore.
Recover the matching SeaweedFS data, filer metadata (including bucket policy),
IAM state and COSI objects together. Do not issue new claims or treat an
empty replacement bucket as a restore. Keep the old endpoint fenced.

## Bind the recovered identity

Use `registry` in `roost-s3-test` or `roost-s3-production`, **not** the
[GitLab Registry](gitlab-registry-recovery.md) `gitlab-registry` claim. Match the bucket name and HTTPS endpoint in the
registry Secret's BucketInfo against `manifests/service/registry.pp` and
the recovered inventory. Match the BucketAccess UID against the recovery
record. Require `status.accessGranted` and `status.accountID` equal to
`ba-` followed by that UID. Keep credentials local; neither secret key nor
access key ID is the principal in the policy.

## Check the policy before starting Distribution

Distribution sends `x-amz-acl: private` on ordinary writes and multipart
initiation. SeaweedFS 4.58 checks multipart initiation separately. The
standard COSI grant alone can therefore pass a simple PUT but fail pushes.
The following is the complete additional bucket policy. Substitute the
verified account ID and physical bucket name, not Kubernetes resource names.

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "DistributionPrivateObjects",
      "Effect": "Allow",
      "Principal": {"AWS": "arn:aws:iam::000000000000:user/${accountID}"},
      "Action": ["s3:PutObjectAcl", "s3:CreateMultipartUpload"],
      "Resource": "arn:aws:s3:::${bucketName}/docker/registry/v2/*",
      "Condition": {"StringEquals": {"s3:x-amz-acl": "private"}}
    }
  ]
}
```

On Kestrel use the matching instance's local administrator and pinned TLS
trust to read `GetBucketPolicy`. Compare parsed JSON. If it matches, leave
it alone. If the service explicitly reports `NoSuchBucketPolicy` on the
verified restored bucket, restore the substituted policy with `PutBucketPolicy`
and read it back. Stop on a different policy, missing bucket, ambiguous
response or identity mismatch. Never grant the application administrator
access. This policy adds permissions; it does not restrict existing COSI grants.

Exercise TEST first. With the scoped client, PUT a unique disposable object
with the private ACL under `docker/registry/v2/`, compare GET bytes and remove
only that probe. Require the same private ACL request outside the prefix to
return AccessDenied. Initiate a private multipart upload under the prefix
and abort only the returned probe upload ID. Repeat in the restored scope.
Before reopening client traffic, verify an existing manifest and its blobs
by digest and push and pull a new blob through the authenticated registry.
Keep garbage collection separate from recovery.
