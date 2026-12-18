# @summary Admit one parked production publication on Kestrel without starting any services
plan nest::eyrie::production::stage (
  String $series,
) {
  if $series !~ /\A[0-9a-f]{32}\z/ {
    fail_plan('Invalid production series identifier', 'nest/production-stage')
  }
  return run_script('nest/scripts/eyrie-volume-stage', 'kestrel', 'Verify the parked claim and stage its controller', {
    '_run_as'   => 'root',
    'arguments' => ['production', $series],
  }).first.value['stdout'].chomp
}
