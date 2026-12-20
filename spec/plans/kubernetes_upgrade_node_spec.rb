require 'spec_helper'
require 'bolt_spec/plans'
require 'tmpdir'

RSpec.describe 'nest::kubernetes::upgrade_node maintenance boundary' do
  include BoltSpec::Plans

  let(:plan_modulepath) { Dir.mktmpdir('nest-upgrade-maintenance-spec-') }

  def modulepath
    [plan_modulepath, File.expand_path('../fixtures/modules', __dir__)]
  end

  around :each do |example|
    File.symlink(File.expand_path('../..', __dir__), File.join(plan_modulepath, 'nest'))
    example.run
  ensure
    FileUtils.remove_entry(plan_modulepath)
  end

  it 'refuses unknown roles before sync or installation' do
    allow_any_command.expect_call.be_called_times(1).always_return('stdout' => '')
    expect(run_plan('nest::kubernetes::upgrade_node', 'targets' => 'kestrel').value.kind).to eq('nest/worker-required')
  end

  it 'preserves verified worker upgrades' do
    allow_any_command.expect_call.be_called_times(3).always_return('stdout' => 'worker')
    expect(run_plan('nest::kubernetes::upgrade_node', 'targets' => 'fixture-worker', 'sync' => false, 'upgrade_kubelet' => false).ok?).to be(true)
  end
end
