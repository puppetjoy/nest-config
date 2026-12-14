class nest::base::ssh {
  $ssh_config = @(SSH_CONFIG)
    Host gitlab.joyfullee.me
        Hostname ssh.gitlab.eyrie.

    Host gitlab-test.eyrie
        Hostname ssh.gitlab-test.eyrie.
    | SSH_CONFIG

  case $facts['os']['family'] {
    'Gentoo': {
      $package_name     = 'net-misc/openssh'
      $sshdir           = '/etc/ssh'
      $ssh_config_file  = "${sshdir}/ssh_config.d/10-nest.conf"
      $service_name     = 'sshd'
      $service_ensure   = undef

      File {
        mode   => '0644',
        owner  => 'root',
        group  => 'root',
      }

      nest::lib::package_use { 'net-misc/openssh':
        use => 'kerberos',
      }

      file {
        '/etc/systemd/system/sshd.service.d':
          ensure => directory;
        '/etc/systemd/system/sshd.service.d/10-disable-keygen.conf':
          content => "[Service]\nExecStartPre=\n",
        ;
      }
      ~>
      nest::lib::systemd_reload { 'ssh': }
      ~>
      Service[$service_name]

      file { '/etc/systemd/user/ssh-agent.service':
        source => 'puppet:///modules/nest/ssh/ssh-agent.service',
      }
      ->
      exec { 'ssh-agent-enable-systemd-user-service':
        command => '/bin/systemctl --user --global enable ssh-agent.service',
        creates => '/etc/systemd/user/default.target.wants/ssh-agent.service',
      }

      if $nest::public_ssh {
        nest::lib::external_service { 'ssh': }
      }
    }

    'Darwin': {
      $package_name     = undef
      $sshdir           = '/etc/ssh'
      $ssh_config_file  = "${sshdir}/ssh_config.d/10-nest.conf"
      $service_name     = 'com.openssh.sshd'
      $service_ensure   = running

      File {
        owner => 'root',
        group => 'wheel',
        mode  => '0644',
      }
    }
  }

  if $package_name {
    package { $package_name:
      ensure => installed,
    }
    $package_resource = Package[$package_name]
  } else {
    $package_resource = undef
  }

  file_line {
    default:
      path    => "${sshdir}/sshd_config",
      require => $package_resource,
    ;

    'sshd_config-HostKey-ed25519':
      after => "^#?HostKey ${sshdir}/ssh_host_ecdsa_key$",
      line  => "HostKey ${sshdir}/ssh_host_ed25519_key",
      match => "^#?HostKey ${sshdir}/ssh_host_ed25519_key$",
    ;

    'sshd_config-ChallengeResponseAuthentication':
      line  => 'ChallengeResponseAuthentication no',
      match => '^#?ChallengeResponseAuthentication ',
    ;

    'sshd_config-X11Forwarding':
      line  => 'X11Forwarding yes',
      match => '^#?X11Forwarding ',
    ;

    'sshd_config-X11UseLocalhost':
      after => '^#?X11Forwarding ',
      line  => 'X11UseLocalhost no',
      match => '^#?X11UseLocalhost ',
    ;
  }
  ~>
  service { $service_name:
    ensure => $service_ensure,
    enable => true,
  }

  file { $ssh_config_file:
    content => $ssh_config,
    require => $package_resource,
  }

  # Deploy host private key to final stage images
  if $nest::ssh_private_keys['host'] {
    file { "${sshdir}/ssh_host_ed25519_key":
      mode      => '0600',
      content   => $nest::ssh_private_keys['host'],
      show_diff => false,
      notify    => Service[$service_name],
    }
  }

  $nest::ssh_host_keys.each |$host, $line| {
    $names  = $host.split(/,/)
    $values = $line.split(/\s+/)
    $type   = $values[0]
    $key    = $values[1]

    sshkey { "${names[0]}@${type}":
      key          => $key,
      host_aliases => $names[1, -1],
    }
  }

  resources { 'sshkey':
    purge => true,
  }

  # Darwin's sshd-keygen-wrapper recreates the system key set at launch.
  # The explicit HostKey above selects the managed identity without fighting
  # that OS lifecycle or restarting Remote Login on every Puppet run.
  if $facts['os']['family'] != 'Darwin' {
    file { [
      "${sshdir}/ssh_host_dsa_key",
      "${sshdir}/ssh_host_dsa_key.pub",
      "${sshdir}/ssh_host_ecdsa_key",
      "${sshdir}/ssh_host_ecdsa_key.pub",
      "${sshdir}/ssh_host_ed25519_key.pub",
      "${sshdir}/ssh_host_rsa_key",
      "${sshdir}/ssh_host_rsa_key.pub",
    ]:
      ensure => absent,
      notify => Service[$service_name],
    }
  }
}
