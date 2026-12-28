# Offline CPU experiments using Owl's existing Nest toolchain.
class nest::tool::science {
  if $facts['networking']['hostname'] != 'owl' {
    fail('The CPU science profiles require Owl')
  }

  file { '/usr/local/bin/science-cpu':
    ensure => file,
    owner  => 'root',
    group  => 'root',
    mode   => '0755',
    source => 'puppet:///modules/nest/tool/science/science-cpu',
  }
}
