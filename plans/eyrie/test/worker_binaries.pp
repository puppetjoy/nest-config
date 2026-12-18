# @summary Check or install the qualified ARM64 CSI pair without registration
plan nest::eyrie::test::worker_binaries (
  Enum['kite', 'eagle'] $worker,
  Boolean               $install = false,
) {
  $helper = 'nest/scripts/eyrie-worker-binaries'
  if $install {
    $stage = run_script($helper, $worker, 'Check idle worker and prepare private staging', {
      '_run_as'   => 'root',
      'arguments' => ['prepare', $worker],
    }).first.value['stdout'].chomp
    if $stage !~ /\A\/usr\/local\/lib\/eyrie-worker\/\.stage\.[a-zA-Z0-9]{10}\z/ {
      fail_plan('Invalid worker staging directory', 'nest/worker-binaries')
    }
    ['node', 'registrar'].each |String $binary| {
      upload_file("/modules/nest/build/eyrie-arm64/${binary}", "${stage}/${binary}", $worker, { '_run_as' => 'root' })
    }
    run_script($helper, $worker, 'Install only matching Stage1 binaries', {
      '_run_as'   => 'root',
      'arguments' => ['install', $worker, $stage],
    })
  }
  return run_script($helper, $worker, 'Verify inactive CSI pair', {
    '_run_as'   => 'root',
    'arguments' => ['verify', $worker],
  })
}
