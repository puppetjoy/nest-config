# Retained production allocation. First initialization is explicit, never part of convergence.
class nest::host::kestrel::eyrie_s3_production {
  tag('eyrie_s3_production')

  file { '/srv/eyrie/s3-production':
    ensure => directory,
    owner  => 'root',
    group  => 'root',
    mode   => '0700',
  }

  file { '/usr/local/sbin/eyrie-s3-production-mount':
    ensure => file,
    owner  => 'root',
    group  => 'root',
    mode   => '0700',
    source => 'puppet:///modules/nest/scripts/eyrie-s3-production-mount',
    tag    => ['eyrie_object_runtime_production', 'eyrie_quota_guards'],
  }

  file { '/usr/local/sbin/eyrie-s3-production.py':
    ensure => file,
    owner  => 'root',
    group  => 'root',
    mode   => '0755',
    source => 'puppet:///modules/nest/scripts/eyrie-s3-production.py',
    tag    => ['eyrie_object_runtime_production', 'eyrie_quota_guards'],
  }

  systemd::manage_unit { 'eyrie-s3-production.service':
    unit_entry    => {
      'Description'       => 'Eyrie production object storage',
      'Requires'          => 'eyrie-storage.service',
      'Wants'             => 'network-online.target',
      'After'             => ['eyrie-storage.service', 'network-online.target'],
      'RequiresMountsFor' => ['/srv/eyrie', '/var/lib/containers'],
    },
    service_entry => {
      'Type'           => 'exec',
      'ExecStartPre'   => '/usr/local/sbin/eyrie-s3-production-mount',
      'ExecStart'      => '/usr/local/sbin/eyrie-s3-production.py',
      'ExecStop'       => '/usr/bin/podman stop -t 60 eyrie-s3-production',
      'Restart'        => 'always',
      'RestartSec'     => '30s',
      'TimeoutStopSec' => '90s',
      'LimitCORE'      => '0',
    },
    install_entry => { 'WantedBy' => 'multi-user.target' },
  }

  service { 'eyrie-s3-production':
    ensure  => running,
    enable  => true,
    require => [
      Service['eyrie-storage'],
      File['/srv/eyrie/s3-production'],
      File['/usr/local/sbin/eyrie-s3-production-mount'],
      File['/usr/local/sbin/eyrie-s3-production.py'],
      Systemd::Manage_unit['eyrie-s3-production.service'],
    ],
  }
}
