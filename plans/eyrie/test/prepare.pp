# @summary Open a TEST ledger and load a private admission without granting access
plan nest::eyrie::test::prepare (
  String $series,
  String $digest,
  String $state_uid,
  String $state_guid,
) {
  return run_script('nest/scripts/eyrie-test-prepare', 'kestrel', 'Prepare the TEST ledger and controller inputs', {
    '_run_as'   => 'root',
    'arguments' => [$series, $digest, $state_uid, $state_guid],
  }).first.value['stdout'].chomp
}
