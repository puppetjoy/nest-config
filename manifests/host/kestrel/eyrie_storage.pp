# Independent local storage prerequisite; no dependency from routing or DNS.
class nest::host::kestrel::eyrie_storage {
  tag('eyrie_storage')

  # Both S3 mountpoint directories autorequire this parent in the image.
  # On Kestrel the live mount supplies it instead.
  if $facts['is_container'] {
    file { '/srv/eyrie':
      ensure => directory,
      owner  => 'root',
      group  => 'root',
      mode   => '0700',
    }
  }

  file { '/usr/local/sbin/eyrie-storage':
    ensure => file,
    owner  => 'root',
    group  => 'root',
    mode   => '0755',
    source => 'puppet:///modules/nest/scripts/eyrie-storage',
    tag    => 'eyrie_quota_guards',
  }

  file { '/usr/local/sbin/eyrie-allocate':
    ensure => file,
    owner  => 'root',
    group  => 'root',
    mode   => '0700',
    source => 'puppet:///modules/nest/scripts/eyrie-allocate',
    tag    => 'eyrie_quota_guards',
  }

  ['eyrie-nfs', 'eyrie-nfs-fence'].each |String $program| {
    file { "/usr/local/sbin/${program}":
      ensure => file,
      owner  => 'root',
      group  => 'root',
      mode   => '0700',
      source => "puppet:///modules/nest/scripts/${program}",
    }
  }

  # Static only. No enablement, dependencies from other units or credentials.
  systemd::manage_unit { 'eyrie-nfs.service':
    unit_entry    => {
      'Description'         => 'Serve the admitted Eyrie file volumes on Kestrel',
      'ConditionPathExists' => '/etc/eyrie-controller/nfs.json',
      'Requires'            => ['eyrie-storage.service', 'proc-fs-nfsd.mount'],
      'After'               => ['eyrie-storage.service', 'proc-fs-nfsd.mount', 'network-online.target'],
      'RequiresMountsFor'   => '/var/lib/eyrie-controller/recovery',
    },
    service_entry => {
      'Type'                 => 'notify',
      'RuntimeDirectory'     => 'eyrie-nfs',
      'RuntimeDirectoryMode' => '0700',
      'UMask'                => '0077',
      'PrivateTmp'           => true,
      'KillMode'             => 'mixed',
      'TimeoutStopSec'       => '60s',
      'ExecStartPre'         => '/usr/local/sbin/eyrie-nfs-fence arm 172.22.4.3 2049',
      'ExecStart'            => '/usr/local/sbin/eyrie-nfs',
      'ExecStopPost'         => '/usr/local/sbin/eyrie-nfs-fence stop 172.22.4.3 2049',
    },
  }

  # The dedicated NFS realm is offline until its encrypted database is mounted.
  systemd::unit_file { 'eyrie-kdc.service':
    source => 'puppet:///modules/nest/scripts/eyrie-kdc.service',
  }

  ['krb5', 'kdc'].each |String $profile| {
    file { "/usr/local/lib/eyrie-storage/${profile}.conf":
      ensure => file,
      owner  => 'root',
      group  => 'root',
      mode   => '0600',
      source => "puppet:///modules/nest/scripts/eyrie-${profile}.conf",
    }
  }

  # Private controller modules only. Installing them grants no API access
  # and does not start a provisioner or expose a target.
  file { '/usr/local/lib/eyrie-storage':
    ensure => directory,
    owner  => 'root',
    group  => 'root',
    mode   => '0700',
  }

  file { '/usr/local/sbin/eyrie-attach':
    ensure => file,
    owner  => 'root',
    group  => 'root',
    mode   => '0700',
    source => 'puppet:///modules/nest/scripts/eyrie-attach',
  }

  ['prepare', 'stage', 'series', 'nfs-server', 'nfs-service'].each |String $step| {
    file { "/usr/local/sbin/eyrie-volume-${step}":
      ensure => file,
      owner  => 'root',
      group  => 'root',
      mode   => '0700',
      source => "puppet:///modules/nest/scripts/eyrie-volume-${step}",
    }
  }

  systemd::unit_file { 'eyrie-controller-boot.service':
    source => 'puppet:///modules/nest/scripts/eyrie-controller-boot.service',
  }

  service { 'eyrie-controller-boot':
    enable  => true,
    require => [
      Systemd::Unit_file['eyrie-controller-boot.service'],
      File['/usr/local/sbin/eyrie-volume-stage'],
      File['/usr/local/sbin/eyrie-volume-prepare'],
      File['/usr/local/sbin/eyrie-volume-series'],
      File['/usr/local/sbin/eyrie-volume-nfs-server'],
      File['/usr/local/sbin/eyrie-volume-nfs-service'],
    ],
  }

  systemd::unit_file { 'eyrie-attach.service':
    source => 'puppet:///modules/nest/scripts/eyrie-attach.service',
  }

  ['api', 'attachment', 'block', 'bootstrap', 'controller', 'grant', 'lio', 'nfs', 'provision', 'share', 'supervisor', 'tracking'].each |String $component| {
    file { "/usr/local/lib/eyrie-storage/eyrie_${component}.py":
      ensure => file,
      owner  => 'root',
      group  => 'root',
      mode   => '0600',
      source => "puppet:///modules/nest/scripts/eyrie_${component}.py",
    }
  }

  systemd::manage_unit { 'eyrie-storage.service':
    unit_entry    => {
      'Description'       => 'Import roost and unlock Eyrie storage without mounting or sharing datasets',
      'After'             => 'zfs-mount.service',
      'RequiresMountsFor' => '/srv/eyrie/keys',
    },
    service_entry => {
      'Type'            => 'oneshot',
      'RemainAfterExit' => true,
      'ExecStart'       => '/usr/local/sbin/eyrie-storage',
      'TimeoutStartSec' => '90s',
    },
    install_entry => { 'WantedBy' => 'multi-user.target' },
  }

  service { 'eyrie-storage':
    ensure  => running,
    enable  => true,
    require => [File['/usr/local/sbin/eyrie-storage'], Systemd::Manage_unit['eyrie-storage.service']],
  }
}
