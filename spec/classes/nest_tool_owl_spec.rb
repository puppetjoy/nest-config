require 'spec_helper'

['blender', 'science'].each do |tool|
  describe "nest::tool::#{tool}", type: :class do
    let(:node) { 'owl' }
    let(:facts) { { networking: { hostname: 'owl' } } }

    # Otherwise rspec-puppet replaces the reported hostname with the certname.
    before(:each) { allow(RSpec.configuration).to receive(:derive_node_facts_from_nodename).and_return(false) }

    context 'on live Owl' do
      it { is_expected.to compile.with_all_deps }
    end

    context 'in the inactive Owl generation' do
      let(:facts) { { networking: { hostname: 'B' }, is_container: true, systemd: false } }

      it { is_expected.to compile.with_all_deps }
    end

    context 'when another node reports the Owl hostname' do
      let(:node) { 'falcon' }

      it { is_expected.to compile.and_raise_error(%r{requires? Owl}) }
    end
  end
end
