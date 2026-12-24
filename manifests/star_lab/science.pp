# Offline CPU experiments using Owl's existing Nest toolchain.
class nest::star_lab::science {
  if $facts['networking']['hostname'] != 'owl' {
    fail('The Star science profiles require Owl')
  }

  file { '/usr/local/bin/star-science':
    ensure => file,
    owner  => 'root',
    group  => 'root',
    mode   => '0755',
    source => 'puppet:///modules/nest/star_lab/science/star-science',
  }
}
