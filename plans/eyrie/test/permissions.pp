# @summary Preview, create or retire one parked TEST controller grant by identity
plan nest::eyrie::test::permissions (
  String                               $series,
  String                               $claim_uid,
  String                               $claim,
  String                               $pod,
  String                               $cluster_uid,
  String                               $pv_uid,
  Enum['preview', 'grant', 'retire']   $action  = 'preview',
  String                               $receipt = 'none',
) {
  return run_script('nest/scripts/eyrie-test-access', 'localhost', 'Manage parked TEST attachment access', {
    'arguments' => [$series, $claim_uid, $claim, $pod, $action, $cluster_uid, $pv_uid, $receipt],
  }).first.value['stdout'].chomp
}
