# Install an inactive relay. Only the standalone API needs the socket group.
class nest::service::eyrie_egress {
  tag('eyrie_egress')

  group { 'eyrie-egress-api':
    ensure => present,
    system => true,
  }

  include nest::service::eyrie_identity

  ['eyrie_egress.py', 'eyrie-selector.yaml'].each |String $name| {
    file { "/usr/local/lib/eyrie-egress/${name}":
      ensure => file,
      owner  => 'root',
      group  => 'root',
      mode   => '0644',
      source => "puppet:///modules/nest/scripts/${name}",
    }
  }

  systemd::unit_file { 'eyrie-egress.service':
    source => 'puppet:///modules/nest/scripts/eyrie-egress.service',
  }
}
