# @summary Open or close only the installed standalone TEST registry
# @param action Requested publication window state
plan nest::eyrie::registry::test_window (
  Enum['open', 'close'] $action,
) {
  if $action == 'open' {
    run_script('nest/scripts/registry_binding.rb', 'localhost', {
      'arguments' => ['standalone'],
    })
  }
  $services = $action ? {
    'open'  => ['registry-auth', 'registry'],
    'close' => ['registry', 'registry-auth'],
  }
  $count = $action ? { 'open' => '1', 'close' => '0' }
  $services.each |$service| {
    $target = "deployment/${service}"
    run_command("kubectl -n test scale ${target} --replicas=${count}", 'localhost')
    run_command("kubectl -n test rollout status ${target} --timeout=180s", 'localhost')
  }
}
