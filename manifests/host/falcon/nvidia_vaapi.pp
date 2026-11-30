# Provide the NVIDIA NVDEC-backed VA-API driver on Falcon only.
class nest::host::falcon::nvidia_vaapi {
  file { '/etc/portage/package.accept_keywords/falcon-nvidia-vaapi':
    ensure  => file,
    owner   => 'root',
    group   => 'root',
    mode    => '0644',
    content => "=media-libs/nvidia-vaapi-driver-0.0.18 ~amd64\n",
  }
  -> package { 'media-libs/nvidia-vaapi-driver':
    ensure => '0.0.18',
  }
}
