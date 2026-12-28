# @summary Build basic images intended for containers
#
# Use bin/build script to run this plan!
#
# @param container Build container name
# @param cpu Build for this CPU architecture
# @param variant Build for this Nest variant
# @param build Build the image
# @param candidate Candidate publication token; publish no ordinary aliases and return verified normal/debug digest refs
# @param deploy Deploy the image
# @param emerge_default_opts Override default emerge options (e.g. --jobs=4)
# @param from_image Exact normal base digest; requires from_image_debug and init=true
# @param from_image_debug Exact matching debug base digest; requires from_image
# @param id Build ID
# @param init Initialize the build container
# @param makeopts Override make flags (e.g. -j4)
# @param qemu_user_targets CPU architectures to emulate
# @param refresh Build from previous Stage 1 image
# @param registry Container registry to push to
# @param registry_username Username for registry
# @param registry_password Password for registry
# @param registry_password_var Environment variable for registry password
# @param repo_revisions Complete gentoo/nest/haskell commit pins; isolated repositories, no sync
plan nest::build::stage1 (
  String            $container,
  String            $cpu,
  String            $variant,
  Boolean           $build                 = true,
  Optional[String]  $candidate             = undef,
  Boolean           $deploy                = false,
  Optional[String]  $emerge_default_opts   = undef,
  Optional[String]  $from_image            = undef,
  Optional[String]  $from_image_debug      = undef,
  Optional[Numeric] $id                    = undef,
  Boolean           $init                  = true,
  Optional[String]  $makeopts              = undef,
  Array[String]     $qemu_user_targets     = lookup('nest::build::qemu_user_targets', default_value => []),
  Boolean           $refresh               = false,
  String            $registry              = lookup('nest::build::registry', default_value => 'localhost'),
  Optional[String]  $registry_username     = lookup('nest::build::registry_username', default_value => undef),
  Optional[String]  $registry_password     = lookup('nest::build::registry_password', default_value => undef),
  String            $registry_password_var = 'NEST_REGISTRY_PASSWORD',
  Optional[Hash]    $repo_revisions        = undef,
) {
  $debug_volume = "${container}-debug"
  if $candidate != undef {
    assert_type(Pattern[/\A[a-z0-9][a-z0-9._-]{0,100}\z/], $candidate)
    unless $build and $deploy and $init and $from_image and $from_image_debug and $registry != 'localhost' {
      fail('Candidate Stage 1 publication requires build, deploy, init, both exact bases and a remote registry')
    }
  }
  if ($from_image == undef) != ($from_image_debug == undef) {
    fail('Pinned Stage 1 bases require both from_image and from_image_debug')
  }
  if $from_image {
    assert_type(Pattern[/\A[a-z0-9][a-z0-9._:\/-]*@sha256:[0-9a-f]{64}\z/], $from_image)
    assert_type(Pattern[/\A[a-z0-9][a-z0-9._:\/-]*@sha256:[0-9a-f]{64}\z/], $from_image_debug)
    unless $init {
      fail('Pinned Stage 1 bases require init=true; an existing container has not consumed these inputs')
    }
  }
  if $repo_revisions != undef {
    assert_type(Struct[{
      'gentoo'  => Pattern[/\A[0-9a-f]{40}\z/],
      'nest'    => Pattern[/\A[0-9a-f]{40}\z/],
      'haskell' => Pattern[/\A[0-9a-f]{40}\z/],
    }], $repo_revisions)
    unless $build and $init and $from_image and $from_image_debug {
      fail('Frozen Stage 1 repositories require build, init and both exact bases')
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
    if $refresh {
      $default_image       = "nest/stage1/${variant}:${cpu}"
      $default_image_debug = "nest/stage1/${variant}/debug:${cpu}"
    } else {
      $default_image       = "nest/stage0:${cpu}"
      $default_image_debug = "nest/stage0/debug:${cpu}"
    }
    $base_image = pick($from_image, $default_image)
    $base_image_debug = pick($from_image_debug, $default_image_debug)

    run_command("podman rm -f ${container}", 'localhost', 'Stop and remove existing build container')
    run_command("podman volume rm -f ${debug_volume}", 'localhost', 'Remove existing debug volume')
    if $repo_revisions != undef {
      run_command("podman volume rm -f ${repos_volume}", 'localhost', 'Remove previous isolated build repositories')
    }

    $podman_debug_copy_cmd = @("COPY"/L)
      podman run \
      --name=${container} \
      --pull=always \
      --rm \
      --volume=${debug_volume}:/usr/lib/.debug \
      ${qemu_args} \
      ${base_image_debug.shellquote} \
      cp -a /usr/lib/debug/. /usr/lib/.debug
      | COPY

    run_command($podman_debug_copy_cmd, 'localhost', 'Repopulate debug volume')

    # Use Nest DNS like Stage 0/config images, not Podman's public fallback.
    $podman_create_cmd = @("CREATE"/L)
      podman create \
      --env=GOTOOLCHAIN=local \
      --dns=172.22.4.3 \
      --init \
      --name=${container} \
      --pids-limit=0 \
      --pull=always \
      --volume=/nest:/nest \
      --volume=${debug_volume}:/usr/lib/debug \
      --volume=${repos_volume}:/var/db/repos${repos_volume_options} \
      ${qemu_args} \
      ${base_image.shellquote} \
      sleep infinity
      | CREATE

    run_command($podman_create_cmd, 'localhost', 'Create build container')
  }

  if $build {
    run_command("podman start ${container}", 'localhost', 'Start build container')

    # Profile controls Portage and Puppet configurations
    if $repo_revisions != undef {
      run_script('nest/build/freeze-repos.py', $target, arguments => ['prepare'] + $repo_args)
    } else {
      run_command('eix-sync -aq', $target, 'Sync Portage repos')
    }
    run_command("eselect profile set nest:${cpu}/${variant}", $target, 'Set profile')

    # Set up the build environment
    $target.apply_prep
    $target.add_facts({
      'build'               => 'stage1',
      'emerge_default_opts' => $emerge_default_opts,
      'makeopts'            => $makeopts,
    })

    # Run Puppet to configure Portage and set up @world
    run_command('sh -c "echo profile > /.apply_tags"', $target, 'Set Puppet tags for profile run')
    apply($target, '_description' => 'Configure the profile') { include nest }.nest::print_report
    run_command('rm /.apply_tags', $target, 'Clear Puppet tags')
    if $repo_revisions != undef {
      run_script('nest/build/freeze-repos.py', $target, arguments => ['check'] + $repo_args)
    }
    run_command('emerge --info', $target, 'Show Portage configuration')

    # Resolve circular dependencies
    if !$refresh {
      if $variant in ['workstation', 'mobile'] {
        run_command('emerge --oneshot --verbose media-libs/harfbuzz media-libs/freetype media-libs/mesa media-libs/tiff', $target, 'Resolve media circular dependencies', _env_vars => {
          'USE' => '-avif -cairo -gdk-pixbuf -harfbuzz -sysprof -truetype -vaapi -webp',
        })
      }

      if $variant == 'workstation' {
        run_command('emerge --oneshot --verbose x11-misc/xdg-utils', $target, 'Resolve Plasma circular dependencies', _env_vars => {
          'USE' => '-plasma',
        })
      }
    }

    # Temporary frozen Zen 5 mobile trial: isolate each WebKitGTK slot before @world.
    if $repo_revisions != undef and $cpu =~ /\Azen5\z/ and $variant =~ /\Amobile\z/ {
      $trial = @(TRIAL)
        bash -eC -c '
          opts=$(portageq envvar MAKEOPTS)
          if [[ $opts != "-j80 -l33" ]]; then
            echo "Unexpected WebKitGTK trial MAKEOPTS: $opts" >&2
            exit 1
          fi
          envfile=/etc/portage/env/webkit-trial.conf
          mapping=/etc/portage/package.env/webkit-trial
          for path in "$envfile" "$mapping"; do
            if [[ -e $path || -L $path ]]; then
              echo "Refusing to overwrite $path" >&2
              exit 1
            fi
          done
          cleanup() {
            status=$?
            rm -f -- "${owned[@]}" || exit 1
            exit "$status"
          }
          owned=()
          trap cleanup EXIT
          exec 3> "$envfile"
          owned+=("$envfile")
          echo "MAKEOPTS=\"-j24 -l33\"" >&3
          exec 3> "$mapping"
          owned+=("$mapping")
          first="=net-libs/webkit-gtk-2.54.3-r410"
          second="=net-libs/webkit-gtk-2.54.3-r600"
          echo "$first webkit-trial.conf" >&3
          echo "$second webkit-trial.conf" >&3
          exec 3>&-
          emerge --oneshot --usepkg --verbose --exclude=net-libs/webkit-gtk:6 "$first"
          emerge --oneshot --usepkg --verbose --exclude=net-libs/webkit-gtk:4.1 "$second"
        '
        |- TRIAL
      run_command($trial, $target, 'Install WebKitGTK slots sequentially before world')
    }

    # Make the system consistent with the profile
    run_command('emerge --deep --newuse --update --verbose --with-bdeps=y @world', $target, 'Install packages')
    run_command('emerge --depclean', $target, 'Remove unused packages')

    # Apply the main configuration
    apply($target, '_description' => 'Configure the stage') { include nest }.nest::print_report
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
    $image = "${registry}/nest/stage1/${variant}:${output_tag}"
    run_command("podman commit --change CMD=/bin/zsh ${container} ${image}", 'localhost', 'Commit build container')

    $debug_container = "${container}-debug"
    $debug_image = "${registry}/nest/stage1/${variant}/debug:${output_tag}"
    run_command("podman run --name=${debug_container} --volume=${debug_volume}:/usr/lib/.debug:ro ${qemu_args} ${image} cp -a /usr/lib/.debug/. /usr/lib/debug", 'localhost', 'Copy debug symbols')
    run_command("podman commit --change CMD=/bin/zsh ${debug_container} ${debug_image}", 'localhost', 'Commit debug container')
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
