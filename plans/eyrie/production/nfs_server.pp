# @summary Stage or retire offline production NFS inputs alongside a block admission
plan nest::eyrie::production::nfs_server (
  Enum['stage', 'retire'] $action,
  String                  $series,
  String                  $state_uid,
  String                  $state_guid,
  String                  $file_claim,
  String                  $file_uid,
  String                  $file_pv_uid,
  String                  $file_class_uid,
  Integer[16]             $ceiling_mib,
  Array[Struct[{
    'claim'       => String[1],
    'uid'         => String[1],
    'pv_uid'      => String[1],
    'ceiling_mib' => Integer[16],
  }], 0, 31]              $additional = [],
) {
  $extra = $additional.map |$file| {
    [$file['claim'], $file['uid'], $file['pv_uid'], String($file['ceiling_mib'])]
  }.flatten
  return run_script('nest/scripts/eyrie-volume-nfs-server', 'kestrel', 'Manage offline production NFS inputs', {
    '_run_as'   => 'root',
    'arguments' => ['production', $action, $series, $state_uid, $state_guid, $file_claim, $file_uid, $file_pv_uid, $file_class_uid, String($ceiling_mib)] + $extra,
  }).first.value['stdout'].chomp
}
