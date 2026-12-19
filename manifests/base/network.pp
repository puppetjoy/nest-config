class nest::base::network {
  if $facts['profile']['variant'] == 'mobile' {
    file { '/etc/NetworkManager/dispatcher.d':
      ensure => directory,
      mode   => '0755',
      owner  => 'root',
      group  => 'root',
    }
    ->
    file { '/etc/NetworkManager/dispatcher.d/50-openvpn-nest':
      mode   => '0755',
      owner  => 'root',
      group  => 'root',
      source => 'puppet:///modules/nest/networkmanager/50-openvpn-nest',
    }
    ->
    service { 'NetworkManager':
      enable => true,
    }
  } else {
    file { '/etc/systemd/network':
      ensure       => directory,
      tag          => 'dns_failover',
      mode         => '0644',
      owner        => root,
      group        => root,
      purge        => true,
      recurse      => true,
      force        => true,
      source       => [
        'puppet:///modules/nest/private/network',
        'puppet:///modules/nest/network',
      ],
      sourceselect => all,
    }
    ->
    file_line { 'systemd-networkd-disable-ManageForeignRoutingPolicyRules':
      path  => '/etc/systemd/networkd.conf',
      line  => 'ManageForeignRoutingPolicyRules=no',
      match => '^#?ManageForeignRoutingPolicyRules=',
    }
    ~>
    service { 'systemd-networkd':
      enable => true,
      tag    => 'bird_route_ownership',
    }

    # networkd cannot associate foreign IPv4 multipath routes with one link.
    # Configuring a Podman bridge must not delete BIRD's LoadBalancer or CNI routes.
    file_line { 'systemd-networkd-disable-ManageForeignRoutes':
      path   => '/etc/systemd/networkd.conf',
      line   => 'ManageForeignRoutes=no',
      match  => '^#?ManageForeignRoutes=',
      tag    => 'bird_route_ownership',
      notify => Service['systemd-networkd'],
    }

    unless $facts['is_container'] {
      # A physically present radio must not gate online readiness when Wi-Fi
      # is disabled. Earlier host-specific link policies still take priority.
      $wireless_disabled = @(NETWORK)
        [Match]
        Name=wl*

        [Link]
        RequiredForOnline=no
        ActivationPolicy=down
        | NETWORK

      $wireless_disabled_ensure = $nest::wifi ? {
        true    => absent,
        default => file,
      }

      file { '/etc/systemd/network/10-wireless-disabled.network':
        ensure  => $wireless_disabled_ensure,
        tag     => 'wireless_policy',
        mode    => '0644',
        owner   => 'root',
        group   => 'root',
        content => $wireless_disabled,
      }
      ~>
      exec { 'systemd-networkd-reload':
        tag         => ['dns_failover', 'wireless_policy'],
        command     => '/bin/networkctl reload',
        onlyif      => '/bin/systemctl is-active systemd-networkd',
        refreshonly => true,
        subscribe   => File['/etc/systemd/network'],
        before      => Service['systemd-networkd'],
      }
    }

    if $nest::wifi {
      $wait_for_any_online = @(WAIT)
        [Service]
        ExecStart=
        ExecStart=/lib/systemd/systemd-networkd-wait-online --any
        | WAIT

      file {
        default:
          mode  => '0644',
          owner => 'root',
          group => 'root',
        ;

        '/etc/systemd/system/systemd-networkd-wait-online.service.d':
          ensure => directory,
        ;

        '/etc/systemd/system/systemd-networkd-wait-online.service.d/10-wait-for-any.conf':
          content => $wait_for_any_online,
        ;
      }
      ~>
      nest::lib::systemd_reload { 'network': }
    } else {
      file { '/etc/systemd/system/systemd-networkd-wait-online.service.d':
        ensure => absent,
        force  => true,
      }
      ~>
      nest::lib::systemd_reload { 'network': }
    }
  }
}
