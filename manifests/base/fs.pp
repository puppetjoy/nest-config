class nest::base::fs {
  $iscsi_client = $nest::effective_kernel_config['CONFIG_ISCSI_TCP'] in ['y', 'Y', 'm']
  $iscsi_target = $nest::effective_kernel_config['CONFIG_ISCSI_TARGET'] in ['y', 'Y', 'm']
  $nfs_gss = $nest::effective_kernel_config['CONFIG_RPCSEC_GSS_KRB5_ENCTYPES_AES_SHA2'] in ['y', 'Y']
  $nfs_use = $nfs_gss ? {
    true    => 'kerberos',
    default => undef,
  }

  if $nfs_gss {
    nest::lib::package_use { 'net-libs/libtirpc':
      use    => 'kerberos',
      before => Nest::Lib::Package['net-fs/nfs-utils'],
      tag    => 'storage_gss',
    }
  }

  nest::lib::package { 'net-fs/nfs-utils':
    ensure => installed,
    use    => $nfs_use,
    tag    => 'storage_gss',
  }

  if $iscsi_client {
    # Private helpers only. No target discovery, login or service activation.
    file { '/usr/local/lib/eyrie-worker':
      ensure => directory,
      owner  => 'root',
      group  => 'root',
      mode   => '0700',
      tag    => 'eyrie_worker',
    }

    file { '/usr/local/lib/eyrie-worker/eyrie-publish':
      ensure => file,
      owner  => 'root',
      group  => 'root',
      mode   => '0700',
      source => 'puppet:///modules/nest/scripts/eyrie-publish',
      tag    => ['eyrie_worker', 'eyrie_block_boot'],
    }

    systemd::unit_file { 'eyrie-publish.service':
      source => 'puppet:///modules/nest/scripts/eyrie-publish.service',
      tag    => 'eyrie_worker',
    }

    ['device', 'grant', 'mapping', 'session', 'daemon', 'frontend', 'block', 'broker'].each |String $component| {
      file { "/usr/local/lib/eyrie-worker/eyrie_${component}.py":
        ensure => file,
        owner  => 'root',
        group  => 'root',
        mode   => '0600',
        source => "puppet:///modules/nest/scripts/eyrie_${component}.py",
        tag    => 'eyrie_worker',
      }
    }

    if $nfs_gss {
      # rpc.gssd reads the public realm profile after dropping privileges.
      file { '/etc/eyrie-worker':
        ensure => directory,
        owner  => 'root',
        group  => 'root',
        mode   => '0711',
        tag    => 'eyrie_worker',
      }

      file { '/etc/eyrie-worker/krb5.conf':
        ensure => file,
        owner  => 'root',
        group  => 'root',
        mode   => '0644',
        source => 'puppet:///modules/nest/scripts/eyrie-worker-krb5.conf',
        tag    => 'eyrie_worker',
      }

      # The typed manage_unit interface lacks LoadCredential and TemporaryFileSystem.
      systemd::unit_file { 'eyrie-nfs-client.service':
        source => 'puppet:///modules/nest/scripts/eyrie-nfs-client.service',
        tag    => 'eyrie_worker',
      }

      if $facts['networking']['hostname'] in ['eagle', 'kite'] {
        file { '/usr/local/lib/eyrie-worker/eyrie-block-boot':
          ensure => file,
          owner  => 'root',
          group  => 'root',
          mode   => '0700',
          source => 'puppet:///modules/nest/scripts/eyrie-block-boot',
          tag    => 'eyrie_block_boot',
        }

        systemd::unit_file { 'eyrie-block-boot.service':
          source => 'puppet:///modules/nest/scripts/eyrie-block-boot.service',
          tag    => 'eyrie_block_boot',
        }

        service { 'eyrie-block-boot':
          enable  => true,
          require => [Systemd::Unit_file['eyrie-block-boot.service'], File['/usr/local/lib/eyrie-worker/eyrie-block-boot']],
          tag     => 'eyrie_block_boot',
        }

        file { '/usr/local/lib/eyrie-worker/eyrie-nfs-boot':
          ensure => file,
          owner  => 'root',
          group  => 'root',
          mode   => '0700',
          source => 'puppet:///modules/nest/scripts/eyrie-nfs-boot',
          tag    => 'eyrie_worker_boot',
        }

        systemd::unit_file { 'eyrie-nfs-boot.service':
          source => 'puppet:///modules/nest/scripts/eyrie-nfs-boot.service',
          tag    => 'eyrie_worker_boot',
        }

        service { 'eyrie-nfs-boot':
          enable  => true,
          require => [Systemd::Unit_file['eyrie-nfs-boot.service'], File['/usr/local/lib/eyrie-worker/eyrie-nfs-boot']],
          tag     => 'eyrie_worker_boot',
        }
      }

      ['eyrie-nfs-tickets', 'eyrie-nfs-client'].each |String $program| {
        file { "/usr/local/lib/eyrie-worker/${program}":
          ensure => file,
          owner  => 'root',
          group  => 'root',
          mode   => '0700',
          source => "puppet:///modules/nest/scripts/${program}",
          tag    => 'eyrie_worker',
        }
      }
    }

    nest::lib::package { 'sys-block/open-iscsi':
      ensure => installed,
      use    => 'tcp',
      tag    => 'storage_transport',
    }
  }

  if $iscsi_target {
    nest::lib::package { 'sys-block/targetcli-fb':
      ensure => installed,
      tag    => 'storage_transport',
    }
  }

  if $iscsi_client or $iscsi_target {
    nest::lib::package { 'net-vpn/wireguard-tools':
      ensure => installed,
      use    => '-wg-quick',
      tag    => 'storage_transport',
    }

    nest::lib::package { 'sys-block/fio':
      ensure => installed,
      use    => ['aio', '-gtk'],
      tag    => 'storage_transport',
    }
  }

  if $nest::fileserver {
    service { 'nfs-server':
      enable => true,
    }

    service { 'zfs-share':
      enable  => true,
      require => Package['sys-fs/zfs'],
    }

    nest::lib::package { 'net-fs/samba':
      ensure => installed,
      # Waf requires dependency files that distcc can omit despite a successful compile.
      env    => {
        'FEATURES' => '-distcc',
      },
    }

    file { '/var/lib/samba/usershares':
      ensure  => directory,
      mode    => '1755',
      owner   => 'root',
      group   => 'root',
      require => Package['net-fs/samba'],
    }

    $samba_config = @("EOT")
      [global]
        unix extensions = no

      [homes]
        comment = Home Directories
        browseable = no
        read only = no

      [nest]
        path = /nest
        browseable = yes
        read only = no
        valid users = ${nest::user}
      | EOT

    file { '/etc/samba/smb.conf':
      mode    => '0644',
      owner   => 'root',
      group   => 'root',
      content => $samba_config,
      require => File['/var/lib/samba/usershares'],
    }

    service { 'smb':
      enable    => true,
      subscribe => File['/etc/samba/smb.conf'],
    }
  }

  if $nest::fscache {
    nest::lib::package { 'sys-fs/cachefilesd':
      ensure => installed,
    }

    $cachefilesd_requires_mounts_for = @(EOT)
      [Unit]
      RequiresMountsFor=/var/cache/fscache
      | EOT

    file { '/etc/systemd/system/cachefilesd.service.d':
      ensure => directory,
      mode   => '0755',
      owner  => 'root',
      group  => 'root',
    }

    file { '/etc/systemd/system/cachefilesd.service.d/10-requires-mounts-for.conf':
      mode    => '0644',
      owner   => 'root',
      group   => 'root',
      content => $cachefilesd_requires_mounts_for,
      notify  => Nest::Lib::Systemd_reload['cachefilesd'],
      require => Package['sys-fs/cachefilesd'],
    }

    ::nest::lib::systemd_reload { 'cachefilesd': }

    service { 'cachefilesd':
      enable  => true,
      require => Nest::Lib::Systemd_reload['cachefilesd'],
    }
  } else {
    service { 'cachefilesd':
      enable => false,
    }
    ->
    file { '/etc/systemd/system/cachefilesd.service.d':
      ensure => absent,
      force  => true,
    }
    ->
    nest::lib::package { 'sys-fs/cachefilesd':
      ensure => absent,
    }
  }
}
