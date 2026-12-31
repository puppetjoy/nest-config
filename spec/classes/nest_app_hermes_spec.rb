require 'spec_helper'
require 'yaml'

describe 'nest::app::hermes' do
  on_supported_os.each do |os, facts|
    next unless os.match?(%r{^gentoo-})

    context 'with production and development GitLab MR note pollers enabled' do
      let(:facts) do
        facts.merge(systemd_version: '255')
      end

      let(:pre_condition) do
        <<~PUPPET
          class python (
            Boolean $manage_python_package = true,
            Boolean $manage_pip_package    = true,
            Boolean $manage_venv_package   = true,
          ) {}

          define python::pyvenv (
            $ensure      = present,
            $version     = 'system',
            $python_path = '/usr/bin/python3',
            $owner       = 'root',
            $group       = 'root',
          ) {
            exec { "python_virtualenv_${title}":
              command => '/bin/true',
              creates => "${title}/bin/activate",
            }
          }

          define python::pip (
            $ensure      = present,
            $pkgname     = $title,
            $extras      = [],
            $virtualenv  = undef,
            $environment = [],
          ) {}

          class { 'nest':
            kernel_tag      => 'stable/v6.18.21',
            nestfs_hostname => 'nestfs.example.com',
            openvpn_servers => [],
            classes         => [],
          }
        PUPPET
      end

      let(:params) do
        {
          gitlab_mr_note_poller_enabled: true,
          gitlab_mr_note_dev_enabled: true,
          instances: {
            'talon' => {
              'soul_content' => 'test soul',
              'gitlab_enabled' => true,
              'gitlab_token' => 'fixture-token',
              'ssh_auth_sock' => '/run/user/1000/ssh-agent.socket',
              'terminal' => { 'backend' => 'local', 'env_passthrough' => ['EXAMPLE_TOOLCHAIN'] },
            },
          },
        }
      end

      let(:production_service_path) { '/home/joy/.config/systemd/user/hermes-agent-request-gitlab-mr-notes.service' }
      let(:development_service_path) { '/home/joy/.config/systemd/user/hermes-agent-request-gitlab-mr-notes-dev.service' }
      let(:production_timer_path) { '/home/joy/.config/systemd/user/hermes-agent-request-gitlab-mr-notes.timer' }
      let(:development_timer_path) { '/home/joy/.config/systemd/user/hermes-agent-request-gitlab-mr-notes-dev.timer' }

      it { is_expected.to compile }

      it 'keeps the session reasoning effort and answer depth for dictation' do
        config = YAML.safe_load(catalogue.resource('File', '/home/joy/.hermes/profiles/talon/managed-config.yaml')[:content], aliases: true)

        expect(config.fetch('voice').fetch('concise_responses')).to be(false)
        expect(config.fetch('auxiliary').fetch('voice_chat').fetch('reasoning_effort')).to eq('')
      end

      it 'keeps the Native Wizard disabled with empty routing by default' do
        config = YAML.safe_load(catalogue.resource('File', '/home/joy/.hermes/profiles/talon/managed-config.yaml')[:content], aliases: true)

        expect(config.fetch('kanban')).to eq('dispatch_in_gateway' => true, 'wizard' => { 'enabled' => false, 'boards' => [], 'model' => {}, 'integrations' => [] })
      end
      context 'with an explicit per-instance Wizard route' do
        let(:wizard) { { 'enabled' => true, 'boards' => ['agent-requests-dev'], 'model' => { 'provider' => 'openai-codex', 'model' => 'fixture-model' }, 'integrations' => ['fixture'] } }
        let(:params) { super().merge(instances: super()[:instances].merge('talon' => super()[:instances]['talon'].merge('kanban_wizard' => wizard), 'other' => { 'soul_content' => 'other' })) }

        it 'passes routing only to the selected instance without changing dispatch ownership' do
          config = YAML.safe_load(catalogue.resource('File', '/home/joy/.hermes/profiles/talon/managed-config.yaml')[:content], aliases: true)
          other = YAML.safe_load(catalogue.resource('File', '/home/joy/.hermes/profiles/other/managed-config.yaml')[:content], aliases: true)

          expect(config.fetch('kanban')).to eq('dispatch_in_gateway' => true, 'wizard' => wizard)
          expect(other.fetch('kanban').fetch('wizard')).to eq('enabled' => false, 'boards' => [], 'model' => {}, 'integrations' => [])
        end
        context 'with a credential in the model route' do
          let(:wizard) { super().merge('model' => { 'api_key' => 'forbidden-fixture' }) }

          it { is_expected.to compile.and_raise_error(%r{kanban_wizard}) }
        end
      end
      it 'keeps interactive entry points on the managed installation' do
        ['hermes', 'hermes-agent', 'hermes-acp'].each do |entry|
          expect(catalogue).to contain_file("/home/joy/.local/bin/#{entry}").with_ensure('absent').that_requires('File[/usr/local/bin/hermes]')
          expect(catalogue).to contain_file("/usr/local/bin/#{entry}").with_ensure('file')
        end
      end
      it 'keeps both GitLab MR note timers' do
        expect(catalogue).to contain_file(production_timer_path).with_ensure('file')
        expect(catalogue).to contain_file(development_timer_path).with_ensure('file')
      end
      it { is_expected.to contain_python__pyvenv('/opt/hermes-agent/venv').with_python_path('/usr/bin/python3.14').that_requires('Package[dev-lang/python:3.14]') }
      it 'checks a new virtualenv through an existing shell before its interpreter exists' do
        guard = catalogue.resource('Exec', 'python_virtualenv_/opt/hermes-agent/venv')[:unless]

        expect(guard).to eq("/bin/sh -c \"test -x /opt/hermes-agent/venv/bin/python && /opt/hermes-agent/venv/bin/python -c 'import sys; assert sys.version_info[:2] == (3, 14)'\"")
      end
      it { is_expected.to contain_exec('build_hermes_tui').that_requires('Class[nodejs]') }
      it 'checks the source, upstream releases and locked export before doing work' do
        expect(catalogue.resource('Exec', 'sync_hermes_source')[:unless]).to end_with(' --check')
        expect(catalogue.resource('Exec', 'fetch_hermes_release_metadata')[:unless]).to include('--check-tags https://github.com/NousResearch/hermes-agent.git')
        export = catalogue.resource('Exec', 'export_hermes_external_requirements')
        expect(export[:unless]).to eq(export[:command].sub('hermes-export ', 'hermes-export --check '))
      end

      context 'on Owl' do
        let(:node) { 'owl' }

        [true, false].each do |container|
          context "with Flight Deck snapshots and is_container set to #{container}" do
            let(:facts) { super().merge(is_container: container) }
            let(:params) { super().merge(pm_enabled: true, instances: super()[:instances].merge('star' => { 'soul_content' => 'test star' })) }
            let(:pre_condition) { container ? super() + "file { '/var/lib/systemd/linger/joy': ensure => file }" : super() }
            let(:post_condition) { 'include nest::service::flight_deck_snapshot' }
            let(:home) { '/home/joy/.hermes' }
            let(:parent) { "#{home}/flight-deck" }

            it { is_expected.to compile.with_all_deps }

            it 'creates the private export parent between the managed home and snapshots' do
              expect(catalogue).to contain_file(parent).with(ensure: 'directory', owner: 'joy', group: 'joy', mode: '0700')
              expect(catalogue).to contain_file(parent).that_requires("File[#{home}]").that_comes_before("File[#{parent}/snapshots]")
            end
          end
        end

        context 'in an offline image' do
          let(:facts) { super().merge(is_container: true) }
          let(:pre_condition) { super() + "file { '/var/lib/systemd/linger/joy': ensure => file }" }
          let(:params) { super().merge(pm_enabled: true, instances: super()[:instances].merge('star' => { 'soul_content' => 'test star' })) }
          let(:wants) { '/home/joy/.config/systemd/user/default.target.wants' }

          it { is_expected.to compile.with_all_deps }
          it { is_expected.to contain_file("#{wants}/hermes-gateway@talon.service").with_ensure('absent') }
          it { is_expected.to contain_file("#{wants}/hermes-gateway.service").with_target('../hermes-gateway.service').that_requires("File[#{wants}]") }

          it 'keeps shared directories in the service class, outside individual gateway and timer resources' do
            [wants, '/home/joy/.config/systemd/user/timers.target.wants'].each do |path|
              expect(catalogue).to contain_file(path).with(ensure: 'directory', owner: 'joy', group: 'joy', mode: '0755')
              expect(catalogue.adjacent(catalogue.resource('Class', 'Nest::App::Hermes::Service')).map(&:ref)).to include("File[#{path}]")
            end
          end
        end

        [true, false].each do |pm|
          context "with pm_enabled set to #{pm}" do
            let(:params) { super().merge(pm_enabled: pm, instances: super()[:instances].merge('star' => { 'soul_content' => 'test star' })) }

            it 'sets host toolchain policy on the shared gateway only in external mode' do
              service = catalogue.resource('Systemd::Manage_unit', 'hermes-gateway.service')[:service_entry]
              expect(service).not_to have_key('EnvironmentFile')
              policy = service.fetch('Environment').grep(%r{^(HERMES_INSTALL_ROOT|UV_PYTHON_DOWNLOADS|UV_PYTHON_PREFERENCE)=})
              expected = pm ? [] : ['HERMES_INSTALL_ROOT=/opt/hermes-agent/src', 'UV_PYTHON_DOWNLOADS=never', 'UV_PYTHON_PREFERENCE=only-system']
              expect(policy).to match_array(expected)
            end

            it 'sets the frontend search path only through the exec path' do
              expected = pm ? ['/bin', '/usr/bin', '/usr/sbin'] : ['/opt/hermes-agent/pnpm/node_modules/.bin', '/usr/bin', '/bin', '/usr/sbin']
              ['build_hermes_tui', 'build_hermes_webapp'].each do |name|
                build = catalogue.resource('Exec', name)
                expect(build[:path]).to eq(expected)
                expect(build[:environment].grep(%r{^PATH=})).to be_empty
              end
            end
          end
        end
      end

      it 'uses the shared frontend builder for pnpm source revisions' do
        expect(catalogue).to contain_exec('install_hermes_pnpm').that_requires('Exec[sync_hermes_source]').that_comes_before('Exec[build_hermes_tui]')
        build = catalogue.resource('Exec', 'build_hermes_tui')
        expect(build[:command]).to include('pnpm-lock.yaml', 'hermes-frontend-build build', 'npm ci')
        expect(build[:unless]).to include('pnpm-lock.yaml', 'hermes-frontend-build check')
        expect(build[:environment]).to include('UV_PYTHON_DOWNLOADS=never', 'UV_PYTHON_PREFERENCE=only-system')
      end
      it 'installs and checks the accepted lock with system UV instead of re-resolving plain pip extras' do
        export = catalogue.resource('Exec', 'export_hermes_external_requirements')[:command]
        install = catalogue.resource('Exec', 'install_hermes_agent')
        broker = catalogue.resource('Exec', 'install_hermes_agent_request_broker')[:command]

        expect(export).to include('/usr/bin/uv export', '--locked', '--extra all --extra telegram --extra firecrawl', '--no-emit-project')
        expect(install[:command]).to include('--requirements /opt/hermes-agent/.external-runtime-requirements.txt', '--overrides /opt/hermes-agent/.external-runtime-requirements.txt')
        expect(install[:command]).to include('editable_mode=compat', 'honcho-ai==2.8.0')
        expect(install[:unless]).to include('/usr/bin/uv sync', '--locked', '--inexact --check', '--no-python-downloads')
        expect(install[:unless]).not_to include('--no-managed-python')
        ['export_hermes_external_requirements', 'install_hermes_agent', 'install_hermes_agent_request_broker'].each do |name|
          environment = catalogue.resource('Exec', name)[:environment]
          expect(environment).to include('UV_PYTHON_DOWNLOADS=never', 'UV_PYTHON_PREFERENCE=only-system')
          expect(environment).not_to include('UV_NO_MANAGED_PYTHON=1')
        end
        expect(install[:environment]).to include('UV_PROJECT_ENVIRONMENT=/opt/hermes-agent/venv')
        expect(install[:require].map(&:to_s)).to include('Exec[export_hermes_external_requirements]')
        expect(broker).to include('--requirements /opt/hermes-agent/.external-runtime-requirements.txt', '--overrides /opt/hermes-agent/.external-runtime-requirements.txt')
        expect(catalogue.resource('Python::Pip', 'hermes-agent-telegram-deps')).to be_nil
        expect(catalogue.resource('Python::Pip', 'hermes-agent-honcho-deps')).to be_nil
        expect(catalogue.resource('Exec', 'install_hermes_agent_browser')).to be_nil
        expect(catalogue.resource('Nest::Lib::Package', 'www-client/google-chrome')[:ensure]).to eq('absent')
      end
      it 'renders the configured SSH agent once in the private worker environment' do
        env = catalogue.resource('File', '/home/joy/.hermes/profiles/talon/systemd.env')
        expect(env[:mode]).to eq('0600')
        expect(env[:content].lines.map(&:strip).grep(%r{^SSH_AUTH_SOCK=})).to eq(['SSH_AUTH_SOCK=/run/user/1000/ssh-agent.socket'])
      end

      it 'carries external ownership from managed entry points to engineering terminal children' do
        policy = ['HERMES_INSTALL_ROOT=/opt/hermes-agent/src', 'UV_PYTHON_DOWNLOADS=never', 'UV_PYTHON_PREFERENCE=only-system']
        env = catalogue.resource('File', '/home/joy/.hermes/profiles/talon/systemd.env')[:content]
        config = YAML.safe_load(catalogue.resource('File', '/home/joy/.hermes/profiles/talon/managed-config.yaml')[:content], aliases: true)

        policy.each do |entry|
          expect(env.lines.map(&:strip)).to include(entry)
          ['/usr/local/bin/hermes', '/opt/hermes-agent/bin/hermes-python'].each do |path|
            expect(catalogue.resource('File', path)[:content]).to include("export #{entry}")
          end
        end
        expect(config.fetch('terminal').fetch('env_passthrough')).to include('EXAMPLE_TOOLCHAIN', *policy.map { |entry| entry.split('=').first })
        expect(config.fetch('terminal').fetch('backend')).to eq('local')
        profile_wrapper = catalogue.resource('File', '/usr/local/bin/talon')[:content]
        expect(profile_wrapper).to include("os.environ['HERMES_INSTALL_ROOT'] = '/opt/hermes-agent/src'", "os.environ['UV_PYTHON_DOWNLOADS'] = 'never'",
                                           "os.environ['UV_PYTHON_PREFERENCE'] = 'only-system'")
      end
      it 'enables the broker and selected Firefox browser plugins in the external ownership mode' do
        config = YAML.safe_load(catalogue.resource('File', '/home/joy/.hermes/profiles/talon/managed-config.yaml')[:content], aliases: true)

        expect(config.fetch('plugins').fetch('enabled')).to include('camofox', 'nest-agent-request-broker')
        expect(config.fetch('platform_toolsets').fetch('telegram')).to include('browser', 'camofox')
        expect(catalogue).to contain_file('/home/joy/.hermes/profiles/talon/plugins/camofox').with_target('/opt/hermes-agent/extracted-plugins/camofox')
      end
      it { is_expected.to contain_exec('sync_hermes_source').that_requires('Vcsrepo[/opt/hermes-agent/src]') }
      it { is_expected.to contain_exec('sync_hermes_source').that_comes_before('File[/opt/hermes-agent/src/tools/secure_browser_tool.py]') }
      it { is_expected.to contain_exec('sync_hermes_source').that_comes_before('File[/opt/hermes-agent/src/tools/agent_request_tool.py]') }
      it { is_expected.to contain_exec('sync_hermes_source').that_comes_before('Exec[build_hermes_tui]') }
      it 'refreshes gateways for real runtime and glab changes, not UI build receipts' do
        subscriptions = catalogue.resource('Exec', 'restart_hermes_gateway_talon')[:subscribe].map(&:to_s)

        expect(subscriptions).to include('Exec[install_hermes_agent]', 'Exec[install_hermes_agent_request_broker]', 'Exec[configure_hermes_glab_talon]')
        expect(subscriptions).not_to include('Exec[build_hermes_tui]')
        expect(catalogue.resource('Exec', 'restart_hermes_gateway_talon')[:refreshonly]).to be true
        expect(catalogue.resource('File', '/home/joy/.hermes/profiles/talon/glab/config.yml')[:replace]).to be false
      end
      it { is_expected.to contain_file(production_timer_path).with_ensure('file') }
      it { is_expected.to contain_file(development_timer_path).with_ensure('file') }
      it { is_expected.to contain_systemd__user_service('hermes-agent-request-gitlab-mr-notes').with_unit('hermes-agent-request-gitlab-mr-notes.timer') }
      it { is_expected.to contain_systemd__user_service('hermes-agent-request-gitlab-mr-notes-dev').with_unit('hermes-agent-request-gitlab-mr-notes-dev.timer') }

      it 'isolates the production poller board and GitLab host' do
        content = catalogue.resource('File', production_service_path)[:content]

        expect(content).to include('Environment=AGENT_REQUEST_KANBAN_BOARD=agent-requests')
        expect(content).to include('Environment=GITLAB_URL=https://gitlab.joyfullee.me')
        expect(content).to include('--board agent-requests --gitlab-url https://gitlab.joyfullee.me')
        expect(content).not_to include('agent-requests-dev')
        expect(content).not_to include('gitlab-test.eyrie')
      end

      it 'isolates the development poller board and GitLab host' do
        content = catalogue.resource('File', development_service_path)[:content]

        expect(content).to include('Environment=AGENT_REQUEST_KANBAN_BOARD=agent-requests-dev')
        expect(content).to include('Environment=GITLAB_URL=https://gitlab-test.eyrie')
        expect(content).to include('--board agent-requests-dev --gitlab-url https://gitlab-test.eyrie')
        expect(content).not_to match(%r{AGENT_REQUEST_KANBAN_BOARD=agent-requests(?:\s|$)})
        expect(content).not_to include('gitlab.joyfullee.me')
      end

      context 'with the coordinated PM cutover explicitly activated' do
        let(:params) do
          super().merge(pm_enabled: true, git_commit: 'a' * 40, broker_git_ref: 'b' * 40)
        end

        it { is_expected.to compile.with_all_deps }
        it { is_expected.not_to contain_python__pyvenv('/opt/hermes-agent/venv') }
        it { is_expected.not_to contain_python__pip('hermes-agent-honcho-deps') }
        it { is_expected.to contain_class('nest::app::hermes::extracted_plugins') }
        it { is_expected.to contain_exec('install_hermes_agent').that_requires('Class[nest::app::hermes::extracted_plugins]') }

        it 'uses PM launch selection for gateway and profile commands' do
          wrapper = catalogue.resource('File', '/usr/local/bin/talon')[:content]
          service = catalogue.resource('Systemd::Manage_unit', 'hermes-gateway@.service')[:service_entry]

          expect(wrapper).to include('/opt/hermes-agent/bin/hermes-python')
          expect(wrapper).not_to include('/venv/bin/hermes')
          expect(service['ExecStart']).to include('/opt/hermes-agent/bin/hermes-python -m hermes_cli.main')
          expect(wrapper).not_to include("os.environ['UV_PYTHON_DOWNLOADS']")
        end

        it 'retains external plugin dependencies and migrates the selected browser toolset' do
          config = YAML.safe_load(catalogue.resource('File', '/home/joy/.hermes/profiles/talon/managed-config.yaml')[:content], aliases: true)

          expect(config.fetch('plugins').fetch('enabled')).to include('camofox', 'nest-agent-request-broker')
          expect(config.fetch('platform_toolsets').fetch('telegram')).to include('browser', 'camofox')
        end

        context 'with normal rolling core and broker refs' do
          let(:params) { super().merge(git_commit: :undef, git_ref: 'nest', broker_git_ref: 'main') }

          it { is_expected.to compile.with_all_deps }
          it { is_expected.not_to contain_exec('verify_hermes_source_ref_pin') }
          it { is_expected.to contain_exec('install_hermes_agent').that_requires('Exec[verify_hermes_pm_checkpoint]') }
          it { is_expected.to contain_file('/opt/hermes-agent/bin/hermes-python').that_requires('Exec[install_hermes_agent]') }
        end
      end
    end
  end
end
