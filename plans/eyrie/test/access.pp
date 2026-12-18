# @summary Render temporary controller RBAC for a single TEST volume without applying it
plan nest::eyrie::test::access (
  String $series,
  String $claim_uid,
  String $claim,
  String $pod,
) {
  return run_script('nest/scripts/eyrie-access', 'localhost', 'Render TEST attachment access', {
    'arguments' => ['test', $series, $claim_uid, $claim, $pod],
  }).first.value['stdout'].chomp
}
