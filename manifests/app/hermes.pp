class nest::app::hermes (
  Stdlib::Absolutepath           $install_dir                    = '/opt/hermes-agent',
  String[1]                      $git_url                        = 'https://gitlab.joyfullee.me/nest/forks/hermes-agent.git',
  String[1]                      $git_ref                        = 'main',
  Optional[String[1]]            $git_commit                     = undef,
  Boolean                        $pm_enabled                     = false,

  Stdlib::Absolutepath           $ca_bundle_file                 = '/etc/ssl/certs/ca-certificates.crt',
  String[1]                      $broker_git_url                 = 'https://gitlab.joyfullee.me/nest/hermes-agent-request-broker.git',
  String[1]                      $broker_git_ref                 = 'origin/main',
  String[1]                      $agent_request_kanban_board     = 'agent-requests',
  Boolean                        $gitlab_mr_note_poller_enabled  = false,
  String[1]                      $gitlab_mr_note_poller_profile  = 'talon',
  String[1]                      $gitlab_mr_note_poller_interval = '1min',
  Boolean                        $gitlab_mr_note_dev_enabled     = false,
  String[1]                      $gitlab_mr_note_dev_board       = 'agent-requests-dev',
  Stdlib::HTTPUrl                $gitlab_mr_note_dev_url         = 'https://gitlab-test.eyrie',
  Boolean                        $star_order_refresh_enabled     = true,
  String[1]                      $star_order_refresh_profile     = 'star',
  String[1]                      $star_order_refresh_interval    = '6h',
  Boolean                        $patternkit_session_enabled     = false,
  Optional[Sensitive[String[1]]] $patternkit_session_token       = undef,
  Optional[Sensitive[String[1]]] $firefox_bridge_token           = undef,
  String[1]                      $gitlab_url                     = 'https://gitlab.joyfullee.me',
  Optional[Sensitive[String[1]]] $gitlab_token                   = undef,
  Optional[Sensitive[String[1]]] $agent_request_gitlab_joy_token = undef,
  String[1]                      $firecrawl_api_url              = 'https://firecrawl.eyrie',
  String[1]                      $searxng_url                    = 'https://searxng.eyrie',
  Optional[String[1]]            $browser_camofox_url            = undef,
  Optional[Sensitive[String[1]]] $telegram_bot_token             = undef,
  Optional[Sensitive[String[1]]] $openrouter_api_key             = undef,
  Optional[Sensitive[String[1]]] $voice_tools_openai_key         = undef,
  String[1]                      $telegram_allowed               = '8756212310',
  String[1]                      $telegram_home                  = '8756212310',
  Optional[String[1]]            $telegram_bot_username          = undef,
  Optional[String[1]]            $telegram_bot_id                = undef,
  Boolean                        $telegram_rich_messages         = false,
  Boolean                        $streaming_enabled              = true,
  Enum[auto,edit,off]            $streaming_transport            = 'edit',
  String[1]                      $model_provider                 = 'openai-codex',
  String[1]                      $model_name                     = 'gpt-5.6-sol',
  String[1]                      $model_base_url                 = 'https://chatgpt.com/backend-api/codex',
  Optional[String[1]]            $model_api_mode                 = undef,
  Optional[String[1]]            $agent_reasoning_effort         = undef,
  Hash[String[1], Any]           $providers                      = {},
  String[1]                      $auxiliary_provider             = 'openai-codex',
  String[1]                      $auxiliary_compress_model       = 'gpt-6-luna',
  String[1]                      $auxiliary_extract_model        = 'gpt-6-luna',
  String[1]                      $auxiliary_title_model          = 'gpt-6-luna',
  String[1]                      $delegation_provider            = 'openai-codex',
  String[1]                      $delegation_model               = 'gpt-6-luna',
  Optional[String[1]]            $image_gen_provider             = undef,
  Optional[String[1]]            $image_gen_model                = undef,
  Integer[1]                     $compression_timeout            = 120,
  Boolean                        $responses_native               = true,
  Integer[1]                     $responses_threshold            = 200000,
  Integer[1]                     $web_extract_timeout            = 360,
  String[1]                      $dashboard_bind_host            = '0.0.0.0',
  Optional[String[1]]            $dashboard_oauth_client_id      = undef,
  Optional[String[1]]            $dashboard_oauth_portal_url     = undef,
  Hash[String[1], Any]           $terminal                       = {},
  Hash[String[1], String[1]]     $environment                    = {},
  Array[String[1]]               $toolsets                       = [
    'agent_directory',
    'agent_requests',
    'browser',
    'clarify',
    'code_execution',
    'computer_use',
    'cronjob',
    'delegation',
    'file',
    'google_workspace',
    'image_gen',
    'kanban',
    'memory',
    'secure_browser',
    'session_search',
    'skills',
    'terminal',
    'todo',
    'tts',
    'vision',
    'web',
  ],
  Hash[String[1], Hash]          $instances                      = {},
  Hash[String[1], Hash]          $instance_secrets               = {},
  Boolean                        $maintenance_layout_enabled     = false,
  Boolean                        $stage_kanban_storage           = false,
  Boolean                        $stage_system_manager_templates = false,
  Boolean                        $select_system_manager          = false,
  Boolean                        $stage_co_located_state_root    = false,
  Boolean                        $stage_owl_inventory            = false,
) {
  # Keep a single managed root. Changing its value requires a coordinated
  # migration of the runtime, external consumers and backup/restore.
  $managed_home = "/home/${nest::user}/.hermes"

  if $stage_owl_inventory and (!$maintenance_layout_enabled or $trusted['certname'] != 'owl') {
    fail('The Owl ledger inventory requires the Owl maintenance layout')
  }

  case $facts['os']['family'] {
    'Gentoo': {
      if $maintenance_layout_enabled {
        class { 'nest::app::hermes::admission_layout':
          service_user        => $nest::user,
          service_group       => $nest::user,
          stage_owl_inventory => $stage_owl_inventory,
        }
        contain nest::app::hermes::admission_layout
      }
      if $stage_kanban_storage or $stage_co_located_state_root {
        group { 'hermes-kanban-writer':
          ensure => present,
          system => true,
          tag    => 'hermes_kanban_storage_stage',
        }
      }
      if $stage_kanban_storage {
        class { 'nest::app::hermes::kanban_storage':
          service_group => 'hermes-kanban-writer',
          require       => Group['hermes-kanban-writer'],
        }
        contain nest::app::hermes::kanban_storage
      }
      if $stage_co_located_state_root {
        unless $stage_kanban_storage {
          file { '/var/lib/hermes':
            ensure => directory,
            owner  => 'root',
            group  => 'root',
            mode   => '0755',
          }
        }
        # Stage only. The legacy root remains selected by all consumers.
        file { '/var/lib/hermes/state':
          ensure  => directory,
          owner   => 'root',
          group   => 'hermes-kanban-writer',
          mode    => '3770',
          require => [File['/var/lib/hermes'], Group['hermes-kanban-writer']],
        }
      }
      contain nest::tool::gitlab_cli
      contain nest::app::hermes::retired_lifecycle
      contain nest::app::hermes::install
      contain nest::app::hermes::service
      contain nest::app::hermes::config


      Class['nest::tool::gitlab_cli']
      -> Class['nest::app::hermes::retired_lifecycle']
      -> Class['nest::app::hermes::install']
      -> Class['nest::app::hermes::service']
      -> Class['nest::app::hermes::config']
    }
  }
}
