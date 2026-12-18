# @summary Stage or retire one production worker keytab without starting GSS or the KDC
plan nest::eyrie::production::nfs_client (
  Enum['kite', 'eagle']     $worker,
  String                    $series,
  String                    $state_uid,
  String                    $state_guid,
  Enum['stage', 'retire']   $action,
) {
  if $series !~ /\A[0-9a-f]{32}\z/ or $state_uid !~ /\A[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}\z/ or $state_guid !~ /\A[1-9][0-9]{0,19}\z/ {
    fail_plan('Invalid production worker or state receipt', 'nest/production-nfs-client')
  }
  $helper = 'nest/scripts/eyrie-volume-nfs-client'
  if $action == 'stage' {
    $public = run_script($helper, $worker, 'Prepare a temporary NFS wrapping key', {
      '_run_as'   => 'root',
      'arguments' => ['production', 'prepare', $worker, $series, $state_uid, $state_guid, 'none'],
    }).first.value['stdout'].chomp
    $packet = run_script($helper, 'kestrel', 'Seal the worker principal from offline production state', {
      '_run_as'   => 'root',
      'arguments' => ['production', 'seal', $worker, $series, $state_uid, $state_guid, $public],
    }).first.value['stdout'].chomp
  } else {
    $packet = 'none'
  }
  return run_script($helper, $worker, 'Reconcile the inactive production NFS client', {
    '_run_as'   => 'root',
    'arguments' => ['production', $action, $worker, $series, $state_uid, $state_guid, $packet],
  }).first.value['stdout'].chomp
}
