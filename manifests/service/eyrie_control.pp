# Install the boot target without enabling or starting it.
class nest::service::eyrie_control {
  include nest::service::eyrie_etcd
  include nest::service::eyrie_egress

  systemd::unit_file { 'eyrie-control.target':
    source => 'puppet:///modules/nest/scripts/eyrie-control.target',
  }

  file { '/usr/local/sbin/eyrie-control-check':
    ensure => file,
    owner  => 'root',
    group  => 'root',
    mode   => '0755',
    source => 'puppet:///modules/nest/scripts/eyrie-control-check.py',
  }

  ['control-check', 'apiserver', 'controller-manager', 'scheduler'].each |String $role| {
    systemd::unit_file { "eyrie-${role}.service":
      source => "puppet:///modules/nest/scripts/eyrie-${role}.service",
    }
  }
}
