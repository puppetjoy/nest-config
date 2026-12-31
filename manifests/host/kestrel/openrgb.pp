# Only the Airgoo USB interface is available to the lighting service.
class nest::host::kestrel::openrgb {
  nest::lib::package { 'app-misc/openrgb-airgoo': }

  group { 'airgoo':
    ensure => present,
    system => true,
  }

  file { '/etc/udev/rules.d/60-openrgb.rules':
    ensure  => file,
    mode    => '0644',
    source  => 'puppet:///modules/nest/host/kestrel/openrgb/60-openrgb.rules',
    require => Group['airgoo'],
  }

  unless $facts['is_container'] {
    exec { 'reload-airgoo-rule':
      command     => '/usr/sbin/udevadm control --reload-rules',
      refreshonly => true,
      subscribe   => File['/etc/udev/rules.d/60-openrgb.rules'],
      notify      => Exec['trigger-airgoo-rule'],
    }

    exec { 'trigger-airgoo-rule':
      command     => '/usr/sbin/udevadm trigger --action=change --subsystem-match=usb --attr-match=idVendor=2486 --attr-match=idProduct=3f16 --settle',
      refreshonly => true,
      before      => Systemd::Manage_unit['openrgb-airgoo.service'],
    }
  }

  file { '/usr/local/bin/airgoo':
    ensure => file,
    mode   => '0755',
    source => 'puppet:///modules/nest/host/kestrel/openrgb/airgoo.py',
  }

  systemd::manage_unit { 'openrgb-airgoo.service':
    unit_entry    => {
      'Description' => 'Airgoo lighting via local OpenRGB SDK',
      'After'       => 'dev-airgoo.device',
      'BindsTo'     => 'dev-airgoo.device',
    },
    service_entry => {
      'DynamicUser'         => true,
      'SupplementaryGroups' => 'airgoo',
      'RuntimeDirectory'    => 'openrgb-airgoo',
      'Environment'         => 'HOME=/run/openrgb-airgoo',
      'ExecStart'           => '/usr/bin/openrgb --config /run/openrgb-airgoo --noautoconnect --server --server-host 127.0.0.1 --server-port 6742',
      'DevicePolicy'        => 'closed',
      'DeviceAllow'         => '/dev/airgoo rw',
      'NoNewPrivileges'     => true,
      'ProtectSystem'       => 'strict',
      'ProtectHome'         => true,
      'PrivateTmp'          => true,
      'Restart'             => 'on-failure',
      'RestartSec'          => '5s',
    },
    require       => Nest::Lib::Package['app-misc/openrgb-airgoo'],
  }

  # Udev also requests this service when the device appears at boot.
  service { 'openrgb-airgoo.service':
    ensure    => running,
    subscribe => Systemd::Manage_unit['openrgb-airgoo.service'],
  }

  systemd::dropin_file { 'airgoo-frame-log.conf':
    unit    => 'openrgb-airgoo.service',
    content => "[Service]\nLogFilterPatterns=~^Airgoo: sent 7 x 1024 bytes$\n",
  }

  file { '/var/lib/plumage':
    ensure => directory,
    owner  => $nest::user,
    mode   => '0755',
  }

  file { '/usr/local/lib/plumage':
    ensure  => directory,
    owner   => 'root',
    group   => 'root',
    mode    => '0755',
    recurse => true,
    purge   => true,
    source  => 'puppet:///modules/nest/host/kestrel/openrgb/plumage',
  }

  file { '/usr/local/bin/plumage':
    ensure  => link,
    target  => '/usr/local/lib/plumage/plumage.py',
    require => File['/usr/local/lib/plumage'],
  }

  file { '/usr/local/bin/frozen-core':
    ensure => file,
    mode   => '0755',
    source => 'puppet:///modules/nest/host/kestrel/openrgb/frozen-core.py',
  }

  systemd::manage_unit { 'frozen-core.service':
    unit_entry    => {
      'Description' => 'Plumage lighting for Kestrel',
      'After'       => 'openrgb-airgoo.service',
      'PartOf'      => 'openrgb-airgoo.service',
    },
    service_entry => {
      'DynamicUser'     => true,
      'ExecStart'       => '/usr/bin/python3 -I -u /usr/local/bin/frozen-core',
      'PrivateDevices'  => true,
      'ProtectHome'     => true,
      'ProtectSystem'   => 'strict',
      'NoNewPrivileges' => true,
      'Restart'         => 'on-failure',
      'RestartSec'      => '5s',
    },
    install_entry => {
      'WantedBy' => 'openrgb-airgoo.service',
    },
  }

  service { 'frozen-core.service':
    ensure    => running,
    enable    => true,
    require   => Service['openrgb-airgoo.service'],
    subscribe => [
      Systemd::Manage_unit['frozen-core.service'],
      File['/usr/local/bin/airgoo'],
      File['/usr/local/bin/frozen-core'],
      File['/usr/local/lib/plumage'],
      File['/var/lib/plumage'],
    ],
  }
}
