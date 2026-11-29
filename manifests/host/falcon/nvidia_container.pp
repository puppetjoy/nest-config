# Host prerequisites for the NVIDIA device plugin. Do not make NVIDIA the default OCI runtime.
class nest::host::falcon::nvidia_container {
  tag('falcon_nvidia_container')

  # Falcon's stable toolkit (1.18.0) is affected by CVE-2026-24260.
  file { '/etc/portage/package.accept_keywords/falcon-nvidia-container':
    ensure  => file,
    owner   => 'root',
    group   => 'root',
    mode    => '0644',
    content => @(KEYWORDS),
      =app-containers/nvidia-container-toolkit-1.20.0-r1 ~amd64
      =sys-libs/libnvidia-container-1.20.0 ~amd64
      | KEYWORDS
  }
  -> package { 'app-containers/nvidia-container-toolkit':
    ensure => '1.20.0-r1',
  }
  -> file { '/etc/crio/crio.conf.d/30-falcon-nvidia.conf':
    ensure  => file,
    owner   => 'root',
    group   => 'root',
    mode    => '0644',
    require => File['/etc/crio/crio.conf.d'],
    content => @(TOML),
      [crio.runtime.runtimes.falcon-nvidia-plugin]
      runtime_path = "/usr/bin/nvidia-container-runtime"
      runtime_type = "oci"
      | TOML
  }
  ~> exec { 'reload-crio-falcon-nvidia-runtime':
    command     => ['/usr/bin/systemctl', 'reload', 'crio.service'],
    onlyif      => '/usr/bin/systemctl is-active --quiet crio.service',
    refreshonly => true,
  }
}
