class nest::service::kubernetes (
  Sensitive                                            $bolt_private_key,
  Boolean                                              $control_plane                = false,
  Optional[String]                                     $etcd_zfs_dataset             = undef,
  Optional[Integer]                                    $max_pods                     = undef,
  Optional[Pattern[/\A[0-9a-f]{32}\z/]]                $kubelet_serving_generation   = undef,
  Optional[Pattern[/\A[1-9][0-9]*(MiB|GiB)\z/]]        $apiserver_go_memory_limit    = undef,
) {
  include nest
  include nest::base::bird

  unless $control_plane {
    include nest::service::eyrie_identity
  }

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
    ensure => directory,
  }

  if $control_plane {
    $apiserver_memory_ensure = $apiserver_go_memory_limit ? {
      undef   => absent,
      default => 'file',
    }
    $apiserver_memory_content = $apiserver_go_memory_limit ? {
      undef   => undef,
      default => epp('nest/kubernetes/kube-apiserver-memory.yaml.epp', {
        memory_limit => $apiserver_go_memory_limit,
      }),
    }
    # Manage the kubeadm input only; applying Puppet must not restart the API.
    # A budget change requires separately guarded API-only reconciliation.
    file { '/etc/kubernetes/patches/kube-apiserver1+strategic.yaml':
      ensure  => $apiserver_memory_ensure,
      content => $apiserver_memory_content,
      require => File['/etc/kubernetes/patches'],
      tag     => 'kubernetes_api_memory',
    }

    # Datasets belong to the running host, not its staged build container.
    if $etcd_zfs_dataset and !$facts['is_container'] {
      zfs { $etcd_zfs_dataset:
        ensure     => present,
        atime      => 'off',
        recordsize => '16K',
        require    => Nest::Lib::Package['sys-fs/zfs'],
      }
    }

    service { 'nfs-server':
      enable => true,
    }

    service { 'zfs-share':
      enable  => true,
      require => Nest::Lib::Package['sys-fs/zfs'],
    }

    file {
      default:
        mode  => '0644',
        owner => 'root',
        group => 'root',
      ;

      '/etc/kubernetes':
        ensure  => directory,
        require => Nest::Lib::Package['sys-cluster/kubelet'],
      ;

      '/etc/kubernetes/patches/kube-apiserver0+strategic.yaml':
        source  => 'puppet:///modules/nest/kubernetes/kube-apiserver-readyz-period.yaml',
        require => File['/etc/kubernetes/patches'],
      ;

      '/etc/kubernetes/patches/etcd0+strategic.yaml':
        source  => 'puppet:///modules/nest/kubernetes/etcd-cpu-request.yaml',
        require => File['/etc/kubernetes/patches'],
      ;

      '/usr/local/sbin/reconcile-kubeadm-cluster-config':
        mode   => '0755',
        source => 'puppet:///modules/nest/kubernetes/reconcile-kubeadm-cluster-config.rb',
      ;

      '/usr/local/sbin/validate-etcd-cluster':
        mode   => '0755',
        source => 'puppet:///modules/nest/kubernetes/validate-etcd-cluster.rb',
      ;

      '/etc/systemd/system/kubelet.service.d':
        ensure => directory,
      ;

      '/etc/systemd/system/kubelet.service.d/10-require-etcd-mount.conf':
        content => "[Service]\nExecCondition=/usr/sbin/mountpoint -q /var/lib/etcd\n",
      ;
    }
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
