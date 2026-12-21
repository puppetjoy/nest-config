# Keep the search suffix and private routes in a Kestrel-only scope.
class nest::base::split_dns {
  $private = 'puppet:///modules/nest/systemd/nest-dhcp.conf'

  if $facts['profile']['variant'] == 'mobile' {
    file { '/etc/systemd/nest-dhcp.conf':
      mode   => '0644',
      source => $private,
    }
    -> file { '/etc/NetworkManager/dispatcher.d/40-nest-dns':
      mode    => '0755',
      source  => 'puppet:///modules/nest/networkmanager/40-nest-dns',
      require => File['/etc/NetworkManager/dispatcher.d'],
    }
    ~> exec { 'apply-active-nest-dns':
      command     => '/etc/NetworkManager/dispatcher.d/40-nest-dns none reconcile',
      refreshonly => true,
      subscribe   => File['/etc/systemd/nest-dhcp.conf'],
    }
  } elsif !empty($nest::wired_uplinks) {
    $uplinks = $nest::wired_uplinks.join(' ')
    $network = @("NETWORK")
      [Match]
      Name=${uplinks}

      [Network]
      DHCP=yes
      DNSSEC=no
      Domains=~.
      DNSDefaultRoute=yes

      [DHCP]
      RouteMetric=10

      [DHCPv4]
      UseDomains=no
      | NETWORK

    file { '/etc/systemd/resolved.conf.d':
      ensure => directory,
      mode   => '0755',
    }
    -> file { '/etc/systemd/resolved.conf.d/60-nest-private.conf':
      mode   => '0644',
      source => $private,
    }
    ~> exec { 'reload-nest-private-dns':
      command     => '/bin/systemctl reload systemd-resolved',
      refreshonly => true,
    }
    -> file { '/etc/systemd/network/15-nest.network':
      mode    => '0644',
      content => $network,
      require => File['/etc/systemd/network'],
    }
    ~> exec { 'load-nest-dns-network':
      command     => '/bin/networkctl reload --no-reconfigure',
      refreshonly => true,
    }

    # Change only the live resolver scope. Leave DHCP and addresses intact.
    $nest::wired_uplinks.each |$link| {
      exec { "route-nest-dns-${link}":
        provider => shell,
        command  => "/bin/resolvectl default-route ${link} yes && /bin/resolvectl domain ${link} '~.'",
        onlyif   => "/bin/resolvectl dns ${link} | /bin/grep -Fw 172.22.4.3",
        unless   => "/bin/resolvectl domain ${link} | /bin/cut -d: -f2 | /bin/grep -Fxq ' ~.' && /bin/resolvectl default-route ${link} | /bin/grep -qw yes",
        require  => Exec['load-nest-dns-network'],
      }
    }
  }
}
