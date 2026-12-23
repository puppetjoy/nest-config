class nest::base::bootloader::uroot {
  contain 'nest::base::bootloader::spec'
  include 'nest::base::kernel'

  unless $nest::uroot_tag {
    fail("'uroot_tag' is not set")
  }

  $bootcmd = 'boot -remove= -reuse='
  if $nest::uroot_delay {
    $bootscript = "sleep ${nest::uroot_delay}; exec ${bootcmd}"
    $uinitcmd = "gosh -c ${bootscript.shellquote}"
  } else {
    $uinitcmd = $bootcmd
  }

  nest::lib::src_repo { '/usr/src/u-root':
    url => 'https://gitlab.joyfullee.me/nest/forks/u-root.git',
    ref => $nest::uroot_tag,
  }
  ~>
  nest::lib::build { 'u-root':
    dir     => '/usr/src/u-root',
    command => [
      'CGO_ENABLED=0 go build',
      "./u-root -uinitcmd=${uinitcmd.shellquote} -o initramfs.cpio core boot",
    ],
  }

  # Build separate kernel image for u-root with basic config and no modules
  # to provide stable fallback to older kernels
  $defconfig = $nest::soc ? {
    'sg2042' => "${nest::kernel_defconfig} sg2042_linuxboot.config",
    default  => $nest::kernel_defconfig,
  }

  if $nest::soc == 'sg2042' {
    nest::lib::kconfig { 'u-root-CONFIG_PCIEPORTBUS':
      config  => '/usr/src/u-root-linux/.config',
      setting => 'CONFIG_PCIEPORTBUS',
      value   => n,
    }
  }

  $nest::effective_kernel_config.each |$setting, $value| {
    if $value and $value =~ /^Y$/ { # == is case insensitive
      nest::lib::kconfig { "u-root-${setting}":
        config  => '/usr/src/u-root-linux/.config',
        setting => $setting,
        value   => $value,
      }
    }
  }

  nest::lib::src_repo { '/usr/src/u-root-linux':
    url     => 'https://gitlab.joyfullee.me/nest/forks/linux.git',
    ref     => $nest::kernel_revision,
    require => Class['nest::base::kernel_git'],
  }
  ~>
  nest::lib::build { 'u-root-linux':
    args      => 'LOCALVERSION= olddefconfig Image',
    defconfig => $defconfig,
    dir       => '/usr/src/u-root-linux',
    makeargs  => "ARCH=${nest::base::kernel::arch}",
  }
}
