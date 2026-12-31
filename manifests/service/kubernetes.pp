class nest::service::kubernetes (
  Sensitive                                            $bolt_private_key,
  Optional[Integer]                                    $max_pods                     = undef,
  Optional[Pattern[/\A[0-9a-f]{32}\z/]]                $kubelet_serving_generation   = undef,
) {
  include nest
  include nest::base::bird
  include nest::service::eyrie_identity

  File {
    mode  => '0644',
    owner => 'root',
    group => 'root',
  }

  # Install and enable container runtime
  nest::lib::package { 'app-containers/cri-o':
    ensure => installed,
  }
  ->
  file {
    '/etc/crio/crio.conf.d':
      ensure => directory;
    '/etc/crio/crio.conf.d/20-pull-progress.conf':
      source => 'puppet:///modules/nest/kubernetes/crio-pull-progress.conf',
      notify => Service['crio'];
    '/etc/crio/crio.conf.d/10-crun.conf':
      source => 'puppet:///modules/nest/kubernetes/crio-crun.conf',
    ;
  }
  ~>
  service { 'crio':
    enable => true,
  }

  # Install and enable kubelet with a service that works with CRI-O and kubeadm
  nest::lib::package { 'sys-cluster/kubelet':
    ensure => installed,
  }
  ->
  file { '/etc/kubernetes/kubelet.env':
    content => epp('nest/kubernetes/kubelet.env.epp', {
      max_pods   => $max_pods,
      generation => $kubelet_serving_generation,
    }),
    tag     => 'eyrie_kubelet_tls',
    notify  => Service['kubelet'],
  }

  file { '/etc/systemd/system/kubelet.service':
    source => 'puppet:///modules/nest/kubernetes/kubelet.service',
  }
  ~>
  nest::lib::systemd_reload { 'kubernetes': }
  ->
  service { 'kubelet':
    enable => true,
    tag    => 'eyrie_kubelet_tls',
  }

  # Install management tools
  nest::lib::package { [
    'app-containers/cri-tools',
    'sys-cluster/kubeadm',
  ]:
    ensure => installed,
  }

  sysctl {
    'net.ipv4.ip_forward':
      ensure => present,
      value  => '1',
    ;

    # Increase max user instances for kubectl log following
    # see: https://github.com/kairos-io/kairos/issues/2071
    'fs.inotify.max_user_instances':
      ensure => present,
      value  => '8192', # default 128
    ;
  }

  # Allow full access from Calico pod network
  Firewalld_zone <| title == 'internal' |> {
    sources +> '192.168.0.0/16',
  }

  file { '/etc/kubernetes/patches':
    ensure  => directory,
    require => Nest::Lib::Package['sys-cluster/kubelet'],
  }

  file { '/usr/local/bin/calicoctl':
    mode    => '0755',
    owner   => 'root',
    group   => 'root',
    source  => "https://github.com/projectcalico/calico/releases/download/v3.27.0/calicoctl-linux-${facts['profile']['architecture']}",
    replace => false,
  }

  # For internal bolt usage
  file { '/root/.ssh/id_ed25519_eyrie':
    mode      => '0600',
    owner     => 'root',
    content   => $bolt_private_key,
    show_diff => false,
    require   => Class['nest::base::users'],
  }
}
