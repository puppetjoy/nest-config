# @summary Control a privately staged single-claim TEST attachment series
plan nest::eyrie::test::series (
  Enum['kestrel', 'eagle', 'kite']          $host,
  Enum['check', 'start', 'status', 'drain'] $action     = 'check',
  String                                    $series     = 'none',
  String                                    $invocation = 'none',
) {
  return run_script('nest/scripts/eyrie-test-series', $host, 'Check or advance one TEST storage service', {
    '_run_as'   => 'root',
    'arguments' => [$host, $action, $series, $invocation],
  }).first.value['stdout'].chomp
}
