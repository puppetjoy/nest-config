# frozen_string_literal: true

# Bolt catch_errors only handles Bolt errors, not arbitrary Puppet rendering errors.
Puppet::Functions.create_function(:'nest::build::stage1_final') do
  dispatch :stage1_final do
    param 'Target', :target
    param 'Array[String, 3, 3]', :repo_args
    block_param 'Callable[0, 0]', :apply_stage
  end

  def stage1_final(target, repo_args)
    phase = 'apply'
    failed = []
    results = yield
    raise Puppet::Error unless results.count == 1

    report = results.first.report
    report.fetch('resource_statuses').each_value do |resource|
      failed << resource if resource['failed'] && failed.size < 8
    end
    raise Puppet::Error unless results.ok && report['status'] != 'failed' && failed.empty?

    phase = 'report'
    call_function('nest::print_report', results)
    phase = 'repo-check'
    check = call_function('run_script', 'nest/build/freeze-repos.py', target, { 'arguments' => ['check'] + repo_args })
    raise Puppet::Error unless check.count == 1 && check.ok
  rescue StandardError
    retained = retain_failure(target, phase, failed)
    state = retained ? 'retained' : 'unavailable'
    raise Puppet::Error, "Stage 1 final #{phase} failed; diagnostic #{state}", cause: nil
  end

  def retain_failure(target, phase, failed)
    lines = ["phase=#{phase}"] + failed.map { |resource| location(resource) }
    # Only hex crosses the shell boundary. Exclusive creation directly under /
    # refuses existing files, links, devices and mounts without opening them.
    payload = (lines.join("\n") + "\n").unpack1('H*')
    writer = 'import os,sys; data=bytes.fromhex(sys.argv[1]); ' \
             'fd=os.open("/.nest-stage1-failure",os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600); ' \
             'n=os.write(fd,data); os.close(fd); sys.exit(n!=len(data))'
    written = call_function('run_command', "python3 -I -c '#{writer}' #{payload}", target, 'Record Stage 1 failure', { '_catch_errors' => true })
    written.count == 1 && written.ok
  rescue StandardError
    false
  end

  def location(resource)
    type = resource['resource_type']
    type = 'Other' unless ['File', 'Package', 'Service', 'Exec', 'User', 'Group', 'Notify', 'Mount', 'File_line', 'Augeas', 'Vcsrepo', 'Cron', 'Symlink'].include?(type)
    line = resource['line']
    path = resource['file'].to_s[%r{(?:\A|/)(manifests/(?:[a-z0-9_]+/)*[a-z0-9_]+\.pp)\z}, 1]
    return type unless path && path.size <= 120 && line.is_a?(Integer) && line.between?(1, 999_999)
    return type unless File.file?(File.join(closure_scope.environment.module('nest').path, path))

    "#{type} #{path}:#{line}"
  end
end
