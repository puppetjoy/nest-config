# Owl owns the client and results; Falcon admits only the fixed CUDA protocol.
class nest::star_lab::gpu (
  Optional[Sensitive[String]] $key = undef,
) {
  $host = $facts['networking']['hostname']
  if !($host in ['owl', 'falcon']) {
    fail('Star GPU jobs require Owl or Falcon')
  }

  File {
    owner => 'root',
    group => 'root',
    tag   => 'star_gpu_transport',
  }

  file { '/usr/local/share/star-gpu':
    ensure => directory,
    mode   => '0755',
  }

  $common = { 'kernel.py' => '0644', 'solver.py' => '0644', 'star-gpu' => '0755' }
  $assets = $host ? {
    'owl'   => $common + {
      'sheet.cu'        => '0644',
      'patch.json'      => '0644',
      'sheet-replay.py' => '0644',
      'replay.py'       => '0644',
      'star-place'      => '0755',
      'pattern-run.sh'  => '0755',
    },
    default => $common + { 'sheet.ptx' => '0644' },
  }
  $assets.each |String $asset, String $mode| {
    file { "/usr/local/share/star-gpu/${asset}":
      ensure => file,
      mode   => $mode,
      source => "puppet:///modules/nest/star_lab/gpu/${asset}",
    }
  }

  File['/usr/local/share/star-gpu/solver.py'] -> File['/usr/local/share/star-gpu/star-gpu']
  $programs = File['/usr/local/share/star-gpu/star-gpu', '/usr/local/share/star-gpu/kernel.py']
  if $host == 'owl' {
    if $key == undef {
      fail('Missing Owl GPU transport key')
    }
    file { "/home/${nest::user}/.local/share/star-pattern-lab":
      ensure => directory,
      owner  => $nest::user,
      group  => $nest::user,
      mode   => '0700',
      tag    => 'star_gpu_workspace',
    }

    file { '/etc/star-gpu':
      ensure => directory,
      mode   => '0755',
    }
    file { '/etc/star-gpu/key':
      ensure    => file,
      owner     => $nest::user,
      group     => $nest::user,
      mode      => '0400',
      content   => $key,
      backup    => false,
      show_diff => false,
      before    => $programs,
    }
    file { '/usr/local/bin/star-place':
      ensure  => link,
      target  => '/usr/local/share/star-gpu/star-place',
      require => $programs + [File['/usr/local/share/star-gpu/star-place']],
    }
    file { '/usr/local/bin/star-gpu':
      ensure  => link,
      target  => '/usr/local/share/star-gpu/star-gpu',
      require => $programs,
    }
  } else {
    $options = 'restrict,from="172.22.4.4",command="/usr/local/share/star-gpu/star-gpu --serve"'
    $public_key = 'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIK+a4LHbLhle6l15vWRcR67pWJkM3GYH/WwQ5eWcYyae'
    file { "/home/${nest::user}/.ssh/authorized_keys2":
      ensure  => file,
      owner   => $nest::user,
      group   => $nest::user,
      mode    => '0600',
      content => "${options} ${public_key} star-gpu\n",
      require => $programs,
    }
  }
}
