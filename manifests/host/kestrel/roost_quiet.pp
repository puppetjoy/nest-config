# Acoustic workaround only; disable via the host's enabled parameter.
class nest::host::kestrel::roost_quiet (
  Boolean $enabled = true,
) {
  file { '/usr/local/sbin/roost-quiet':
    ensure => file,
    owner  => 'root',
    group  => 'root',
    mode   => '0755',
    source => 'puppet:///modules/nest/host/kestrel/roost-quiet.py',
  }

  systemd::unit_file { 'roost-quiet.service':
    source => 'puppet:///modules/nest/host/kestrel/roost-quiet.service',
  }

  $state = $enabled ? {
    true  => 'running',
    false => 'stopped',
  }
  service { 'roost-quiet.service':
    ensure    => $state,
    enable    => $enabled,
    subscribe => [File['/usr/local/sbin/roost-quiet'], Systemd::Unit_file['roost-quiet.service']],
  }
}
