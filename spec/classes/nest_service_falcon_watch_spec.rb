require 'spec_helper'

describe 'falcon_watch_fixture', type: :class do
  let(:node) { 'falcon-console' }
  # Construct the Sensitive value in Puppet rather than serializing it through Ruby.
  let(:pre_condition) do
    <<~PUPPET
      class falcon_watch_fixture {
        class { 'nest::service::falcon_watch': key => Sensitive('fixture') }
      }
    PUPPET
  end

  context 'in a Stage 3 image' do
    let(:facts) { { build: 'stage3', is_container: true, systemd: false } }

    it { is_expected.to compile.with_all_deps }
    it { is_expected.not_to contain_exec('falcon-watch-reload') }
    it { is_expected.to contain_file('/usr/local/lib/falcon-watch/watch.py').with_ensure('file').without_notify }

    ['watch', 'bmc', 'sol'].each do |unit|
      name = "falcon-#{unit}.service"
      path = "/etc/systemd/system/#{name}"
      it { is_expected.to contain_file(path).with_ensure('file').without_notify }
      it { is_expected.to contain_service(name).with(provider: 'systemd_offline', enable: true).without(:ensure, :subscribe).that_requires("File[#{path}]") }
    end
  end

  context 'on the live console' do
    let(:facts) { { is_container: false, systemd: true } }

    it { is_expected.to compile.with_all_deps }
    it { is_expected.to contain_exec('falcon-watch-reload').with_refreshonly(true).that_requires('Group[falcon-watch]') }
    it { is_expected.to contain_file('/etc/falcon-watch.key').that_notifies('Exec[falcon-watch-reload]') }

    ['watch', 'bmc', 'sol'].each do |unit|
      name = "falcon-#{unit}.service"
      path = "/etc/systemd/system/#{name}"
      refresh = (unit == 'sol') ? "File[#{path}]" : 'Exec[falcon-watch-reload]'
      it { is_expected.to contain_file(path).that_notifies('Exec[falcon-watch-reload]') }
      it { is_expected.to contain_service(name).with(ensure: 'running', enable: true).that_requires('Exec[falcon-watch-reload]').that_subscribes_to(refresh) }
    end
  end
end
