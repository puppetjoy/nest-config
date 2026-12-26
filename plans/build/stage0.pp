# @summary Build updated Gentoo Stage 3 images containing OpenVox
#
# Use bin/build script to run this plan!
#
# @param container Build container name
# @param cpu Build for this CPU architecture
# @param build Build the image
# @param candidate Candidate publication token; publish no ordinary aliases and return verified normal/debug digest refs
# @param deploy Deploy the image
# @param emerge_default_opts Override default emerge options (e.g. --jobs=4)
# @param from_image Build starting from this image
# @param init Initialize the build container
# @param makeopts Override make flags (e.g. -j4)
# @param qemu_user_targets CPU architectures to emulate
# @param registry Container registry to push to
# @param registry_username Username for registry
# @param registry_password Password for registry
# @param registry_password_var Environment variable for registry password
# @param repo_revisions Complete gentoo/nest/haskell commit pins; isolated repositories, no sync; Nest bases only
plan nest::build::stage0 (
  String           $container,
  String           $cpu,
  Boolean          $build                 = true,
  Optional[String] $candidate             = undef,
  Boolean          $deploy                = false,
  Optional[String] $emerge_default_opts   = undef,
  String           $from_image            = "nest/stage0:${cpu}",
  Boolean          $init                  = true,
  Optional[String] $makeopts              = undef,
  Array[String]    $qemu_user_targets     = lookup('nest::build::qemu_user_targets', default_value => []),
  String           $registry              = lookup('nest::build::registry', default_value => 'localhost'),
  Optional[String] $registry_username     = lookup('nest::build::registry_username', default_value => undef),
  Optional[String] $registry_password     = lookup('nest::build::registry_password', default_value => undef),
  String           $registry_password_var = 'NEST_REGISTRY_PASSWORD',
  Optional[Hash]   $repo_revisions        = undef,
) {
  $debug_volume = "${container}-debug"
  if $candidate != undef {
    assert_type(Pattern[/\A[a-z0-9][a-z0-9._-]{0,100}\z/], $candidate)
    assert_type(Pattern[/\A[a-z0-9][a-z0-9._:\/-]*@sha256:[0-9a-f]{64}\z/], $from_image)
    unless $build and $deploy and $init and $registry != 'localhost' and $from_image !~ /gentoo/ {
      fail('Candidate Stage 0 publication requires build, deploy, init, an exact existing Nest base and a remote registry')
    }
  }
  if $repo_revisions != undef {
    assert_type(Struct[{
      'gentoo'  => Pattern[/\A[0-9a-f]{40}\z/],
      'nest'    => Pattern[/\A[0-9a-f]{40}\z/],
      'haskell' => Pattern[/\A[0-9a-f]{40}\z/],
    }], $repo_revisions)
    assert_type(Pattern[/\A[a-z0-9][a-z0-9._:\/-]*@sha256:[0-9a-f]{64}\z/], $from_image)
    unless $build and $init and $from_image !~ /gentoo/ {
      fail('Frozen Stage 0 repositories require build, init and an exact existing Nest base; Gentoo bootstrap is not supported')
    }
    $repos_volume = "${container}-frozen-repos"
    $repos_volume_options = ':nocopy'
    $repo_args = [$repo_revisions['gentoo'], $repo_revisions['nest'], $repo_revisions['haskell']]
  } else {
    $repos_volume = "${container}-repos" # cached between legacy builds only
    $repos_volume_options = ''
  }
  $target = Target.new(name => $container, uri => "podman://${container}")
  $qemu_args = $qemu_user_targets.map |$arch| { "--volume=/usr/bin/qemu-${arch}:/usr/bin/qemu-${arch}:ro" }.join(' ')

  if $deploy {
    if $registry_username {
      $registry_password_env = system::env($registry_password_var)
      if $registry_password_env {
        $registry_password_real = $registry_password_env
      } elsif $registry_password {
        $registry_password_real = $registry_password
      } else {
        $registry_password_real = prompt('Registry password', 'sensitive' => true).unwrap
      }

      run_command("podman login --username=${registry_username} --password-stdin ${registry} <<< \$registry_password", 'localhost', 'Login to registry', _env_vars => {
        'registry_password' => $registry_password_real,
      })
    }
  }

  if $init {
    run_command("podman rm -f ${container}", 'localhost', 'Stop and remove existing build container')
    run_command("podman volume rm -f ${debug_volume}", 'localhost', 'Remove existing debug volume')
    if $repo_revisions != undef {
      run_command("podman volume rm -f ${repos_volume}", 'localhost', 'Remove previous isolated build repositories')
    }

    # Use Nest DNS like the config image/CI runners, not Podman's public fallback.
    # Note: initial LANG applies to all downstream containers
    $podman_create_cmd = @("CREATE"/L)
      podman create \
      --env=GOTOOLCHAIN=local \
      --dns=172.22.4.3 \
      --env=LANG \
      --init \
      --name=${container} \
      --pull=always \
      --volume=/nest:/nest \
      --volume=${debug_volume}:/usr/lib/debug \
      --volume=${repos_volume}:/var/db/repos${repos_volume_options} \
      ${qemu_args} \
      ${from_image.shellquote} \
      sleep infinity
      | CREATE

    run_command($podman_create_cmd, 'localhost', 'Create build container')
  }

  if $build {
    run_command("podman start ${container}", 'localhost', 'Start build container')

    $emerge_env = {
      'ACCEPT_KEYWORDS'     => '~*', # latest version on all architectures
      'DISTDIR'             => '/nest/portage/distfiles',
      'EMERGE_DEFAULT_OPTS' => "${emerge_default_opts} --usepkg --usepkg-exclude=dev-perl/*",
      'FEATURES'            => '-ipc-sandbox -pid-sandbox -network-sandbox -usersandbox',
      'MAKEOPTS'            => $makeopts,
      'PKGDIR'              => "/nest/portage/packages/${cpu}",
    }

    # Prepare the base image for OpenVox
    if $repo_revisions != undef {
      run_script('nest/build/freeze-repos.py', $target, arguments => ['prepare'] + $repo_args)
    } elsif $from_image =~ /gentoo/ {
      run_command('sed -i "s@^sync-uri =.*@sync-uri = rsync://rsync.us.gentoo.org/gentoo-portage/@" /usr/share/portage/config/repos.conf', $target, 'Use Gentoo US rsync mirror')
      run_command('rm -rf /var/db/repos/gentoo/.git', $target, 'Prepare Gentoo repo for rsync')
      run_command('emerge --sync', $target, 'Sync Portage tree')
    } else {
      run_command('eix-sync -aq', $target, 'Sync Portage repos')
    }

    # sys-filesystem is not an OpenVox dependency; retain it in world.
    # Match the selected interpreter for bootstrap/apply_prep, not a fixed slot.
    $ruby_target = run_command('/usr/bin/ruby -e \'puts "ruby#{RUBY_VERSION.split(".")[0, 2].join}"\'', $target, 'Find selected Ruby target').first.value['stdout'].strip
    $runtime_env = $emerge_env + { 'RUBY_TARGETS' => $ruby_target }
    if $from_image =~ /gentoo/ {
      run_command('emerge --verbose app-admin/openvox app-portage/eix dev-ruby/sys-filesystem', $target, 'Install configuration runtime', _env_vars => $runtime_env)
      # Raw Gentoo has no Nest profile yet. Bootstrap providers without world
      # roots until apply_prep installs the overlay and we select its profile.
      run_command('emerge --oneshot --verbose dev-ruby/ruby-shadow dev-ruby/ruby-augeas', $target, 'Bootstrap OpenVox providers', _env_vars => $runtime_env)
      run_command('eix-update', $target, 'Update package database')
    } else {
      run_command('emerge --verbose dev-ruby/sys-filesystem', $target, 'Retain Stage 1 filesystem library', _env_vars => $runtime_env)
    }
    run_script('nest/build/stage0-runtime.rb', $target, 'Check selected Ruby runtime', _timeout => 120)

    # Set up the build environment
    $target.apply_prep
    $target.add_facts({
      'build'               => 'stage0',
      'emerge_default_opts' => $emerge_default_opts,
      'makeopts'            => $makeopts,
      'profile'             => {},
    })

    # Run Puppet to configure Portage, distcc, and locale
    apply($target, '_description' => 'Configure Portage') {
      include nest
    }.nest::print_report

    if $repo_revisions != undef {
      run_script('nest/build/freeze-repos.py', $target, arguments => ['check'] + $repo_args)
    }

    # Rebuild the image with our profile
    run_command("eselect profile set nest:${cpu}/server", $target, 'Set profile')
    run_command('emerge --info', $target, 'Show Portage configuration')
    # A fresh Stage 0 lacks a native compiler; resolving @world directly can
    # bootstrap Rust through old slots all the way to a self-dependency.
    # Older binpkgs may have changed-deps metadata after a tree sync; limit
    # that override to this preinstall and retain USE/ABI/dependency checks.
    # The 32-bit ARM profile deliberately masks source Rust in favor of rust-bin.
    unless $cpu in ['arm1176', 'cortex-a8'] {
      $rust_command = 'emerge --oneshot --usepkgonly --binpkg-changed-deps=n --binpkg-respect-use=y dev-lang/rust'
      $rust_plan = run_command("${rust_command} --pretend --verbose --color=n", $target, 'Resolve native Rust binpkg', _env_vars => $emerge_env).first.value['stdout']
      unless $rust_plan =~ /(?m)^\s*\[binary[^\n]*\]\s+dev-lang\/rust-[0-9]/ {
        fail("No compatible native Rust binpkg resolved for ${cpu}; stop before @world")
      }
      run_command($rust_command, $target, 'Preinstall native Rust binpkg', _env_vars => $emerge_env)
    }
    if $from_image =~ /gentoo/ {
      run_command('emerge --emptytree --verbose --usepkg-exclude=dev-perl/* @world', $target, 'Rebuild all packages', _env_vars => { 'RUBY_TARGETS' => $ruby_target })
    } else {
      $world = 'emerge --deep --newuse --update --verbose --with-bdeps=y --usepkg-exclude=dev-perl/* @world'
      if $candidate != undef and $repo_revisions != undef and $cpu =~ /\Asifive-u74\z/ {
        # Retire this GCC and LLVM trial after one frozen graph. Exclusive
        # creation preserves existing files; any unlink failure stops publication.
        $update = @("TRIAL")
          python3 -c '
          from contextlib import ExitStack
          from pathlib import Path
          import subprocess
          import sys

          portage = Path("/etc/portage")
          name = "nest-stage0-sifive-distcc-timeout"
          with ExitStack() as cleanup:
              env = portage / "env" / name
              mapping = portage / "package.env" / name
              with env.open("x") as fragment:
                  cleanup.callback(env.unlink)
                  print("DISTCC_IO_TIMEOUT=900", file=fragment)
              with mapping.open("x") as fragment:
                  cleanup.callback(mapping.unlink)
                  print("sys-devel/gcc", name, file=fragment)
                  print("llvm-core/llvm", name, file=fragment)
              result = subprocess.run(sys.argv[1:])
          sys.exit(result.returncode)
          ' ${world}
          |- TRIAL
      } else {
        $update = $world
      }
      run_command($update, $target, 'Update packages', _env_vars => { 'RUBY_TARGETS' => $ruby_target })
    }
    # Require OpenVox to retain its providers before removing unused packages.
    run_script('nest/build/stage0-runtime.rb', $target, 'Check OpenVox provider dependencies', arguments => ['--provider-dependencies'], _timeout => 120)
    run_command('emerge --depclean', $target, 'Remove unused packages')

    # Exercise the inventory interpreter, facts, native bindings and user
    # provider after cleanup, before either normal or debug image is published.
    # Providers must remain dependency-owned, not accumulate new world roots.
    run_script('nest/build/stage0-runtime.rb', $target, 'Check post-depclean Stage 1 runtime', arguments => ['--dependency-owned-providers', '--provider-dependencies'], _timeout => 120)

    if $repo_revisions != undef {
      run_script('nest/build/freeze-repos.py', $target, arguments => ['check'] + $repo_args)
    }

    run_command("podman stop ${container}", 'localhost', 'Stop build container')
  }

  if $deploy {
    $output_tag = $candidate ? {
      undef   => $cpu,
      default => "candidate-${candidate}",
    }
    $image = "${registry}/nest/stage0:${output_tag}"
    run_command("podman commit --change CMD=/bin/bash --squash ${container} ${image}", 'localhost', 'Commit build container')

    $debug_container = "${container}-debug"
    $debug_image = "${registry}/nest/stage0/debug:${output_tag}"
    run_command("podman run --name=${debug_container} --volume=${debug_volume}:/usr/lib/.debug:ro ${qemu_args} ${image} cp -a /usr/lib/.debug/. /usr/lib/debug", 'localhost', 'Copy debug symbols')
    run_command("podman commit --change CMD=/bin/bash ${debug_container} ${debug_image}", 'localhost', 'Commit debug container')
    run_command("podman rm ${debug_container}", 'localhost', 'Remove debug container')

    if $candidate != undef {
      $normal_ref = run_script('nest/build/publish-image.sh', 'localhost', arguments => [$image]).first.value['stdout'].strip
      $debug_ref = run_script('nest/build/publish-image.sh', 'localhost', arguments => [$debug_image]).first.value['stdout'].strip
      assert_type(Pattern[/\A[a-z0-9][a-z0-9._:\/-]*@sha256:[0-9a-f]{64}\z/], $normal_ref)
      assert_type(Pattern[/\A[a-z0-9][a-z0-9._:\/-]*@sha256:[0-9a-f]{64}\z/], $debug_ref)
      if $normal_ref.split('@')[-1] == $debug_ref.split('@')[-1] {
        fail('Candidate normal/debug publication must return distinct content digests')
      }
      return({ 'normal' => $normal_ref, 'debug' => $debug_ref })
    } elsif $registry != 'localhost' {
      run_command("podman push ${image}", 'localhost', "Push ${image}")
      run_command("podman push ${debug_image}", 'localhost', "Push ${debug_image}")
    }
  }
}
