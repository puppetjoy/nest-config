# @summary Remove only the private inputs of a successfully drained production service
plan nest::eyrie::production::finish (
  Enum['kestrel', 'eagle', 'kite'] $host,
  String                           $series,
  String                           $invocation,
  String                           $state_uid  = 'none',
  String                           $state_guid = 'none',
) {
  return run_script('nest/scripts/eyrie-volume-finish', $host, 'Retire a drained production service', {
    '_run_as'   => 'root',
    'arguments' => ['production', $host, $series, $invocation, $state_uid, $state_guid],
  }).first.value['stdout'].chomp
}
