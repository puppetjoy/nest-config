# Static units only. No cluster credentials, enablement or activation.
class nest::service::eyrie_control {
  include nest::service::eyrie_etcd
  include nest::service::eyrie_egress

  ['apiserver', 'controller-manager', 'scheduler'].each |String $role| {
    systemd::unit_file { "eyrie-${role}.service":
      source => "puppet:///modules/nest/scripts/eyrie-${role}.service",
    }
  }
}
