Facter.add('available_cpus') do
  confine osfamily: 'Gentoo', is_container: true
  setcode do
    # Unlike processors.count, nproc respects the build process's affinity.
    Integer(Facter::Core::Execution.execute('/usr/bin/nproc'))
  end
end
