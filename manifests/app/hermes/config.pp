class nest::app::hermes::config {
  $gitlab_url                       = $nest::app::hermes::gitlab_url
  $gitlab_token                     = $nest::app::hermes::gitlab_token
  $agent_request_gitlab_joy_token   = $nest::app::hermes::agent_request_gitlab_joy_token
  $firecrawl_api_url                = $nest::app::hermes::firecrawl_api_url
  $searxng_url                      = $nest::app::hermes::searxng_url
  $browser_camofox_url              = $nest::app::hermes::browser_camofox_url
  $telegram_bot_token               = $nest::app::hermes::telegram_bot_token
  $openrouter_api_key               = $nest::app::hermes::openrouter_api_key
  $voice_tools_openai_key           = $nest::app::hermes::voice_tools_openai_key
  $telegram_allowed                 = $nest::app::hermes::telegram_allowed
  $telegram_home                    = $nest::app::hermes::telegram_home
  $telegram_bot_username            = $nest::app::hermes::telegram_bot_username
  $telegram_bot_id                  = $nest::app::hermes::telegram_bot_id
  $telegram_rich_messages           = $nest::app::hermes::telegram_rich_messages
  $streaming_enabled                = $nest::app::hermes::streaming_enabled
  $streaming_transport              = $nest::app::hermes::streaming_transport
  $model_provider                   = $nest::app::hermes::model_provider
  $model_name                       = $nest::app::hermes::model_name
  $model_base_url                   = $nest::app::hermes::model_base_url
  $model_api_mode                   = $nest::app::hermes::model_api_mode
  $agent_reasoning_effort           = $nest::app::hermes::agent_reasoning_effort
  $providers                        = $nest::app::hermes::providers
  $auxiliary_provider               = $nest::app::hermes::auxiliary_provider
  $auxiliary_compress_model         = $nest::app::hermes::auxiliary_compress_model
  $auxiliary_extract_model          = $nest::app::hermes::auxiliary_extract_model
  $auxiliary_title_model            = $nest::app::hermes::auxiliary_title_model
  $delegation_provider              = $nest::app::hermes::delegation_provider
  $delegation_model                 = $nest::app::hermes::delegation_model
  $image_gen_provider               = $nest::app::hermes::image_gen_provider
  $image_gen_model                  = $nest::app::hermes::image_gen_model
  $ca_bundle_file                   = $nest::app::hermes::ca_bundle_file
  $compression_timeout              = $nest::app::hermes::compression_timeout
  $responses_native                 = $nest::app::hermes::responses_native
  $responses_threshold              = $nest::app::hermes::responses_threshold
  $web_extract_timeout              = $nest::app::hermes::web_extract_timeout
  $dashboard_bind_host              = $nest::app::hermes::dashboard_bind_host
  $dashboard_oauth_client_id        = $nest::app::hermes::dashboard_oauth_client_id
  $dashboard_oauth_portal_url       = $nest::app::hermes::dashboard_oauth_portal_url
  $terminal                         = $nest::app::hermes::terminal
  $environment                      = $nest::app::hermes::environment
  $toolsets                         = $nest::app::hermes::toolsets
  $agent_request_kanban_board       = $nest::app::hermes::agent_request_kanban_board
  $instances                        = $nest::app::hermes::instances
  $instance_secrets                 = $nest::app::hermes::instance_secrets
  $patternkit_session_enabled       = $nest::app::hermes::patternkit_session_enabled

  $hermes_config_dir    = "/home/${nest::user}/.config/hermes"
  $hermes_home_dir      = $nest::app::hermes::managed_home
  $profiles_dir         = "${hermes_home_dir}/profiles"
  $codex_auth_slots_dir = "${hermes_home_dir}/codex-auth"
  $codex_auth_manager_path = "${nest::app::hermes::install_dir}/bin/hermes-manage-codex-pool"

  file { $hermes_config_dir:
    ensure => directory,
    mode   => '0700',
    owner  => $nest::user,
    group  => $nest::user,
  }

  # The protected root, when staged, has its own root-owned declaration.
  if $hermes_home_dir != '/var/lib/hermes/state' {
    file { $hermes_home_dir:
      ensure => directory,
      mode   => '0700',
      owner  => $nest::user,
      group  => $nest::user,
    }
  } elsif !$nest::app::hermes::stage_co_located_state_root {
    fail('The protected Hermes home must be provisioned before it is selected')
  }

  file { $profiles_dir:
    ensure  => directory,
    mode    => '0700',
    owner   => $nest::user,
    group   => $nest::user,
    require => File[$hermes_home_dir],
  }

  file { $codex_auth_slots_dir:
    ensure  => absent,
    force   => true,
    recurse => true,
    owner   => $nest::user,
    group   => $nest::user,
    require => File[$hermes_home_dir],
  }

  file { "${hermes_home_dir}/openai-codex-pool.json":
    ensure  => absent,
    owner   => $nest::user,
    group   => $nest::user,
    require => File[$hermes_home_dir],
  }

  # Clean profile-local Codex shadows for every managed profile. Codex
  # profiles then borrow the runtime-owned root pool, while non-Codex
  # profiles remain isolated from it.
  $credential_cleanup_profiles = $instances.map |String[1] $instance_name, Hash $instance_config| {
    pick($instance_config['profile'], $instance_name)
  }

  if $credential_cleanup_profiles.length > 0 {
    $credential_cleanup_profile_args = $credential_cleanup_profiles.join(' ')

    exec { 'manage_hermes_codex_auth_pool':
      command     => "/bin/sh -c '${codex_auth_manager_path} apply --home /home/${nest::user} ${credential_cleanup_profile_args}'",
      unless      => "/bin/sh -c 'test -x ${codex_auth_manager_path} && ${codex_auth_manager_path} check --home /home/${nest::user} ${credential_cleanup_profile_args}'",
      user        => $nest::user,
      environment => ["HOME=/home/${nest::user}"],
      logoutput   => 'on_failure',
      require     => [
        File[$hermes_home_dir],
        File[$profiles_dir],
        File[$codex_auth_manager_path],
      ],
    }
  }

  $shared_gateway = $trusted['certname'] == 'owl'
  $star_refresh = $shared_gateway ? {
    true    => Exec['restart_hermes_host_gateway'],
    default => Exec['restart_hermes_gateway_star'],
  }
  if $shared_gateway {
    if $nest::app::hermes::select_system_manager {
      fail('The shared Hermes gateway requires the user manager')
    }
    $install_dir = $nest::app::hermes::install_dir
    $manager = "${install_dir}/venv/bin/python ${install_dir}/bin/manage-hermes-config"
    $configs = "${hermes_home_dir}/config.yaml ${install_dir}/host.yaml"
    exec { 'configure_hermes_host':
      command     => "${manager} apply ${configs}",
      unless      => "${manager} check ${configs}",
      user        => $nest::user,
      environment => ["HOME=/home/${nest::user}"],
      require     => [File["${install_dir}/host.yaml"], File["${install_dir}/bin/manage-hermes-config"]],
    }

    # Order startup after all standalone instances have stopped and their
    # profile-local settings are ready. Coalesce refreshes across profiles.
    nest::lib::user_service { 'hermes-host-gateway':
      ensure  => running,
      enable  => true,
      unit    => 'hermes-gateway.service',
      user    => $nest::user,
      require => [Exec['configure_hermes_host'], Systemd::Manage_unit['hermes-gateway.service'], Nest::Lib::Hermes[$instances.keys]],
    }
    exec { 'restart_hermes_host_gateway':
      command     => '/bin/sh -c \'XDG_RUNTIME_DIR=/run/user/$(id -u) systemctl --user try-restart hermes-gateway.service\'',
      tag         => ['hermes_firefox_bridge', 'hermes_source'],
      refreshonly => true,
      onlyif      => '/usr/bin/test -d /run/systemd/system',
      user        => $nest::user,
      subscribe   => [
        Exec['configure_hermes_host'],
        Exec['install_hermes_agent'],
        Exec['install_hermes_agent_request_broker'],
        Exec['build_hermes_webapp'],
        Systemd::Manage_unit['hermes-gateway.service'],
        File["${install_dir}/bin/hermes-webapp-password"],
        File["${install_dir}/src/tools/secure_browser_legacy_support.py"],
        File["${install_dir}/src/tools/secure_browser_tool.py"],
        File["${install_dir}/src/tools/secure_browser_bidi.py"],
      ],
      require     => Nest::Lib::User_service['hermes-host-gateway'],
    }
  }

  $instances.each |String[1] $instance_name, Hash $instance_config| {
    $secrets = $instance_secrets[$instance_name] ? {
      undef   => {},
      default => $instance_secrets[$instance_name],
    }

    $config = $instance_config + $secrets

    $profile                 = pick($config['profile'], $instance_name)
    $display_name            = pick($config['display_name'], $instance_name)
    $instance_profile_icon   = $config['profile_icon']
    $inherit_shared_credentials = pick($config['inherit_shared_credentials'], true)
    $instance_gitlab_enabled = pick($config['gitlab_enabled'], false)
    $instance_gitlab_hosts   = pick($config['gitlab_additional_hosts'], [])
    $instance_gitlab_token   = $instance_gitlab_enabled ? {
      true    => $config['gitlab_token'] ? {
        undef   => $inherit_shared_credentials ? {
          true    => $gitlab_token,
          default => undef,
        },
        default => $config['gitlab_token'],
      },
      default => undef,
    }
    $instance_firecrawl_url     = $config['firecrawl_api_url'] ? {
      undef   => $firecrawl_api_url,
      default => $config['firecrawl_api_url'],
    }
    $instance_searxng_url       = $config['searxng_url'] ? {
      undef   => $searxng_url,
      default => $config['searxng_url'],
    }
    $instance_browser_camofox_url = $config['browser_camofox_url'] ? {
      undef   => $browser_camofox_url,
      default => $config['browser_camofox_url'],
    }
    $instance_telegram_token    = $config['telegram_bot_token'] ? {
      undef   => $inherit_shared_credentials ? {
        true    => $telegram_bot_token,
        default => undef,
      },
      default => $config['telegram_bot_token'],
    }
    $instance_telegram_enabled  = pick($config['telegram_enabled'], true)
    $instance_telegram_allowed  = pick($config['telegram_allowed'], $telegram_allowed)
    $instance_telegram_home     = pick($config['telegram_home'], $telegram_home)
    $instance_telegram_bot_username = $config['telegram_bot_username'] ? {
      undef   => $telegram_bot_username,
      default => $config['telegram_bot_username'],
    }
    $instance_telegram_bot_id = $config['telegram_bot_id'] ? {
      undef   => $telegram_bot_id,
      default => $config['telegram_bot_id'],
    }
    $instance_telegram_rich_messages = pick($config['telegram_rich_messages'], $telegram_rich_messages)
    $instance_streaming_enabled   = pick($config['streaming_enabled'], $streaming_enabled)
    $instance_streaming_transport = pick($config['streaming_transport'], $streaming_transport)
    $instance_model_provider    = pick($config['model_provider'], $model_provider)
    $instance_model_name        = pick($config['model_name'], $model_name)
    $instance_model_base_url    = pick($config['model_base_url'], $model_base_url)
    $instance_model_api_mode    = $config['model_api_mode'] ? {
      undef   => $model_api_mode,
      default => $config['model_api_mode'],
    }
    $instance_model_max_tokens  = $config['model_max_tokens']
    $instance_agent_max_turns   = $config['agent_max_turns']
    $instance_agent_reasoning   = $config['agent_reasoning_effort'] ? {
      undef   => $agent_reasoning_effort,
      default => $config['agent_reasoning_effort'],
    }
    $instance_openrouter_key    = $config['openrouter_api_key'] ? {
      undef   => $inherit_shared_credentials ? {
        true    => $openrouter_api_key,
        default => undef,
      },
      default => $config['openrouter_api_key'],
    }
    $instance_gitlab_joy_token = $inherit_shared_credentials ? {
      true    => $agent_request_gitlab_joy_token,
      default => undef,
    }
    $instance_providers         = $config['providers'] ? {
      undef   => $inherit_shared_credentials ? {
        true    => $providers,
        default => {},
      },
      default => $config['providers'],
    }
    $instance_aux_provider       = pick($config['auxiliary_provider'], $auxiliary_provider)
    $instance_aux_compress_model = pick($config['auxiliary_compress_model'], $auxiliary_compress_model)
    $instance_aux_extract_model  = pick($config['auxiliary_extract_model'], $auxiliary_extract_model)
    $instance_aux_title_model    = pick($config['auxiliary_title_model'], $auxiliary_title_model)
    $instance_delegation_provider = pick($config['delegation_provider'], $delegation_provider)
    $instance_delegation_model    = pick($config['delegation_model'], $delegation_model)
    $instance_image_provider    = $config['image_gen_provider'] ? {
      undef   => $inherit_shared_credentials ? {
        true    => $image_gen_provider,
        default => undef,
      },
      default => $config['image_gen_provider'],
    }
    $instance_image_model       = $config['image_gen_model'] ? {
      undef   => $inherit_shared_credentials ? {
        true    => $image_gen_model,
        default => undef,
      },
      default => $config['image_gen_model'],
    }
    $instance_enabled_plugins   = pick($config['enabled_plugins'], [])
    $instance_agent_requests_enabled = $config['agent_requests_enabled'] ? {
      undef   => true,
      default => $config['agent_requests_enabled'],
    }
    $instance_compress_timeout  = pick($config['compression_timeout'], $compression_timeout)
    $instance_responses_native   = pick($config['responses_native'], $responses_native)
    $instance_responses_threshold = pick($config['responses_threshold'], $responses_threshold)
    $instance_extract_timeout   = pick($config['web_extract_timeout'], $web_extract_timeout)
    $instance_approval_mode     = pick($config['approval_mode'], 'manual')
    $instance_command_allowlist = pick($config['command_allowlist'], [])
    $instance_dashboard_enabled = pick($config['dashboard_enabled'], false)
    $instance_dashboard_bind    = pick($config['dashboard_bind_host'], $dashboard_bind_host)
    $instance_dashboard_port    = pick($config['dashboard_port'], 9119)
    $instance_dashboard_url     = pick($config['dashboard_public_url'], "https://${instance_name}.eyrie")
    $instance_git_user_name     = $config['git_user_name']
    $instance_git_user_email    = $config['git_user_email']
    $instance_git_signing_key   = $config['git_signing_key']
    $instance_git_commit_sign   = pick($config['git_commit_sign'], true)
    $instance_ssh_auth_sock     = $config['ssh_auth_sock']
    $instance_dashboard_theme   = $config['dashboard_theme']
    $instance_oauth_client_id   = $config['dashboard_oauth_client_id'] ? {
      undef   => $dashboard_oauth_client_id,
      default => $config['dashboard_oauth_client_id'],
    }
    $instance_oauth_portal_url  = $config['dashboard_oauth_portal_url'] ? {
      undef   => $dashboard_oauth_portal_url,
      default => $config['dashboard_oauth_portal_url'],
    }
    $instance_terminal          = pick($config['terminal'], $terminal)
    $instance_environment       = pick($config['environment'], $environment)
    $instance_runtime_env_keys  = pick($config['runtime_env_keys'], [])
    $instance_gateway_enabled   = pick($config['gateway_enabled'], true)
    $instance_kanban_dispatch   = pick($config['kanban_dispatch_in_gateway'], true)
    $instance_honcho_base_url   = pick($config['honcho_base_url'], 'https://honcho.eyrie')
    $instance_honcho_workspace  = pick($config['honcho_workspace'], 'hermes')
    $instance_honcho_user_peer  = pick($config['honcho_user_peer'], 'joy')
    $instance_honcho_ai_peer    = pick($config['honcho_ai_peer'], $instance_name)
    $instance_soul_content      = $config['soul_content']
    $instance_skin_name         = $config['skin_name']
    $instance_skin_content      = $config['skin_content']
    $instance_skin_hero_source  = $config['skin_banner_hero_source']
    $instance_avatar_source     = $config['profile_avatar_source']
    $instance_toolsets          = $config['toolsets'] ? {
      undef   => $config['telegram_toolsets'] ? {
        undef   => $toolsets,
        default => $config['telegram_toolsets'],
      },
      default => $config['toolsets'],
    }
    $instance_effective_toolsets = ($patternkit_session_enabled and $profile == 'star') ? {
      true    => unique($instance_toolsets + ['patternkit_session']),
      default => $instance_toolsets,
    }
    $instance_profile_toolsets  = pick($config['profile_toolsets'], ['hermes-cli', 'kanban'])
    $instance_directory_enabled = pick($config['agent_directory_enabled'], true)
    $instance_directory_board   = pick($config['agent_directory_board'], 'agent-directory')
    $instance_directory_touch   = pick($config['agent_directory_touch'], 3600)
    $instance_google_photos     = pick($config['google_photos_enabled'], false)
    $instance_google_workspace  = pick($config['google_workspace_enabled'], false)
    $instance_voice_auto_tts    = pick($config['voice_auto_tts'], false)
    $instance_stt_enabled       = pick($config['stt_enabled'], $instance_voice_auto_tts)
    $instance_stt_provider      = pick($config['stt_provider'], 'voice-speech')
    $instance_voice_speech_url  = $config['stt_voice_speech_endpoint']
    $instance_voice_speech_model = pick($config['stt_voice_speech_model'], 'whisper-medium')
    $instance_voice_speech_lang = pick($config['stt_voice_speech_language'], 'en')
    $instance_voice_speech_prompt = pick($config['stt_voice_speech_prompt'], 'Talon Star Honcho Eyrie KubeCM llama-qwen GitLab Puppet Kubernetes OpenVox ROCm kubectl owl voice-speech Kokoro')
    $instance_voice_speech_temp = pick($config['stt_voice_speech_temp'], pick($config['stt_voice_speech_temperature'], '0.0'))
    $instance_voice_speech_prev = pick($config['stt_voice_speech_condition_on_previous_text'], false)
    $instance_voice_speech_timeout = pick($config['stt_voice_speech_timeout'], 300)
    $instance_tts_provider             = pick($config['tts_provider'], 'voice-speech')
    $instance_tts_voice_speech_url     = $config['tts_voice_speech_endpoint']
    $instance_tts_voice_speech_voice   = pick($config['tts_voice_speech_voice'], 'af_heart')
    $instance_tts_voice_speech_model   = pick($config['tts_voice_speech_model'], 'kokoro')
    $instance_tts_voice_speech_timeout = pick($config['tts_voice_speech_timeout'], 60)
    $instance_voice_tools_openai_key   = $config['voice_tools_openai_key'] ? {
      undef   => $inherit_shared_credentials ? {
        true    => $voice_tools_openai_key,
        default => undef,
      },
      default => $config['voice_tools_openai_key'],
    }
    $instance_tts_openai_model         = pick($config['tts_openai_model'], 'gpt-4o-mini-tts')
    $instance_tts_openai_voice         = pick($config['tts_openai_voice'], 'alloy')
    $instance_tts_openai_base_url      = pick($config['tts_openai_base_url'], 'https://api.openai.com/v1')
    $instance_ssh_private_key   = $config['ssh_private_key']
    $instance_ssh_config        = $config['ssh_config_content']
    $instance_kubeconfig_path   = $config['kubeconfig_path']
    $instance_kubeconfig        = $config['kubeconfig_content']
    $instance_extra_packages    = pick($config['extra_packages'], [])
    $instance_release_digest    = pick($config['release_digest_enabled'], false)

    nest::lib::hermes { $instance_name:
      profile                    => $profile,
      shared_gateway             => $shared_gateway,
      select_system_manager      => $nest::app::hermes::select_system_manager,
      stage_manager_templates    => $nest::app::hermes::stage_system_manager_templates and $nest::app::hermes::stage_kanban_storage,
      display_name               => $display_name,
      profile_icon               => $instance_profile_icon,
      managed_home               => $hermes_home_dir,
      install_dir                => $nest::app::hermes::install_dir,
      ca_bundle_file             => $ca_bundle_file,
      user                       => $nest::user,
      gitlab_url                 => $gitlab_url,
      gitlab_additional_hosts    => $instance_gitlab_hosts,
      gitlab_token               => $instance_gitlab_token,
      gitlab_joy_token           => $instance_gitlab_joy_token,
      gitlab_enabled             => $instance_gitlab_enabled,
      firecrawl_api_url          => $instance_firecrawl_url,
      searxng_url                => $instance_searxng_url,
      browser_camofox_url        => $instance_browser_camofox_url,
      telegram_bot_token         => $instance_telegram_token,
      telegram_enabled           => $instance_telegram_enabled,
      telegram_allowed           => $instance_telegram_allowed,
      telegram_home              => $instance_telegram_home,
      telegram_bot_username      => $instance_telegram_bot_username,
      telegram_bot_id            => $instance_telegram_bot_id,
      telegram_rich_messages     => $instance_telegram_rich_messages,
      streaming_enabled          => $instance_streaming_enabled,
      streaming_transport        => $instance_streaming_transport,
      model_provider             => $instance_model_provider,
      model_name                 => $instance_model_name,
      model_base_url             => $instance_model_base_url,
      model_api_mode             => $instance_model_api_mode,
      model_max_tokens           => $instance_model_max_tokens,
      agent_max_turns            => $instance_agent_max_turns,
      agent_reasoning_effort     => $instance_agent_reasoning,
      openrouter_api_key         => $instance_openrouter_key,
      providers                  => $instance_providers,
      auxiliary_provider         => $instance_aux_provider,
      auxiliary_compress_model   => $instance_aux_compress_model,
      auxiliary_extract_model    => $instance_aux_extract_model,
      auxiliary_title_model      => $instance_aux_title_model,
      delegation_provider        => $instance_delegation_provider,
      delegation_model           => $instance_delegation_model,
      image_gen_provider         => $instance_image_provider,
      image_gen_model            => $instance_image_model,
      enabled_plugins            => $instance_enabled_plugins,
      agent_requests_enabled     => $instance_agent_requests_enabled,
      compression_timeout        => $instance_compress_timeout,
      stock_compression          => pick($config['stock_compression'], false),
      responses_native           => $instance_responses_native,
      responses_threshold        => $instance_responses_threshold,
      web_extract_timeout        => $instance_extract_timeout,
      approval_mode              => $instance_approval_mode,
      command_allowlist          => $instance_command_allowlist,
      dashboard_enabled          => $instance_dashboard_enabled,
      dashboard_bind_host        => $instance_dashboard_bind,
      dashboard_port             => $instance_dashboard_port,
      dashboard_public_url       => $instance_dashboard_url,
      git_user_name              => $instance_git_user_name,
      git_user_email             => $instance_git_user_email,
      git_signing_key            => $instance_git_signing_key,
      git_commit_sign            => $instance_git_commit_sign,
      ssh_auth_sock              => $instance_ssh_auth_sock,
      dashboard_theme            => $instance_dashboard_theme,
      dashboard_oauth_client_id  => $instance_oauth_client_id,
      dashboard_oauth_portal_url => $instance_oauth_portal_url,
      terminal                   => $instance_terminal,
      environment                => $instance_environment,
      agent_request_kanban_board => $agent_request_kanban_board,
      kanban_dispatch_in_gateway => $instance_kanban_dispatch,
      kanban_wizard              => { enabled => false, boards => [], model => {}, integrations => [] } + pick($config['kanban_wizard'], {}),
      gateway_enabled            => $instance_gateway_enabled,
      honcho_base_url            => $instance_honcho_base_url,
      honcho_workspace           => $instance_honcho_workspace,
      honcho_user_peer           => $instance_honcho_user_peer,
      honcho_ai_peer             => $instance_honcho_ai_peer,
      soul_content               => $instance_soul_content,
      skin_name                  => $instance_skin_name,
      skin_content               => $instance_skin_content,
      skin_banner_hero_source    => $instance_skin_hero_source,
      profile_avatar_source      => $instance_avatar_source,
      profile_toolsets           => $instance_profile_toolsets,
      toolsets                   => $instance_effective_toolsets,
      agent_directory_enabled    => $instance_directory_enabled,
      agent_directory_board      => $instance_directory_board,
      agent_directory_touch      => $instance_directory_touch,
      google_photos_enabled      => $instance_google_photos,
      google_workspace_enabled   => $instance_google_workspace,
      voice_auto_tts             => $instance_voice_auto_tts,
      stt_enabled                => $instance_stt_enabled,
      stt_provider               => $instance_stt_provider,
      stt_voice_speech_endpoint  => $instance_voice_speech_url,
      stt_voice_speech_model     => $instance_voice_speech_model,
      stt_voice_speech_language  => $instance_voice_speech_lang,
      stt_voice_speech_prompt    => $instance_voice_speech_prompt,
      stt_voice_speech_temp      => $instance_voice_speech_temp,
      stt_voice_speech_prev_text => $instance_voice_speech_prev,
      stt_voice_speech_timeout   => $instance_voice_speech_timeout,
      tts_provider               => $instance_tts_provider,
      tts_voice_speech_endpoint  => $instance_tts_voice_speech_url,
      tts_voice_speech_voice     => $instance_tts_voice_speech_voice,
      tts_voice_speech_model     => $instance_tts_voice_speech_model,
      tts_voice_speech_timeout   => $instance_tts_voice_speech_timeout,
      voice_tools_openai_key     => $instance_voice_tools_openai_key,
      tts_openai_model           => $instance_tts_openai_model,
      tts_openai_voice           => $instance_tts_openai_voice,
      tts_openai_base_url        => $instance_tts_openai_base_url,
      ssh_private_key            => $instance_ssh_private_key,
      ssh_config_content         => $instance_ssh_config,
      kubeconfig_path            => $instance_kubeconfig_path,
      kubeconfig_content         => $instance_kubeconfig,
      runtime_env_keys           => $instance_runtime_env_keys,
      extra_packages             => $instance_extra_packages,
      release_digest_enabled     => $instance_release_digest,
    }
  }

  # Operational guidance is profile-local and independent of project context.
  # Do not notify services: existing sessions keep their frozen prompts, and
  # new processes discover these assets on normal startup.
  if 'talon' in $instances {
    $talon_plugins_dir = "${profiles_dir}/talon/plugins"
    $talon_prompt_plugin_dir = "${talon_plugins_dir}/talon-operational-prompt"

    ensure_resource('file', $talon_plugins_dir, {
      'ensure'  => 'directory',
      'mode'    => '0700',
      'owner'   => $nest::user,
      'group'   => $nest::user,
      'tag'     => 'talon_operational_prompt',
      'require' => File["${profiles_dir}/talon"],
    })

    file { $talon_prompt_plugin_dir:
      ensure  => directory,
      mode    => '0700',
      owner   => $nest::user,
      group   => $nest::user,
      tag     => 'talon_operational_prompt',
      require => File[$talon_plugins_dir],
    }

    ['plugin.yaml', '__init__.py', 'readable-prose.md', 'delivery-completion.md'].each |String[1] $plugin_file| {
      file { "${talon_prompt_plugin_dir}/${plugin_file}":
        ensure  => file,
        mode    => '0600',
        owner   => $nest::user,
        group   => $nest::user,
        source  => "puppet:///modules/nest/app/hermes/talon_operational_prompt_plugin/${plugin_file}",
        tag     => 'talon_operational_prompt',
        require => File[$talon_prompt_plugin_dir],
      }
    }
  }

  $patternkit_profile_plugins_dir = "${profiles_dir}/star/plugins"
  $star_command_policy_plugin_dir = "${patternkit_profile_plugins_dir}/star-command-policy"
  $patternkit_plugin_dir = "${patternkit_profile_plugins_dir}/patternkit-session"

  if 'star' in $instances {
    ensure_resource('file', $patternkit_profile_plugins_dir, {
      'ensure'  => 'directory',
      'mode'    => '0700',
      'owner'   => $nest::user,
      'group'   => $nest::user,
      'require' => File["${profiles_dir}/star"],
    })

    file { $star_command_policy_plugin_dir:
      ensure  => directory,
      mode    => '0700',
      owner   => $nest::user,
      group   => $nest::user,
      require => File[$patternkit_profile_plugins_dir],
    }

    ['plugin.yaml', '__init__.py'].each |String[1] $plugin_file| {
      file { "${star_command_policy_plugin_dir}/${plugin_file}":
        ensure  => file,
        mode    => '0600',
        owner   => $nest::user,
        group   => $nest::user,
        source  => "puppet:///modules/nest/app/hermes/star_command_policy_plugin/${plugin_file}",
        require => File[$star_command_policy_plugin_dir],
        notify  => $star_refresh,
      }
    }
  }

  if $patternkit_session_enabled {
    file { $patternkit_plugin_dir:
      ensure  => directory,
      mode    => '0700',
      owner   => $nest::user,
      group   => $nest::user,
      require => File[$patternkit_profile_plugins_dir],
    }

    ['plugin.yaml', '__init__.py', 'schemas.py', 'tools.py'].each |String[1] $plugin_file| {
      file { "${patternkit_plugin_dir}/${plugin_file}":
        ensure  => file,
        mode    => '0600',
        owner   => $nest::user,
        group   => $nest::user,
        source  => "puppet:///modules/nest/app/hermes/patternkit_session_plugin/${plugin_file}",
        require => File[$patternkit_plugin_dir],
        notify  => $star_refresh,
      }
    }
  } else {
    file { $patternkit_plugin_dir:
      ensure  => absent,
      force   => true,
      recurse => true,
      owner   => $nest::user,
      group   => $nest::user,
      require => File[$profiles_dir],
    }
  }
}
