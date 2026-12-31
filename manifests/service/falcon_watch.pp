# Passive Falcon instrumentation, independent recorder and secondary health view.
class nest::service::falcon_watch (
  Optional[Sensitive[String[1]]] $key = undef,
) {
  $root = '/usr/local/lib/falcon-watch'
  $offline = ($facts['is_container'] and !$facts['systemd'])
  if $offline {
    $reload = undef
  } else {
    exec { 'falcon-watch-reload':
      command     => '/bin/systemctl daemon-reload',
      refreshonly => true,
    }
    $reload = Exec['falcon-watch-reload']
  }

  case $trusted['certname'] {
    'falcon': {
      $units = ['sampler', 'journal', 'console-log']
      $scripts = ['sender.py', 'events.py', 'journal.sh', 'netconsole.sh']
    }
    'falcon-console': {
      $units = ['watch', 'bmc', 'sol']
      $scripts = ['watch.py', 'events.py', 'bmc.py', 'console.sh']
      group { 'falcon-watch':
        ensure => present,
        system => true,
        before => $reload,
      }
      file { '/usr/local/sbin/falcon-sol':
        ensure => link,
        target => "${root}/console.sh",
      }
    }
    'eagle': {
      $units = ['eagle']
      $scripts = ['eagle.py']
    }
    default: { fail('Unexpected Falcon monitor target') }
  }

  if $trusted['certname'] != 'eagle' {
    assert_type(Sensitive[String[1]], $key)
    file { '/etc/falcon-watch.key':
      ensure    => file,
      owner     => 'root',
      group     => 'root',
      mode      => '0400',
      content   => $key,
      backup    => false,
      show_diff => false,
      notify    => $reload,
    }
  }
  file { $root:
    ensure => directory,
    mode   => '0755',
  }
  $scripts.each |$script| {
    file { "${root}/${script}":
      ensure => file,
      source => "puppet:///modules/nest/falcon-watch/${script}",
      mode   => '0755',
      notify => $reload,
    }
  }
  $units.each |$unit| {
    $name = "falcon-${unit}.service"
    file { "/etc/systemd/system/${name}":
      ensure => file,
      mode   => '0644',
      source => "puppet:///modules/nest/falcon-watch/${name}",
      notify => $reload,
    }
    if $offline {
      service { $name:
        enable   => true,
        provider => 'systemd_offline',
        require  => File["/etc/systemd/system/${name}"],
      }
    } else {
      # BMC polling and recorder updates must not release the live SOL payload.
      $refresh = $unit ? {
        'sol'   => File["/etc/systemd/system/${name}"],
        default => $reload,
      }
      service { $name:
        ensure    => running,
        enable    => true,
        require   => $reload,
        subscribe => $refresh,
      }
    }
  }
}
