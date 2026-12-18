# Render retained TEST Ceph configuration
#
# @param deploy Run or skip the deployment
# @param render_to Just render the template
plan nest::eyrie::test::deploy_ceph ( # lint:ignore:deploy_plan_boundary -- refuse activation of retained storage
  Boolean $deploy    = true,
  String  $render_to = '',
) {
  if $deploy and $render_to == '' {
    fail('TEST Ceph is recovery-only. Use inspect-storage for guarded recovery.')
  }

  run_plan('nest::kubernetes::deploy', {
    'service'   => 'ceph',
    'app'       => 'rook-ceph-cluster',
    'chart'     => 'rook-release/rook-ceph-cluster',
    'namespace' => 'test',
    'repo_url'  => 'https://charts.rook.io/release',
    'version'   => '1.20.3',
    'subcharts' => [
      {
        'service'  => 'ceph-monitoring',
        'app'      => 'kube-prometheus-stack',
        'chart'    => 'prometheus-community/kube-prometheus-stack',
        'repo_url' => 'https://prometheus-community.github.io/helm-charts',
        'version'  => '79.7.1',
      },
    ],
    'deploy'    => $deploy,
    'render_to' => $render_to,
  })
}
