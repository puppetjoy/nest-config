class nest::base::network {
  # Fixed Nest DHCP clients only. Do not change the generic Ethernet policy
  # shared with Home, VPN and gateway hosts.
  if !$facts['is_container'] and !$facts['build'] and $facts['networking']['hostname'] in [
    'runner1', 'builder1', 'builder2', 'builder3', 'eagle', 'kite', 'osprey',
  ] {
    include nest::base::split_dns
  }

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

    $wait_dir = '/etc/systemd/system/systemd-networkd-wait-online.service.d'
    $wired = (!$facts['is_container'] and !empty($nest::wired_uplinks))
    $any_ensure = ($nest::wifi and !$wired) ? {
      true    => file,
      default => absent,
    }

    if $wired {
      $wired_ensure = file
      $binary = $nest::wifi ? {
        true    => '/lib/systemd/systemd-networkd-wait-online',
        default => '/usr/lib/systemd/systemd-networkd-wait-online',
      }
      $links = $nest::wired_uplinks.map |$link| { "--interface=${link}:routable" }.join(' ')
      # Explicit interfaces exclude other links. Retain the distro's all-links
      # check under the same oneshot deadline unless replacing Wi-Fi --any.
      $probe = "${binary} ${links} --ipv4 --timeout=600"
      $command = $nest::wifi ? {
        true    => $probe,
        default => "/bin/sh -ec '${probe} && exec ${binary} --timeout=600'",
      }
      $wired_content = @("WAIT")
        [Service]
        TimeoutStartSec=600
        ExecStart=
        ExecStart=${command}
        | WAIT
    } else {
      $wired_ensure = absent
      $wired_content = undef
    }

    $any_content = @(WAIT)
      [Service]
      ExecStart=
      ExecStart=/lib/systemd/systemd-networkd-wait-online --any
      | WAIT

    file {
      default:
        tag   => 'wired_online',
        owner => 'root',
        group => 'root',
      ;
      $wait_dir:
        ensure => directory,
        mode   => '0755',
      ;
      "${wait_dir}/10-wait-for-any.conf":
        ensure  => $any_ensure,
        mode    => '0644',
        content => $any_content,
      ;
      "${wait_dir}/20-wired-online.conf":
        ensure  => $wired_ensure,
        mode    => '0644',
        content => $wired_content,
      ;
    }
    ~>
    nest::lib::systemd_reload { 'network':
      tag => 'wired_online',
    }
  }
}
