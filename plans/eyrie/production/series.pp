# @summary Control a privately staged single-claim production attachment series
plan nest::eyrie::production::series (
  Enum['kestrel', 'eagle', 'kite']          $host,
  Enum['check', 'start', 'status', 'drain'] $action     = 'check',
  String                                    $series     = 'none',
  String                                    $invocation = 'none',
) {
  return run_script('nest/scripts/eyrie-volume-series', $host, 'Check or advance one production storage service', {
    '_run_as'   => 'root',
    'arguments' => ['production', $host, $action, $series, $invocation],
  }).first.value['stdout'].chomp
}
