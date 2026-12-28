class nest::host::falcon {
  $talon_public_key = 'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIKJ3ZH2elB6c0ors9H/mxWrJY1aXKzA4XxA6YCe3rpj9 talon@joyfullee.me'

  include nest::lib::toolchains

  nest::lib::package { 'dev-util/nvidia-cuda-toolkit':
    binpkg   => false,
    unstable => true,
    use      => ['debugger', 'profiler', 'sanitizer'],
    tag      => 'cuda_development',
  }

  # A boolean applies to every NVIDIA output without replacing the monitor layout.
  file { '/etc/X11/xorg.conf.d/20-falcon-nvidia-composition.conf':
    ensure  => file,
    mode    => '0644',
    owner   => 'root',
    group   => 'root',
    content => @(XORG),
      Section "OutputClass"
          Identifier "Falcon NVIDIA composition pipeline"
          MatchDriver "nvidia-drm"
          Option "ForceCompositionPipeline" "On"
      EndSection
      | XORG
    tag     => 'falcon_display',
  }

  # Install for future starts without disrupting the running compositor.
  file { '/etc/systemd/user/picom.service.d':
    ensure => directory,
    mode   => '0755',
    owner  => 'root',
    group  => 'root',
    tag    => 'falcon_display',
  }
  ->
  file { '/etc/systemd/user/picom.service.d/90-falcon-nvidia.conf':
    ensure  => file,
    mode    => '0644',
    owner   => 'root',
    group   => 'root',
    content => "[Service]\nExecStart=\nExecStart=/usr/bin/picom --backend=glx --vsync\n",
    tag     => 'falcon_display',
  }

  file { '/root/.ssh/letsencrypt-rsync.sh':
    ensure  => file,
    mode    => '0755',
    owner   => 'root',
    group   => 'root',
    content => @(SCRIPT),
      #!/usr/bin/env zsh
      #
      # Lets Encrypt rsync wrapper
      # Prevent Talon gateway sync access from running anything except rsync
      # into /etc/letsencrypt

      if [[ $SSH_ORIGINAL_COMMAND != 'rsync '*' . /etc/letsencrypt/'* ]]; then
          print "Denied: ${SSH_ORIGINAL_COMMAND}" >&2
          exit 1
      fi

      exec "${(z)SSH_ORIGINAL_COMMAND}"
      | SCRIPT
  }

  file_line { 'falcon-root-authorized-key-talon-letsencrypt-rsync-from-gateway':
    path    => '/root/.ssh/authorized_keys',
    line    => "from=\"172.22.0.3\",command=\"/root/.ssh/letsencrypt-rsync.sh\",restrict ${talon_public_key}",
    match   => 'from="172\.22\.0\.3",command="/root/\.ssh/letsencrypt-rsync\.sh",restrict ssh-ed25519 .* talon@joyfullee\.me',
    require => File['/root/.ssh/letsencrypt-rsync.sh'],
  }
}
