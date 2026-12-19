# Backup a GitLab instance
#
# @see https://docs.gitlab.com/charts/backup-restore/backup/
#
# @param targets Backup host
# @param namespace Kubernetes namespace
# @param service Kubernetes service
# @param service_name Unused
plan nest::eyrie::gitlab::backup (
  TargetSpec       $targets      = 'eyrie-workstations',
  String           $namespace    = 'default',
  String           $service      = 'gitlab',
  Optional[String] $service_name = undef, # unused
  Boolean          $preflight    = false,
) {
  $hosts = get_targets($targets).map |$t| { $t.name }
  unless $namespace == 'default' and $service == 'gitlab' and $hosts == ['falcon'] {
    fail('GitLab backup requires production and the Falcon backup dataset')
  }

  $toolbox = ['kubectl', '-n', 'default', 'exec', 'deploy/gitlab-toolbox', '-c', 'toolbox', '--']
  $probe = @(PROBE)
    set -eu
    for bucket in "${LFS_BUCKET_NAME:?}" "${UPLOADS_BUCKET_NAME:?}" "${PACKAGES_BUCKET_NAME:?}" "${BACKUP_BUCKET_NAME:?}"; do
      s3cmd ls "s3://$bucket/" >/dev/null
    done
    printf '%s' "$BACKUP_BUCKET_NAME"
    | PROBE
  $bucket = run_command(($toolbox + ['sh', '-c', $probe]).shellquote, 'localhost', 'Check all Toolbox buckets').first.value['stdout'].strip
  if $bucket == 'bucket-b8f76091-ae70-406e-b989-64cc85d97ad0' {
    $binding = generate('/bin/sh', '-c', 'kubectl get secret -n roost-s3-production gitlab-backups -o json').parsejson
    $info = base64('decode', $binding['data']['BucketInfo']).parsejson['spec']
    $client = $info['secretS3']
    unless $info['bucketName'] == $bucket and $client['endpoint'] == 'https://172.22.4.3:19443' {
      fail('GitLab backup binding mismatch')
    }
    $access = $client['accessKeyID']
    $secret = $client['accessSecretKey']
    $ca = generate('/bin/sh', '-c', 'kubectl get secret -n default gitlab-roost-ca -o json').parsejson['data']['roost.crt']
  } elsif $bucket == 'gitlab-backups-061777e8-e3fc-4f55-9dc7-e7554f434773' {
    $legacy = nest::kubernetes::bucket_config('gitlab-backups', 'default')
    unless $legacy['BUCKET_NAME'] == $bucket and $legacy['BUCKET_HOST'] == 'objectstore.eyrie' {
      fail('GitLab legacy backup binding mismatch')
    }
    $access = $legacy['AWS_ACCESS_KEY_ID']
    $secret = $legacy['AWS_SECRET_ACCESS_KEY']
    $ca = ''
  } else {
    fail('Unknown Toolbox backup bucket')
  }
  $rails = generate('/bin/sh', '-c', 'kubectl get secret -n default gitlab-rails-secret -o json').parsejson['data']['secrets.yml']
  if empty($access) or empty($secret) or empty($rails) {
    fail('Missing backup credentials')
  }
  $options = {
    'bucket'  => $bucket,
    'ca'      => $ca,
    'access'  => $access,
    'secret'  => $secret,
    'rails'   => $rails,
    '_run_as' => 'root',
  }
  run_task('nest::gitlab_publish', 'falcon', $options + {
    'preflight' => true,
    'digest'    => '',
    'name'      => '',
  })
  if $preflight {
    return 'Toolbox and backup binding verified'
  }

  # Leave the tar until the next capture. Only the receipt crosses the API.
  $capture = @(CAPTURE)
    set -eu
    test "$BACKUP_BUCKET_NAME" = "$1"
    cd /srv/gitlab/tmp
    exec 9>.nest-backup-lock
    flock -n 9
    # A timed-out exec can leave an older producer in this container.
    running=$(ps -eo comm=)
    if printf '%s\n' "$running" | grep -Eq '^(s3cmd|backup-utility)$'; then exit 75; fi
    id="$(date +%s_%Y_%m_%d)_$(cat /srv/gitlab/VERSION)"
    backup-utility -t "$id" --skip-cleanup --skip artifacts --skip registry --skip external_diffs --skip terraform_state --skip pages --skip ci_secure_files --skip agent_plan_content --skip ci_catalog_bundles >&2
    cd backup_tars
    sha256sum "${id}_gitlab_backup.tar"
    | CAPTURE
  $command = ($toolbox + ['sh', '-c', $capture, 'gitlab-backup', $bucket]).shellquote
  $receipt = run_command($command, 'localhost', 'Create and hash GitLab archive').first.value['stdout'].strip.split(/ +/)
  unless $receipt.length == 2 {
    fail('Missing Toolbox backup receipt')
  }
  return run_task('nest::gitlab_publish', 'falcon', $options + {
    'preflight' => false,
    'digest'    => $receipt[0],
    'name'      => $receipt[1],
  })
}
