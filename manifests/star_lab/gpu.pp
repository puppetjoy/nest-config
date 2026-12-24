# Owl owns the client and results. Falcon only runs an ephemeral user service.
class nest::star_lab::gpu {
  if $facts['networking']['hostname'] != 'owl' {
    fail('The Star GPU client requires Owl')
  }

  file { "/home/${nest::user}/.local/share/star-pattern-lab":
    ensure => directory,
    owner  => $nest::user,
    group  => $nest::user,
    mode   => '0700',
  }

  file { '/usr/local/share/star-gpu':
    ensure => directory,
    owner  => 'root',
    group  => 'root',
    mode   => '0755',
  }

  $assets = { 'kernel.py' => '0644', 'replay.py' => '0644', 'star-gpu' => '0755' }
  $assets.each |String $asset, String $mode| {
    file { "/usr/local/share/star-gpu/${asset}":
      ensure => file,
      owner  => 'root',
      group  => 'root',
      mode   => $mode,
      source => "puppet:///modules/nest/star_lab/gpu/${asset}",
    }
  }

  file { '/usr/local/bin/star-gpu':
    ensure  => link,
    target  => '/usr/local/share/star-gpu/star-gpu',
    require => File['/usr/local/share/star-gpu/star-gpu', '/usr/local/share/star-gpu/kernel.py'],
  }
}
