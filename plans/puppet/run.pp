# Initiate and wait for a Puppet run
#
# @param targets A list of targets to run Puppet on
# @param build Toggle additional build functionality in the Puppet run
# @param environment The Puppet environment to use
# @param noop Run Puppet in noop mode
# @param force_kernel_install Regenerate the boot payload without rebuilding an unchanged kernel
# @param skip_module_rebuild Skip kernel module rebuild
# @param skip_tags Exclude resources with these tags during a guarded apply
# @param tags Only apply resources with these tags
# @param expected_revision Exact configuration revision for a guarded run
# @param catalog_sha256 Digest of a trusted catalog staged on the target
# @param force_kernel_build Rebuild from the existing configuration even without a refresh event
plan nest::puppet::run (
  TargetSpec                            $targets,
  Optional[Enum['kernel']]              $build                = undef,
  Optional[String]                      $environment          = undef,
  Boolean                               $noop                 = false,
  Boolean                               $force_kernel_install = false,
  Boolean                               $skip_module_rebuild  = false,
  Array[String]                         $skip_tags            = [],
  Array[String]                         $tags                 = [],
  Optional[Pattern[/\A[0-9a-f]{40}\z/]] $expected_revision    = undef,
  Optional[Pattern[/\A[0-9a-f]{64}\z/]] $catalog_sha256       = undef,
  Boolean                               $force_kernel_build   = false,
) {
  if $force_kernel_build and $build != 'kernel' {
    fail_plan('Forcing a kernel build requires build=kernel')
  }
  if ($expected_revision == undef) != ($catalog_sha256 == undef) {
    fail_plan('Expected revision and catalog digest must be provided together')
  }
  $nodes = get_targets($targets)
  if $expected_revision != undef and ($nodes.length != 1 or
      $environment != "accepted_${expected_revision}" or empty($tags) or $build != undef or $force_kernel_install) {
    fail_plan('Guarded catalogs require one Unix target, the exact accepted environment, and explicit tags')
  }
  $catalog_env = $expected_revision ? {
    undef   => {},
    default => { 'PUPPET_EXPECTED_REVISION' => $expected_revision, 'PUPPET_CATALOG_SHA256' => $catalog_sha256 },
  }
  if $force_kernel_build {
    $build_env = { 'FACTER_build' => $build, 'FACTER_force_kernel_build' => 1 }
  } elsif $build {
    $build_env = { 'FACTER_build' => $build }
  } else {
    $build_env = {}
  }

  if $force_kernel_install {
    $install_env = { 'FACTER_force_kernel_install' => 1 }
  } else {
    $install_env = {}
  }

  if $skip_module_rebuild {
    $skip_env = { 'FACTER_skip_module_rebuild' => 1 }
  } else {
    $skip_env = {}
  }

  if !empty($environment) {
    $environment_args = ['--environment', $environment]
  } else {
    $environment_args = []
  }

  if $noop {
    $noop_args = ['--noop']
  } else {
    $noop_args = []
  }

  if !empty($tags) {
    $tags_args = ['--tags', $tags.join(',')]
  } else {
    $tags_args = []
  }

  if !empty($skip_tags) {
    $skip_tags_args = ['--skip_tags', $skip_tags.join(',')]
  } else {
    $skip_tags_args = []
  }

  $nodes.each |$target| {
    run_script('nest/scripts/run_puppet.sh', $target, 'Run Puppet', {
      _env_vars => $catalog_env + $build_env + $install_env + $skip_env + {
        'PUPPET_EXTRA_ARGS' => shellquote($environment_args + $noop_args + $tags_args + $skip_tags_args),
      },
      _run_as   => 'root',
    })
  }
}
