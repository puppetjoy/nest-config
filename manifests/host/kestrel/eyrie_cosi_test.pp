# Synthetic claims only; the storage service has no dependency on Kubernetes.
class nest::host::kestrel::eyrie_cosi_test {
  tag('eyrie_cosi_test')

  file { '/usr/local/sbin/eyrie-cosi-test.py':
    ensure => file,
    owner  => 'root',
    group  => 'root',
    mode   => '0700',
    source => 'puppet:///modules/nest/scripts/eyrie-cosi-test.py',
  }

  systemd::manage_unit { 'eyrie-cosi-test.service':
    unit_entry    => {
      'Description' => 'Eyrie TEST bucket provisioning',
      'Wants'       => 'eyrie-s3-test.service',
      'After'       => 'eyrie-s3-test.service',
      'PartOf'      => 'eyrie-s3-test.service',
    },
    service_entry => {
      'Type'           => 'exec',
      'ExecStart'      => '/usr/local/sbin/eyrie-cosi-test.py',
      'Restart'        => 'always',
      'RestartSec'     => '30s',
      'KillMode'       => 'mixed',
      'TimeoutStopSec' => '90s',
      'LimitCORE'      => '0',
    },
    install_entry => { 'WantedBy' => 'multi-user.target' },
  }

  service { 'eyrie-cosi-test':
    ensure  => running,
    enable  => true,
    require => [
      Service['eyrie-s3-test'],
      File['/usr/local/sbin/eyrie-cosi-test.py'],
      Systemd::Manage_unit['eyrie-cosi-test.service'],
    ],
  }
}
