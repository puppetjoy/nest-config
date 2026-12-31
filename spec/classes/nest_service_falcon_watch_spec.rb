require 'spec_helper'

describe 'nest::service::falcon_watch' do
  let(:node) { 'falcon-console' }
  let(:params) { { key: Puppet::Pops::Types::PSensitiveType::Sensitive.new('fixture') } }

  context 'in a Stage 3 image' do
    let(:facts) { { build: 'stage3', is_container: true, systemd: false } }

    it { is_expected.to compile.with_all_deps }
    it { is_expected.not_to contain_exec('falcon-watch-reload') }
    it { is_expected.to contain_file('/usr/local/lib/falcon-watch/watch.py').with(ensure: 'file', notify: nil) }

    %w[watch bmc sol].each do |unit|
      name = "falcon-#{unit}.service"
      path = "/etc/systemd/system/#{name}"
      it { is_expected.to contain_file(path).with(ensure: 'file', notify: nil) }
      it { is_expected.to contain_service(name).with(provider: 'systemd_offline', ensure: nil, enable: true, subscribe: nil).that_requires("File[#{path}]") }
    end
  end

  context 'on the live console' do
    let(:facts) { { is_container: false, systemd: true } }

    it { is_expected.to compile.with_all_deps }
    it { is_expected.to contain_exec('falcon-watch-reload').with_refreshonly(true).that_requires('Group[falcon-watch]') }
    it { is_expected.to contain_file('/etc/falcon-watch.key').that_notifies('Exec[falcon-watch-reload]') }

    %w[watch bmc sol].each do |unit|
      name = "falcon-#{unit}.service"
      path = "/etc/systemd/system/#{name}"
      refresh = (unit == 'sol') ? "File[#{path}]" : 'Exec[falcon-watch-reload]'
      it { is_expected.to contain_file(path).that_notifies('Exec[falcon-watch-reload]') }
      it { is_expected.to contain_service(name).with(ensure: 'running', enable: true).that_requires('Exec[falcon-watch-reload]').that_subscribes_to(refresh) }
    end
  end
end
