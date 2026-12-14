class nest::base::users {
  case $facts['os']['family'] {
    'Gentoo': {
      file { '/bin/zsh':
        ensure => file,
        mode   => '0755',
        owner  => 'root',
        group  => 'root',
      }

      nest::lib::package { 'app-shells/zsh':
        ensure => installed,
      }

      group {
        $nest::user:
          gid => '1000';
        'media':
          gid => '1001',
        ;
      }

      # Useradd wants to create home directories by default.  We can explicitly
      # control this behavior with the 'managehome' attribute.
      file_line { 'login.defs-create_home':
        path  => '/etc/login.defs',
        line  => 'CREATE_HOME no',
        match => '^CREATE_HOME ',
      }

      user {
        default:
          managehome => false,
          require    => File_line['login.defs-create_home'],
        ;

        'root':
          shell    => '/bin/zsh',
          require  => File['/bin/zsh'],
          password => $nest::pw_hash,
        ;

        $nest::user:
          uid      => '1000',
          gid      => $nest::user,
          groups   => ['wheel'],
          home     => "/home/${nest::user}",
          comment  => $nest::user_fullname,
          shell    => '/bin/zsh',
          password => $nest::pw_hash,
          require  => Nest::Lib::Package['app-shells/zsh'],
        ;

        'media':
          uid     => '1001',
          gid     => 'media',
          home    => '/dev/null',
          comment => 'Media Services',
          shell   => '/sbin/nologin',
        ;
      }

      # Early stages often have hidden files blocking vcsrepo initialization
      exec { '/bin/rm -rf /root':
        unless => '/usr/bin/test -d /root/.git',
        before => File['/root'],
      }

      file {
        '/root':
          ensure => directory,
          mode   => '0700',
          owner  => 'root',
          group  => 'root',
          before => Vcsrepo['/root'],
        ;

        "/home/${nest::user}":
          ensure => directory,
          mode   => '0755',
          owner  => $nest::user,
          group  => $nest::user,
          before => Vcsrepo["/home/${nest::user}"],
        ;
      }

      $homes = {
        'root'      => '/root',
        $nest::user => "/home/${nest::user}",
      }
    }

    'Darwin': {
      $homes = {
        'root'      => '/var/root',
        $nest::user => "/Users/${nest::user}",
      }
    }
  }

  $dotfiles_git_source = 'https://gitlab.joyfullee.me/joy/dotfiles.git'

  $homes.each |$user, $home_dir| {
    exec { "set-dotfiles-remote-${home_dir}":
      command => "/usr/bin/git -C ${home_dir} remote set-url origin ${dotfiles_git_source}",
      onlyif  => "/bin/test -d ${home_dir}/.git",
      unless  => "/bin/test \"$(/usr/bin/git -C ${home_dir} remote get-url origin)\" = '${dotfiles_git_source}'",
      user    => $user,
      before  => Vcsrepo[$home_dir],
    }

    vcsrepo { $home_dir:
      ensure   => latest,
      provider => git,
      source   => $dotfiles_git_source,
      revision => 'main',
      user     => $user,
    }
    ~>
    exec { "refresh-${home_dir}":
      environment => "HOME=${home_dir}",
      command     => "${home_dir}/.refresh",
      user        => $user,
      onlyif      => "/bin/test -x ${home_dir}/.refresh",
      refreshonly => true,
      subscribe   => Class['nest::base::puppet'],
    }

    if $nest::ssh_private_keys[$user] {
      file { "${home_dir}/.ssh/id_ed25519":
        mode      => '0600',
        owner     => $user,
        content   => $nest::ssh_private_keys[$user],
        show_diff => false,
        require   => Vcsrepo[$home_dir],
      }
    } else {
      file { "${home_dir}/.ssh/id_ed25519":
        ensure => absent,
      }
    }
  }
}
