require 'spec_helper'

describe 'nest::host::kestrel::tailscale' do
  let(:pre_condition) do
    <<~PUPPET
      class firewalld::reload {}
      include firewalld::reload
      define systemd::manage_unit ($unit_entry, $service_entry, $install_entry) {}
    PUPPET
  end

  on_supported_os.each do |os, facts|
    next unless os.match?(%r{^gentoo-})

    context "on #{os}" do
      let(:facts) { facts.merge(is_container: false) }

      it { is_expected.to compile.with_all_deps }
      it { is_expected.to contain_service('tailscaled').that_requires('Service[luna-gitlab-guard]') }

      it 'checks and applies preferences only after the daemon and helper are ready' do
        is_expected.to contain_exec('luna-gitlab-tailscale-preferences')
          .with_command('/usr/bin/python3 /usr/local/sbin/nest-tailscale-config')
          .with_unless('/usr/bin/test -x /usr/local/sbin/nest-tailscale-config && /usr/local/sbin/nest-tailscale-config --check')
          .that_requires('Service[tailscaled]')
          .that_requires('File[/usr/local/sbin/nest-tailscale-config]')
      end

      context 'when building the Stage 3 image' do
        let(:facts) { super().merge(build: 'stage3', is_container: true, systemd: false) }

        it { is_expected.to compile.with_all_deps }
        it { is_expected.not_to contain_exec('luna-gitlab-tailscale-preferences') }
        it { is_expected.to contain_file('/usr/local/sbin/nest-tailscale-config') }
        it { is_expected.to contain_file('/etc/systemd/system/tailscaled.service.d/nest.conf') }
        it { is_expected.to contain_file('/etc/firewalld/policies/luna-gitlab.xml') }
        it { is_expected.to contain_service('luna-gitlab-guard').that_requires('File[/etc/nest/luna-gitlab.nft]') }
      end
    end
  end
end
