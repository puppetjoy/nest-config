# Build one versioned toolset for separate standalone control services.
class nest::tool::eyrie_control {
  file { '/opt/eyrie-control':
    ensure => directory,
    mode   => '0755',
  }

  file { '/opt/eyrie-control/nest-go':
    ensure => file,
    source => 'puppet:///modules/nest/build/nest-go',
    mode   => '0755',
  }

  file { '/opt/eyrie-control/build.sh':
    ensure => file,
    source => 'puppet:///modules/nest/eyrie-control/build.sh',
    mode   => '0755',
  }

  # Always verify a complete set on a fresh build or an interrupted retry.
  exec { 'build_eyrie_control':
    command     => '/bin/bash /opt/eyrie-control/build.sh',
    environment => ['TMPDIR=/scratch'],
    require     => File['/opt/eyrie-control/build.sh', '/opt/eyrie-control/nest-go'],
    timeout     => 0,
  }
}
