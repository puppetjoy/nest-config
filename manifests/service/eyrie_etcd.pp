# Prepare supervision only. Never create an empty database on convergence.
class nest::service::eyrie_etcd {
  group { 'eyrie-etcd':
    ensure => present,
    system => true,
  }

  user { 'eyrie-etcd':
    ensure     => present,
    system     => true,
    gid        => 'eyrie-etcd',
    home       => '/var/lib/eyrie-etcd',
    managehome => false,
    shell      => '/sbin/nologin',
    require    => Group['eyrie-etcd'],
  }

  file { '/etc/eyrie-control.sha256':
    ensure => file,
    owner  => 'root',
    group  => 'root',
    mode   => '0644',
    source => 'puppet:///modules/nest/scripts/eyrie-control.sha256',
  }

  systemd::unit_file { 'eyrie-etcd.service':
    source => 'puppet:///modules/nest/scripts/eyrie-etcd.service',
  }
}
