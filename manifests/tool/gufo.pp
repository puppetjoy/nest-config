# @summary Build the Gufo inference server for Owl's Strix Halo GPU.
class nest::tool::gufo (
  Pattern[/\A[0-9a-f]{40}\z/] $revision,
  Array[String[1], 1]         $rocm_keywords,
) {
  $packages = [
    'dev-build/cmake',
    'dev-build/ninja',
    'dev-lang/rust',
    'dev-libs/icu',
    'dev-util/hip',
    'dev-util/hipcc',
    'media-libs/libwebp',
    'sci-libs/hipBLAS',
    'sci-libs/hipBLASLt',
    'sci-libs/hipCUB',
    'sci-libs/rocBLAS',
  ]

  # Install the entire closure's policy before even the first emerge.
  package_accept_keywords { $rocm_keywords:
    accept_keywords => '~amd64',
    before          => Nest::Lib::Package[$packages],
  }

  # Give one emerge at a time the container's CPU budget. Expand the Nest
  # profile defaults (including --usepkg) instead of inheriting builder jobs.
  $jobs = assert_type(Integer[1], pick($facts['available_cpus'], $facts['processors']['count']))
  $load_limit = $jobs + 1
  $settings = {
    'MAKEOPTS'            => "-j${jobs}",
    'NINJAOPTS'           => "-j${jobs}",
    'EMERGE_DEFAULT_OPTS' => "\${EMERGE_DEFAULT_OPTS} --jobs=1 --load-average=${load_limit}",
    'AMDGPU_TARGETS'      => 'gfx1151',
  }
  $settings.each |$key, $value| {
    file_line { "gufo-${key}":
      path   => '/etc/portage/make.conf',
      match  => "^${key}=",
      line   => "${key}=\"${value}\"",
      before => Exec['gufo-build-limits'],
    }
  }

  exec { 'gufo-build-limits':
    command   => '/usr/sbin/portageq envvar -v EMERGE_DEFAULT_OPTS MAKEOPTS NINJAOPTS AMDGPU_TARGETS',
    logoutput => true,
    before    => Nest::Lib::Package[$packages],
  }

  notice("Gufo: ${jobs} CPUs; Cargo first, then CMake/Ninja with ${jobs} jobs and one Cargo recheck slot")
  nest::lib::package { $packages:
    ensure => installed,
    before => Nest::Lib::Build['gufo'],
  }

  nest::lib::src_repo { '/usr/src/gufo':
    url => 'https://github.com/gufo-org/gufo.git',
    ref => $revision,
  }
  ~>
  nest::lib::build { 'gufo':
    dir     => '/usr/src/gufo',
    distcc  => false,
    command => [
      "test $(git rev-parse HEAD) = ${revision}",
      ['cmake -S . -B build -G Ninja',
        '-DCMAKE_BUILD_TYPE=Release',
        '-DCMAKE_HIP_ARCHITECTURES=gfx1151',
        '-DENGINE_ENABLE_HIP=ON',
        '-DGUFO_EXTENSIONS=qwen4_35b_a3b',
        '-DGUFO_RELEASE_VERSION=0.42.0',
        "-DGUFO_REVISION=${revision}",
      ].join(' '),
      # The upstream custom target always runs. Warm its cache separately so
      # a full Cargo build never competes with the parallel HIP compilation.
      "CARGO_BUILD_JOBS=${jobs} cmake --build build --parallel 1 --target gufo_rust_cargo",
      "CARGO_BUILD_JOBS=1 cmake --build build --parallel ${jobs} --target gufo",
      'build/gufo --version',
    ],
  }

  file { '/usr/local/bin/gufo':
    ensure  => file,
    source  => '/usr/src/gufo/build/gufo',
    mode    => '0755',
    require => Nest::Lib::Build['gufo'],
  }

  file { '/usr/src/gufo/build':
    ensure  => absent,
    force   => true,
    recurse => true,
    require => File['/usr/local/bin/gufo'],
  }
}
