# @summary Admit one parked TEST publication on Kestrel without starting any services
plan nest::eyrie::test::stage (
  String $series,
) {
  if $series !~ /\A[0-9a-f]{32}\z/ {
    fail_plan('Invalid TEST series identifier', 'nest/test-stage')
  }
  return run_script('nest/scripts/eyrie-volume-stage', 'kestrel', 'Verify the parked claim and stage its controller', {
    '_run_as'   => 'root',
    'arguments' => ['test', $series],
  }).first.value['stdout'].chomp
}
