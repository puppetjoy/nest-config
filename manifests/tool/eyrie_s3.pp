# Build the standalone object store and its separate COSI driver.
class nest::tool::eyrie_s3 {
  file { '/opt/eyrie-s3':
    ensure => directory,
    mode   => '0755',
  }

  file { '/opt/eyrie-s3/nest-go':
    ensure => file,
    source => 'puppet:///modules/nest/build/nest-go',
    mode   => '0755',
  }

  file { '/opt/eyrie-s3/build.sh':
    ensure => file,
    source => 'puppet:///modules/nest/eyrie-s3/build.sh',
    mode   => '0755',
  }

  # Build only inside the disposable Stage1 tool container.
  exec { 'build_eyrie_s3':
    command     => '/bin/bash /opt/eyrie-s3/build.sh',
    environment => ['TMPDIR=/scratch'],
    require     => File['/opt/eyrie-s3/build.sh', '/opt/eyrie-s3/nest-go'],
    timeout     => 0,
  }
}
