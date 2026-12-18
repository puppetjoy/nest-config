# @summary Run paired TEST NFS services after staging; stop workers before Kestrel
plan nest::eyrie::test::nfs_service (
  Enum['kestrel', 'eagle', 'kite'] $host,
  Enum['start', 'status', 'stop']  $action,
  String                           $series,
  String                           $state_uid,
  String                           $state_guid,
  String                           $invocation = 'none',
) {
  return run_script('nest/scripts/eyrie-test-nfs-service', $host, 'Check or advance paired TEST NFS services', {
    '_run_as'   => 'root',
    'arguments' => [$host, $action, $series, $state_uid, $state_guid, $invocation],
  }).first.value['stdout'].chomp
}
