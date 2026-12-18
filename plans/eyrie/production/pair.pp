# @summary Stage one idle worker from the inactive production controller without relaying plaintext keys
plan nest::eyrie::production::pair (
  Enum['kite', 'eagle'] $worker,
  String                $series,
) {
  if $series !~ /\A[0-9a-f]{32}\z/ {
    fail_plan('Invalid production series identifier', 'nest/production-pair')
  }
  run_plan('nest::eyrie::test::worker_binaries', 'worker' => $worker)
  $helper = 'nest/scripts/eyrie-volume-pair'
  $public = run_script($helper, $worker, 'Prepare an ephemeral worker key', {
    '_run_as'   => 'root',
    'arguments' => ['production', 'prepare', $worker, $series, 'none'],
  }).first.value['stdout'].chomp
  $sealed = run_script($helper, 'kestrel', 'Seal a new peer key and production publication on Kestrel', {
    '_run_as'   => 'root',
    'arguments' => ['production', 'seal', $worker, $series, $public],
  }).first.value['stdout'].chomp
  return run_script($helper, $worker, 'Stage the publication without registering the worker', {
    '_run_as'   => 'root',
    'arguments' => ['production', 'stage', $worker, $series, $sealed],
  }).first.value['stdout'].chomp
}
