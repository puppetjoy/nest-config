class nest::gui::terminals {
  case $facts['os']['family'] {
    'Gentoo': {
      if $facts['profile']['variant'] == 'mobile' {
        # Stage 1 refreshes inherit world. Drop this once all supported
        # mobile bases contain the Gentoo category move.
        if $facts['build'] == 'stage1' {
          file_line { 'deselect-legacy-ghostty':
            ensure => absent,
            path   => '/var/lib/portage/world',
            line   => 'x11-terms/ghostty',
            tag    => 'profile',
          }
        }

        nest::lib::package { 'gui-terms/ghostty':
          ensure => installed,
        }
      } else {
        nest::lib::package { 'x11-terms/rxvt-unicode':
          ensure => installed,
          use    => [
            '256-color',
            'alt-font-width',
            'fading-colors', # required for 'perl'
            'perl',
            'secondary-wheel',
            'sgrmouse',
            'unicode3',
            '-vanilla',
            'xft',
          ],
        }

        nest::lib::package { 'x11-terms/xterm':
          ensure => installed,
          env    => { 'EXTRA_ECONF' => '--enable-double-buffer' },
        }

        # Stage 1 refreshes inherit world. Drop this once all supported
        # workstation bases contain the Gentoo category moves.
        if $facts['build'] == 'stage1' and $facts['profile']['variant'] == 'workstation' {
          file_line { 'deselect-legacy-foot':
            ensure => absent,
            path   => '/var/lib/portage/world',
            line   => 'gui-apps/foot',
            tag    => 'profile',
          }
          file_line { 'deselect-legacy-alacritty':
            ensure => absent,
            path   => '/var/lib/portage/world',
            line   => 'x11-terms/alacritty',
            tag    => 'profile',
          }
        }

        nest::lib::package { [
          'gui-terms/foot',
          'gui-terms/alacritty',
        ]:
          ensure => installed,
        }

        nest::lib::package { [
          'x11-misc/urxvt-font-size',
          'x11-misc/urxvt-perls',
        ]:
          require => Nest::Lib::Package['x11-terms/rxvt-unicode'],
        }
      }
    }

    'Darwin': {
      package { [
        'ghostty',
        'kitty',
      ]:
        ensure => installed,
      }
    }
  }
}
