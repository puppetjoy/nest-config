class nest::gui::xorg {
  if $facts['os']['family'] == 'Gentoo' {
    nest::lib::package { 'x11-base/xorg-server':
      ensure => installed,
    }

    contain nest::gui::keyboard
    contain nest::gui::xresources

    $monitor_layout       = $nest::monitor_layout
    $primary_monitor      = $nest::primary_monitor
    $monitors_conf_ensure = $monitor_layout ? {
      []      => 'absent',
      default => 'present',
    }

    file { '/etc/X11/xorg.conf.d/10-monitors.conf':
      ensure  => $monitors_conf_ensure,
      mode    => '0644',
      owner   => 'root',
      group   => 'root',
      content => template('nest/xorg/monitors.conf.erb'),
    }

    file { '/etc/X11/xorg.conf.d/10-libinput.conf':
      mode    => '0644',
      owner   => 'root',
      group   => 'root',
      content => template('nest/xorg/libinput.conf.erb'),
    }

    nest::lib::package { [
      'x11-apps/mesa-progs',
      'x11-apps/xev',
      'x11-apps/xhost',
      'x11-apps/xinput',
      'x11-apps/xkill',
      'x11-apps/xlogo',
      'x11-apps/xmodmap',
      'x11-apps/xrandr',
      'x11-apps/xsetroot',
      'x11-apps/xwininfo',
      'x11-misc/xdotool',
    ]:
      ensure => installed,
    }


    # Load i2c-dev for controlling monitors
    file { '/etc/modules-load.d/i2c-dev.conf':
      mode    => '0644',
      owner   => 'root',
      group   => 'root',
      content => "i2c-dev\n",
    }

    nest::lib::package { 'app-misc/ddcutil':
      ensure => installed,
    }


    # XXX cleanup
    file { [
      '/etc/X11/xinit/xinitrc.d/99-setxkbmap',
      '/etc/X11/xinit/xinitrc.d/10-scaling',
    ]:
      ensure => absent,
    }
  }
}
