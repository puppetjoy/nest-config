# @summary Remove only the private inputs of a successfully drained TEST service
plan nest::eyrie::test::finish (
  Enum['kestrel', 'eagle', 'kite'] $host,
  String                           $series,
  String                           $invocation,
  String                           $state_uid  = 'none',
  String                           $state_guid = 'none',
) {
  return run_script('nest/scripts/eyrie-volume-finish', $host, 'Retire a drained TEST service', {
    '_run_as'   => 'root',
    'arguments' => ['test', $host, $series, $invocation, $state_uid, $state_guid],
  }).first.value['stdout'].chomp
}
