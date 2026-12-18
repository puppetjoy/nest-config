# Host-local serving identity staging and the shared address map.
class nest::service::eyrie_identity {
  file { '/usr/local/lib/eyrie-egress':
    ensure => directory,
    owner  => 'root',
    group  => 'root',
    mode   => '0755',
  }

  ['eyrie_serving.py', 'eyrie-egress.json'].each |String $name| {
    file { "/usr/local/lib/eyrie-egress/${name}":
      ensure => file,
      owner  => 'root',
      group  => 'root',
      mode   => '0644',
      source => "puppet:///modules/nest/scripts/${name}",
    }
  }
}
