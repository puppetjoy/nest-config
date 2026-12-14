require 'spec_helper'
require 'yaml'

RSpec.describe 'Hermes main model assignments' do
  let(:repo_root) { File.expand_path('../..', __dir__) }
  let(:owl_data) { YAML.safe_load_file(File.join(repo_root, 'data/host/owl.yaml'), aliases: true) }
  let(:instances) { owl_data.fetch('nest::app::hermes::instances') }

  it 'assigns the requested GPT-6 main models' do
    expect(instances.fetch('talon')).to include(
      'model_provider' => 'openai-codex',
      'model_name' => 'gpt-6.3-astra',
    )
    expect(instances.fetch('star')).to include(
      'model_provider' => 'openai-codex',
      'model_name' => 'gpt-6.2-astra',
    )
    expect(instances.fetch('quill')).to include(
      'model_provider' => 'copilot',
      'model_name' => 'gpt-6.1-terra',
    )
  end

  it 'preserves maximum-window native policy for both canonical Codex models' do
    { 'talon' => 'gpt-6.3-astra', 'star' => 'gpt-6.2-astra' }.each do |profile, model|
      expect(instances.fetch(profile)).to include(
        'compression_thresholds' => { "openai-codex:#{model}" => 0.98 },
        'compression_tokens' => 840_000,
        'responses_threshold' => 800_000,
      )
    end
  end

  it 'aligns the Talon Wizard and delegation with its primary model without changing shared delegation' do
    talon = instances.fetch('talon')
    expect(talon.fetch('kanban_wizard').fetch('model')).to include(
      'provider' => talon.fetch('model_provider'),
      'model' => talon.fetch('model_name'),
    )
    expect(talon.fetch('delegation_model')).to eq(talon.fetch('model_name'))
    expect(talon).not_to have_key('delegation_provider')
    expect(owl_data).to include(
      'nest::app::hermes::delegation_provider' => 'openai-codex',
      'nest::app::hermes::delegation_model' => 'gpt-6-luna',
    )
    expect(instances.fetch('star')).not_to have_key('delegation_model')
  end

  it 'keeps the Star fallback compressor large enough not to clamp native compaction' do
    expect(instances.fetch('star')).to include('auxiliary_compress_model' => 'gpt-6-luna-900k')
  end

  it 'moves hosted helper routes to GPT-6 Luna while leaving Beryl local' do
    expect(instances.fetch('beryl')).to include(
      'model_provider' => 'custom:llama-qwen',
      'model_name' => 'qwen-3.6',
    )
    expect(instances.fetch('star')).not_to have_key('auxiliary_provider')
    expect(instances.fetch('star')).not_to have_key('delegation_provider')
    expect(instances.fetch('quill')).to include(
      'auxiliary_provider' => 'copilot',
      'auxiliary_compress_model' => 'gpt-6-luna',
      'auxiliary_extract_model' => 'gpt-6-luna',
      'auxiliary_title_model' => 'gpt-6-luna',
      'delegation_provider' => 'copilot',
      'delegation_model' => 'gpt-6-luna',
    )
    expect(instances.fetch('quill')).not_to have_key('auxiliary_reasoning_effort')
    expect(instances.fetch('quill')).not_to have_key('delegation_reasoning_effort')
  end
end
