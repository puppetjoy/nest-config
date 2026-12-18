# @summary Open a production ledger and load a private admission without granting access
plan nest::eyrie::production::prepare (
  String $series,
  String $digest,
  String $state_uid,
  String $state_guid,
) {
  return run_script('nest/scripts/eyrie-volume-prepare', 'kestrel', 'Prepare the production ledger and controller inputs', {
    '_run_as'   => 'root',
    'arguments' => ['production', $series, $digest, $state_uid, $state_guid],
  }).first.value['stdout'].chomp
}
