# @summary Run paired production NFS services after staging; stop workers before Kestrel
plan nest::eyrie::production::nfs_service (
  Enum['kestrel', 'eagle', 'kite']          $host,
  Enum['start', 'status', 'mount', 'stop']  $action,
  String                                    $series,
  String                                    $state_uid,
  String                                    $state_guid,
  String                                    $invocation = 'none',
  String                                    $pod_uid    = 'none',
  String                                    $file_uid   = 'none',
  String                                    $file_guid  = 'none',
) {
  return run_script('nest/scripts/eyrie-volume-nfs-service', $host, 'Check or advance paired production NFS services', {
    '_run_as'   => 'root',
    'arguments' => ['production', $host, $action, $series, $state_uid, $state_guid, $invocation, $pod_uid, $file_uid, $file_guid],
  }).first.value['stdout'].chomp
}
