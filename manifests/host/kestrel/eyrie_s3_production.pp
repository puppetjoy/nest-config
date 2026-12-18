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
    source => 'puppet:///modules/nest/scripts/eyrie-s3-mount',
  }

  file { '/usr/local/sbin/eyrie-s3-production.py':
    ensure => file,
    owner  => 'root',
    group  => 'root',
    mode   => '0755',
    source => 'puppet:///modules/nest/scripts/eyrie-s3.py',
  }
}
