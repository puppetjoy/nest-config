# @summary Preview, create or retire one parked production controller grant by identity
plan nest::eyrie::production::permissions (
  String                               $series,
  String                               $claim_uid,
  String                               $claim,
  String                               $pod,
  String                               $cluster_uid,
  String                               $pv_uid,
  Enum['preview', 'grant', 'retire']   $action      = 'preview',
  String                               $receipt     = 'none',
  String                               $file_claim  = 'none',
  String                               $file_uid    = 'none',
  String                               $file_pv_uid = 'none',
  Array[Struct[{
    'namespace'   => Enum['default', 'joyride', 'test'],
    'claim_uid'   => String[1],
    'claim'       => String[1],
    'pv_uid'      => String[1],
    'pod'         => String[1],
    'file_claim'  => String[1],
    'file_uid'    => String[1],
    'file_pv_uid' => String[1],
  }], 0, 31]                           $additional  = [],
) {
  $extra = $additional.map |$member| {
    [$member['namespace'], $member['claim_uid'], $member['claim'], $member['pv_uid'], $member['pod'],
      $member['file_claim'], $member['file_uid'], $member['file_pv_uid']]
  }.flatten
  return run_script('nest/scripts/eyrie-access', 'localhost', 'Manage parked production attachment access', {
    'arguments' => ['production', $series, $claim_uid, $claim, $pod, $action, $cluster_uid, $pv_uid, $receipt,
                    $file_claim, $file_uid, $file_pv_uid] + $extra,
  }).first.value['stdout'].chomp
}
