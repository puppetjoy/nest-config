# @summary Stage or retire offline TEST NFS inputs alongside a block admission
plan nest::eyrie::test::nfs_server (
  Enum['stage', 'retire'] $action,
  String                  $series,
  String                  $state_uid,
  String                  $state_guid,
  String                  $file_claim,
  String                  $file_uid,
  String                  $file_pv_uid,
  String                  $file_class_uid,
  Integer[16]             $ceiling_mib,
) {
  return run_script('nest/scripts/eyrie-volume-nfs-server', 'kestrel', 'Manage offline TEST NFS inputs', {
    '_run_as'   => 'root',
    'arguments' => ['test', $action, $series, $state_uid, $state_guid, $file_claim, $file_uid, $file_pv_uid, $file_class_uid, String($ceiling_mib)],
  }).first.value['stdout'].chomp
}
