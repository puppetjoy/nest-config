# The storage service has no dependency on Kubernetes.
class nest::host::kestrel::eyrie_cosi_production {
  tag('eyrie_cosi_production')

  file { '/usr/local/sbin/eyrie-cosi-production.py':
    ensure => file,
    owner  => 'root',
    group  => 'root',
    mode   => '0700',
    source => 'puppet:///modules/nest/scripts/eyrie-cosi-production.py',
    tag    => 'eyrie_object_runtime_production',
  }

  systemd::manage_unit { 'eyrie-cosi-production.service':
    unit_entry    => {
      'Description' => 'Eyrie production bucket provisioning',
      'Wants'       => 'eyrie-s3-production.service',
      'After'       => 'eyrie-s3-production.service',
      'PartOf'      => 'eyrie-s3-production.service',
    },
    service_entry => {
      'Type'           => 'exec',
      'ExecStart'      => '/usr/local/sbin/eyrie-cosi-production.py',
      'Restart'        => 'always',
      'RestartSec'     => '30s',
      'KillMode'       => 'mixed',
      'TimeoutStopSec' => '90s',
      'LimitCORE'      => '0',
    },
    install_entry => { 'WantedBy' => 'multi-user.target' },
  }

  service { 'eyrie-cosi-production':
    ensure  => running,
    enable  => true,
    require => [
      Service['eyrie-s3-production'],
      File['/usr/local/sbin/eyrie-cosi-production.py'],
      Systemd::Manage_unit['eyrie-cosi-production.service'],
    ],
  }
}
