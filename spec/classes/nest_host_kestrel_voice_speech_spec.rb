require 'spec_helper'

describe 'nest::host::kestrel::voice_speech' do
  let(:pre_condition) do
    <<~PUPPET
      class apache::mod::proxy {}
      class apache::mod::proxy_http {}
      define apache::mod () {}
      define nest::lib::reverse_proxy ($destination, $ssl, $timeout, $extra_params) {}
      class nest::base::containers {}
    PUPPET
  end

  on_supported_os.each do |os, facts|
    next unless os.match?(%r{^gentoo-})

    context "on #{os}" do
      let(:facts) { facts.merge(is_container: false, podman_version: '5.0.0') }

      it { is_expected.to compile.with_all_deps }
      it { is_expected.to contain_file('/usr/local/lib/nest-speech.py').that_notifies('Service[container-voice-speech]') }

      context 'when building the Stage 3 image' do
        let(:facts) { super().merge(build: 'stage3', is_container: true, systemd: false) }

        it { is_expected.to compile.with_all_deps }
        it { is_expected.to contain_file('/usr/local/lib/nest-speech.py').without_notify }
        it { is_expected.to contain_file('/var/lib/bge-speech.lock') }
        it { is_expected.not_to contain_service('container-voice-speech') }
      end
    end
  end
end
