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

  file { '/opt/eyrie-s3/compiler.sh':
    ensure => file,
    source => 'puppet:///modules/nest/eyrie-s3/compiler.sh',
    mode   => '0755',
  }

  # Only upgrade the compiler in this disposable Stage1 tool container.
  exec { 'build_eyrie_s3_compiler':
    command     => '/bin/bash /opt/eyrie-s3/compiler.sh',
    environment => ['GOTOOLCHAIN=local'],
    require     => File['/opt/eyrie-s3/compiler.sh', '/opt/eyrie-s3/nest-go'],
    before      => Exec['build_eyrie_s3'],
    timeout     => 0,
  }

  exec { 'build_eyrie_s3':
    command     => '/bin/bash /opt/eyrie-s3/build.sh',
    environment => ['TMPDIR=/scratch'],
    require     => File['/opt/eyrie-s3/build.sh', '/opt/eyrie-s3/nest-go'],
    timeout     => 0,
  }
}
