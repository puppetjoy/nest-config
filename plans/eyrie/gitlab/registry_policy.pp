# @summary Check or restore the private GitLab Registry S3 grant on Kestrel
# @param scope Storage environment, independent of the standalone registry
# @param restore Install only when the bucket has no policy
plan nest::eyrie::gitlab::registry_policy (
  Enum['test', 'production'] $scope,
  Boolean                    $restore = false,
) {
  $binding = run_script('nest/scripts/registry_binding.rb', 'localhost', {
    'arguments' => [$scope],
  }).first['stdout'].strip.split(' ')
  $action = $restore ? { true => 'restore', false => 'check' }
  $result = run_script('nest/scripts/gitlab_registry_policy.py', 'kestrel', {
    '_run_as'   => 'root',
    'arguments' => [$scope, $binding[0], $binding[1], $action],
  })
  out::message($result.first['stdout'])
}
