class nest::service::kvm (
  Boolean $server = true,
) {
  if $facts['os']['family'] == 'Gentoo' {
    nest::lib::package { 'gui-apps/input-leap':
      ensure => installed,
      use    => '-gui',
    }

    if $server {
      firewalld_service { 'synergy':
        ensure => present,
        zone   => 'libvirt',
      }
    }
  }
}
