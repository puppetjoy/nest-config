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
) {
  return run_script('nest/scripts/eyrie-access', 'localhost', 'Manage parked production attachment access', {
    'arguments' => ['production', $series, $claim_uid, $claim, $pod, $action, $cluster_uid, $pv_uid, $receipt,
                    $file_claim, $file_uid, $file_pv_uid],
  }).first.value['stdout'].chomp
}
