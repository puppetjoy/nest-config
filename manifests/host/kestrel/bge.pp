# Local inference only. Preload the verified OCI archive before activation.
class nest::host::kestrel::bge {
  require nest::base::containers
  require nest::host::kestrel::voice_speech

  group { 'bge':
    ensure => present,
    system => true,
  }
  user { 'bge':
    ensure => present,
    system => true,
    gid    => 'bge',
    shell  => '/sbin/nologin',
  }
  file { '/usr/local/lib/bge.py':
    ensure => file,
    mode   => '0644',
    source => 'puppet:///modules/nest/host/kestrel/bge.py',
    notify => Service['bge'],
  }

  $workers = {
    'short' => { 'node' => 3, 'cpus' => '40-47,56-63', 'ctx' => 2048, 'batch' => 512 },
    'long'  => { 'node' => 2, 'cpus' => '32-39,48-55', 'ctx' => 32768, 'batch' => 8192 },
  }
  $workers.each |$lane, $config| {
    file { "/etc/systemd/system/bge-${lane}.service":
      ensure  => file,
      mode    => '0644',
      content => epp('nest/host/kestrel/bge-worker.epp', { 'lane' => $lane, 'config' => $config }),
    }
    ~>
    nest::lib::systemd_reload { "bge-${lane}": }
    ~>
    service { "bge-${lane}":
      ensure  => running,
      enable  => true,
      require => Group['bge'],
    }
  }

  file { '/etc/systemd/system/bge.service':
    ensure => file,
    mode   => '0644',
    source => 'puppet:///modules/nest/host/kestrel/bge.service',
  }
  ~>
  nest::lib::systemd_reload { 'bge': }
  ~>
  service { 'bge':
    ensure  => running,
    enable  => true,
    require => [User['bge'], Service['bge-short'], Service['bge-long']],
  }
}
