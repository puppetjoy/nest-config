class nest::base::gpu {
  $portage_video_cards = $facts['portage_video_cards'] ? {
    undef   => [],
    default => $facts['portage_video_cards'].split(' '),
  }
  $portage_use = $facts['portage_use'] ? {
    undef   => [],
    default => $facts['portage_use'].split(' '),
  }

  $video_cards = ($portage_video_cards + $nest::use.filter |$use_flag| {
    $use_flag =~ /^video_cards_/
  }.map |$use_flag| {
    regsubst($use_flag, '^video_cards_', '')
  }).sort.unique

  if 'nvidia' in $video_cards {
    nest::lib::package { 'x11-drivers/nvidia-drivers':
      ensure  => installed,
      binpkg  => false,
      require => Class['nest::base::kernel'],
      tag     => 'kernel',
    }

    # An installed userspace package does not imply that it has modules for
    # the kernel being built (for example, after booting a different ABI).
    if $facts['build'] and !str2bool($facts['skip_module_rebuild']) {
      $release = $nest::kernel_version.shellquote
      $module_check = @(CHECK/L)
        for module in nvidia nvidia-modeset nvidia-drm nvidia-uvm; do
          vermagic=$(/usr/sbin/modinfo -k %s -F vermagic "$module") || exit 1
          case "$vermagic" in %s' '*) ;; *) exit 1 ;; esac
        done
        | CHECK
      $nvidia_modules_match = sprintf($module_check, $release, $release)
      $source_matches = sprintf('test "$(/usr/bin/make -s -C /usr/src/linux LOCALVERSION= kernelrelease)" = %s', $release)
      $rebuild = '/usr/bin/emerge --buildpkg n --usepkg n --oneshot x11-drivers/nvidia-drivers'
      exec { 'build-nvidia-for-target-kernel':
        command  => "${source_matches} && ${rebuild} && ${nvidia_modules_match}",
        unless   => $nvidia_modules_match,
        provider => shell,
        timeout  => 0,
        require  => Nest::Lib::Package['x11-drivers/nvidia-drivers'],
        notify   => Class['nest::base::dracut'],
        tag      => 'kernel',
      }
    }

    User <| title == $nest::user |> {
      groups +> 'video',
    }
  }

  if $nest::kernel_config['CONFIG_VGA_SWITCHEROO'] {
    nest::lib::package { 'sys-power/switcheroo-control':
      ensure => installed,
    }
    ->
    service { 'switcheroo-control':
      enable => true,
    }
  }

  if 'vulkan' in [$portage_use, $nest::use].flatten {
    nest::lib::package { [
      'dev-util/vulkan-tools',
      'media-libs/mesa',
      'media-libs/vulkan-loader',
    ]:
      ensure => installed,
    }

    User <| title == $nest::user |> {
      groups +> 'render',
    }
  }

  if 'amdgpu' in $video_cards {
    nest::lib::package { 'sys-apps/amdgpu_top':
      ensure   => installed,
      unstable => true,
    }
  }

  if ['amdgpu', 'intel', 'nvidia'].any |$video_card| { $video_card in $video_cards } {
    nest::lib::package { 'sys-process/nvtop':
      ensure => installed,
    }
  }
}
