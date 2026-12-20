# @summary Guard or inspect only the infrastructure test mirrors
#
# @param action Explicit lifecycle action; never changes Joyride TEST
plan nest::eyrie::test::infrastructure (
  Enum['guard', 'status'] $action  = 'status',
  Boolean                 $enabled = true,
) {
  if $enabled {
    if $action == 'guard' {
      fail('Bulk TEST wake retired. Use a scoped deployment with storage and writer isolation.')
    }
    $report = run_script('nest/scripts/infrastructure_test.py', 'localhost', "${action} infrastructure test mirrors", {
      'arguments' => [$action],
    })
    out::message($report.first['stdout'])
  }
}
