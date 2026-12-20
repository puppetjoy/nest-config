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

  file { '/usr/local/sbin/eyrie-recovery':
    ensure => file,
    owner  => 'root',
    group  => 'root',
    mode   => '0700',
    source => 'puppet:///modules/nest/scripts/eyrie-recovery.py',
  }

  file { '/etc/eyrie-recovery.pem':
    ensure => file,
    owner  => 'root',
    group  => 'root',
    mode   => '0644',
    source => 'puppet:///modules/nest/scripts/eyrie-recovery.pem',
  }

  systemd::unit_file { 'eyrie-recovery.timer':
    source => 'puppet:///modules/nest/scripts/eyrie-recovery.timer',
  }

  ['control-check', 'apiserver', 'controller-manager', 'scheduler', 'recovery'].each |String $role| {
    systemd::unit_file { "eyrie-${role}.service":
      source => "puppet:///modules/nest/scripts/eyrie-${role}.service",
    }
  }
}
