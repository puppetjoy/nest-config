require 'spec_helper'
require 'yaml'

RSpec.describe 'Star Hermes approval policy' do
  let(:repo_root) { File.expand_path('../..', __dir__) }
  let(:owl_data) { YAML.safe_load_file(File.join(repo_root, 'data/host/owl.yaml'), aliases: true) }
  let(:star) { owl_data.fetch('nest::app::hermes::instances').fetch('star') }

  it 'discovers the existing user agent for ordinary SSH while keeping GitLab profile-local' do
    expect(star.fetch('ssh_auth_sock')).to eq('/run/user/1000/ssh-agent.socket')
    expect(star.fetch('environment').fetch('GIT_SSH_COMMAND')).to include('-F /home/joy/.hermes/profiles/star/.ssh/config')
    expect(star.fetch('ssh_config_content')).to include('IdentityFile /home/joy/.hermes/profiles/star/.ssh/id_ed25519', 'IdentitiesOnly yes', 'AddKeysToAgent no')
    expect(owl_data.fetch('nest::app::hermes::instances').fetch('beryl')).not_to have_key('ssh_auth_sock')
  end

  it 'gates only sudo through the managed Star command policy plugin' do
    expect(star.fetch('approval_mode')).to eq('off')
    expect(star).not_to have_key('command_allowlist')
    expect(star.fetch('enabled_plugins')).to include('star-command-policy')
  end
end
