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

  # Stage1 carries the builder's parallelism and multi-GPU defaults.
  $settings = {
    'MAKEOPTS'            => '-j2',
    'EMERGE_DEFAULT_OPTS' => '--jobs=1',
    'AMDGPU_TARGETS'      => 'gfx1151',
  }
  $settings.each |$key, $value| {
    file_line { "gufo-${key}":
      path   => '/etc/portage/make.conf',
      match  => "^${key}=",
      line   => "${key}=\"${value}\"",
      before => Nest::Lib::Package[$packages],
    }
  }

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
      # HIP translation units share Owl's RAM with the running inference service.
      'CARGO_BUILD_JOBS=2 cmake --build build --parallel 2 --target gufo',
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
