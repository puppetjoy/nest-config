# Retained TEST allocation. First initialization is explicit, never part of convergence.
class nest::host::kestrel::eyrie_s3_test {
  tag('eyrie_s3_test')

  file { '/srv/eyrie/s3-test':
    ensure => directory,
    owner  => 'root',
    group  => 'root',
    mode   => '0700',
    tag    => 'eyrie_s3_stage',
  }

  file { '/usr/local/sbin/eyrie-s3-test-mount':
    ensure => file,
    owner  => 'root',
    group  => 'root',
    mode   => '0700',
    source => 'puppet:///modules/nest/scripts/eyrie-s3-test-mount',
    tag    => 'eyrie_s3_stage',
  }

  file { '/usr/local/sbin/eyrie-s3-test.py':
    ensure => file,
    owner  => 'root',
    group  => 'root',
    mode   => '0755',
    source => 'puppet:///modules/nest/scripts/eyrie-s3-test.py',
    tag    => 'eyrie_s3_stage',
  }

  systemd::manage_unit { 'eyrie-s3-test.service':
    unit_entry    => {
      'Description'       => 'Eyrie TEST object storage',
      'Requires'          => 'eyrie-storage.service',
      'Wants'             => 'network-online.target',
      'After'             => ['eyrie-storage.service', 'network-online.target'],
      'RequiresMountsFor' => ['/srv/eyrie', '/var/lib/containers'],
    },
    service_entry => {
      'Type'           => 'exec',
      'ExecStartPre'   => '/usr/local/sbin/eyrie-s3-test-mount',
      'ExecStart'      => '/usr/local/sbin/eyrie-s3-test.py',
      'ExecStop'       => '/usr/bin/podman stop -t 60 eyrie-s3-test',
      'Restart'        => 'always',
      'RestartSec'     => '30s',
      'TimeoutStopSec' => '90s',
      'LimitCORE'      => '0',
    },
    install_entry => { 'WantedBy' => 'multi-user.target' },
  }

  service { 'eyrie-s3-test':
    ensure  => running,
    enable  => true,
    require => [
      Service['eyrie-storage'],
      File['/srv/eyrie/s3-test'],
      File['/usr/local/sbin/eyrie-s3-test-mount'],
      File['/usr/local/sbin/eyrie-s3-test.py'],
      Systemd::Manage_unit['eyrie-s3-test.service'],
    ],
  }
}
