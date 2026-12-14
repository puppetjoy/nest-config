class nest::base::git {
  if $facts['os']['family'] == 'Gentoo' {
    # Do not use nest::lib::package due to init tag conflict with profile
    package { 'dev-vcs/git':
      ensure => installed,
    }
  }

  # Git should be installed before managing any Vcsrepos
  Class['nest::base::git'] -> Vcsrepo <| provider == git |>
}
