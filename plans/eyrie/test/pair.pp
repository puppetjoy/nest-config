# @summary Stage one idle worker from the inactive TEST controller without relaying plaintext keys
plan nest::eyrie::test::pair (
  Enum['kite', 'eagle'] $worker,
  String                $series,
) {
  if $series !~ /\A[0-9a-f]{32}\z/ {
    fail_plan('Invalid TEST series identifier', 'nest/test-pair')
  }
  run_plan('nest::eyrie::test::worker_binaries', 'worker' => $worker)
  $helper = 'nest/scripts/eyrie-volume-pair'
  $public = run_script($helper, $worker, 'Prepare an ephemeral worker key', {
    '_run_as'   => 'root',
    'arguments' => ['test', 'prepare', $worker, $series, 'none'],
  }).first.value['stdout'].chomp
  $sealed = run_script($helper, 'kestrel', 'Seal a new peer key and TEST publication on Kestrel', {
    '_run_as'   => 'root',
    'arguments' => ['test', 'seal', $worker, $series, $public],
  }).first.value['stdout'].chomp
  return run_script($helper, $worker, 'Stage the publication without registering the worker', {
    '_run_as'   => 'root',
    'arguments' => ['test', 'stage', $worker, $series, $sealed],
  }).first.value['stdout'].chomp
}
