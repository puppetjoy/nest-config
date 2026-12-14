define nest::lib::hermes (
  String[1]            $profile                    = $title,
  Boolean              $shared_gateway             = false,
  Boolean              $select_system_manager      = false,
  Boolean              $stage_manager_templates    = false,
  String[1]            $display_name               = $title,
  Optional[String[1]]  $profile_icon               = undef,
  Stdlib::Absolutepath $install_dir                = '/opt/hermes-agent',
  Stdlib::Absolutepath $ca_bundle_file             = '/etc/ssl/certs/ca-certificates.crt',
  String[1]            $user                       = 'joy',
  Optional[String[1]]  $managed_home               = undef,
  String[1]            $gitlab_url                 = 'https://gitlab.joyfullee.me',
  Array[String[1]]     $gitlab_additional_hosts    = [],
  Any                  $gitlab_token               = undef,
  Any                  $gitlab_joy_token           = undef,
  Boolean              $gitlab_enabled             = false,
  String[1]            $firecrawl_api_url          = 'https://firecrawl.eyrie',
  String[1]            $searxng_url                = 'https://searxng.eyrie',
  Optional[String[1]]  $browser_camofox_url        = undef,
  Any                  $telegram_bot_token         = undef,
  Boolean              $telegram_enabled           = true,
  String[1]            $telegram_allowed           = '8756212310',
  String[1]            $telegram_home              = '8756212310',
  Optional[String[1]]  $telegram_bot_username      = undef,
  Optional[String[1]]  $telegram_bot_id            = undef,
  Boolean              $telegram_rich_messages     = false,
  Boolean              $streaming_enabled          = true,
  Enum[auto,edit,off]  $streaming_transport        = 'edit',
  String[1]            $model_provider             = 'openai-codex',
  String[1]            $model_name                 = 'gpt-5.6-sol',
  String[1]            $model_base_url             = 'https://chatgpt.com/backend-api/codex',
  Optional[String[1]]  $model_api_mode             = undef,
  Optional[Integer[1]] $model_max_tokens           = undef,
  Optional[Integer[1]] $agent_max_turns            = undef,
  Optional[String[1]]  $agent_reasoning_effort     = undef,
  Any                  $openrouter_api_key         = undef,
  Hash[String[1], Any] $providers                  = {},
  String[1]            $auxiliary_provider         = 'openai-codex',
  String[1]            $auxiliary_compress_model   = 'gpt-6-luna',
  String[1]            $auxiliary_extract_model    = 'gpt-6-luna',
  String[1]            $auxiliary_title_model      = 'gpt-6-luna',
  String[1]            $delegation_provider        = 'openai-codex',
  String[1]            $delegation_model           = 'gpt-6-luna',
  Optional[String[1]]  $image_gen_provider         = undef,
  Optional[String[1]]  $image_gen_model            = undef,
  Array[String[1]]     $enabled_plugins            = [],
  Boolean              $agent_requests_enabled     = true,
  Integer[1]           $compression_timeout        = 120,
  Boolean              $stock_compression          = false,
  Boolean              $responses_native           = true,
  Integer[1]           $responses_threshold        = 200000,
  Integer[1]           $web_extract_timeout        = 360,
  String[1]            $approval_mode              = 'manual',
  Array[String[1]]     $command_allowlist          = [],
  Boolean              $dashboard_enabled          = false,
  String[1]            $dashboard_bind_host        = '0.0.0.0',
  Stdlib::Port         $dashboard_port             = 9119,
  String[1]            $dashboard_public_url       = "https://${title}.eyrie",
  Optional[String[1]]  $dashboard_theme            = undef,
  Boolean              $dashboard_profile_switcher = false,
  Optional[String[1]]  $dashboard_oauth_client_id  = undef,
  Optional[String[1]]  $dashboard_oauth_portal_url = undef,
  Hash[String[1], Any] $terminal                   = {},
  Hash                 $environment                = {},
  String[1]            $agent_request_kanban_board = 'agent-requests',
  Boolean              $kanban_dispatch_in_gateway = true,
  Nest::Wizard         $kanban_wizard              = { enabled => false, boards => [], model => {}, integrations => [] },
  Optional[String[1]]  $git_user_name              = undef,
  Optional[String[1]]  $git_user_email             = undef,
  Optional[String[1]]  $git_signing_key            = undef,
  Boolean              $git_commit_sign            = true,
  Boolean              $gateway_enabled            = true,
  Optional[String[1]]  $ssh_auth_sock              = undef,
  String[1]            $honcho_base_url            = 'https://honcho.eyrie',
  String[1]            $honcho_workspace           = 'hermes',
  String[1]            $honcho_user_peer           = 'joy',
  String[1]            $honcho_ai_peer             = $title,
  Optional[String[1]]  $soul_content               = undef,
  Optional[String[1]]  $skin_name                  = undef,
  Optional[String[1]]  $skin_content               = undef,
  Optional[String[1]]  $skin_banner_hero_source    = undef,
  Optional[String[1]]  $profile_avatar_source      = undef,
  Array[String[1]]     $profile_toolsets           = ['hermes-cli', 'kanban'],
  Any                  $toolsets                   = undef,
  Any                  $telegram_toolsets          = undef,
  Boolean              $agent_directory_enabled    = true,
  String[1]            $agent_directory_board      = 'agent-directory',
  Integer[0]           $agent_directory_touch      = 3600,
  Boolean              $google_photos_enabled      = false,
  Boolean              $google_workspace_enabled   = false,
  Boolean              $voice_auto_tts             = false,
  Boolean              $stt_enabled                = false,
  String[1]            $stt_provider               = 'voice-speech',
  Optional[String[1]]  $stt_voice_speech_endpoint  = undef,
  String[1]            $stt_voice_speech_model     = 'whisper-medium',
  String[1]            $stt_voice_speech_language  = 'en',
  String[1]            $stt_voice_speech_prompt    = 'Talon Star Honcho Eyrie KubeCM llama-qwen GitLab Puppet Kubernetes OpenVox ROCm kubectl owl voice-speech Kokoro',
  String[1]            $stt_voice_speech_temp      = '0.0',
  Boolean              $stt_voice_speech_prev_text = false,
  Integer[1]           $stt_voice_speech_timeout   = 300,
  String[1]            $tts_provider               = 'voice-speech',
  Optional[String[1]]  $tts_voice_speech_endpoint  = undef,
  String[1]            $tts_voice_speech_voice     = 'af_heart',
  String[1]            $tts_voice_speech_model     = 'kokoro',
  Integer[1]           $tts_voice_speech_timeout   = 60,
  Any                  $voice_tools_openai_key     = undef,
  String[1]            $tts_openai_model           = 'gpt-4o-mini-tts',
  String[1]            $tts_openai_voice           = 'alloy',
  String[1]            $tts_openai_base_url        = 'https://api.openai.com/v1',
  Any                  $ssh_private_key            = undef,
  Optional[String[1]]  $ssh_config_content         = undef,
  Optional[String[1]]  $kubeconfig_path            = undef,
  Any                  $kubeconfig_content         = undef,
  Array[String[1]]     $runtime_env_keys           = [],
  Array[String[1]]     $extra_packages             = [],
  Boolean              $release_digest_enabled     = false,
) {
  $runtime_env_keys.each |String[1] $key| {
    assert_type(Pattern[/\A[A-Za-z_][A-Za-z0-9_]*\z/], $key)
  }

  $venv_dir                         = "${install_dir}/venv"
  $venv_python                      = $nest::app::hermes::pm_enabled ? {
    true    => "${install_dir}/bin/hermes-python",
    default => "${venv_dir}/bin/python",
  }
  $hermes_home_dir                  = pick($managed_home, "/home/${user}/.hermes")
  $profiles_dir                     = "${hermes_home_dir}/profiles"
  $profile_dir                      = "${profiles_dir}/${profile}"
  $ssh_dir                          = "${profile_dir}/.ssh"
  $ssh_private_key_path             = "${ssh_dir}/id_ed25519"
  $glab_config_dir                  = "${profile_dir}/glab"
  $glab_config_path                 = "${glab_config_dir}/config.yml"
  $hermes_env_path                  = "${profile_dir}/.env"
  $hermes_managed_env_path          = "${profile_dir}/.env.puppet"
  $hermes_env_manager_path          = "${install_dir}/bin/manage-hermes-env"
  $hermes_config_path               = "${profile_dir}/config.yaml"
  $hermes_managed_config_path       = "${profile_dir}/managed-config.yaml"
  $hermes_config_manager_path       = "${install_dir}/bin/manage-hermes-config"
  $hermes_honcho_config_path        = "${profile_dir}/honcho.json"
  $honcho_dependency                = Exec['install_hermes_agent']
  $hermes_skins_dir                 = "${profile_dir}/skins"
  $hermes_persona_media_dir         = "${profile_dir}/persona-media"
  $kubeconfig_dir                   = "${profile_dir}/kubeconfigs"
  $effective_kubeconfig_path        = $kubeconfig_path ? {
    undef   => "${kubeconfig_dir}/eyrie.conf",
    default => $kubeconfig_path,
  }
  $systemd_user_dir                 = "/home/${user}/.config/systemd/user"
  $dashboard_oauth_client_id_value  = $dashboard_oauth_client_id ? {
    undef   => '',
    default => $dashboard_oauth_client_id,
  }
  $dashboard_oauth_portal_url_value = $dashboard_oauth_portal_url ? {
    undef   => '',
    default => $dashboard_oauth_portal_url,
  }
  $soul_seed                        = $soul_content ? {
    undef   => fail("Hermes profile ${profile} must set soul_content from private Hiera"),
    default => $soul_content,
  }
  $agent_directory_freshness_notes  = "Puppet-managed ${display_name} lifecycle refresh"
  $gitlab_host                      = $gitlab_url.regsubst('^https?://([^/]+).*$', '\1')
  $default_toolsets                  = [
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
  ]
  $base_effective_toolsets           = pick($toolsets, $telegram_toolsets, $default_toolsets)
  $camofox_enabled                  = 'browser' in $base_effective_toolsets
  $external_browser_toolsets        = $camofox_enabled ? {
    true    => ['camofox'],
    default => [],
  }
  $managed_toolsets                 = $base_effective_toolsets + $external_browser_toolsets
  $effective_toolsets                = $google_photos_enabled ? {
    true    => unique($managed_toolsets + ['google_photos']),
    default => $managed_toolsets,
  }
  $platform_toolsets                 = [
    'cli',
    'cron',
    'telegram',
    'discord',
    'whatsapp',
    'slack',
    'signal',
    'homeassistant',
    'qqbot',
    'yuanbao',
    'teams',
    'google_chat',
  ].reduce({}) |Hash $memo, String[1] $platform| {
    $memo + { $platform => $effective_toolsets }
  }

  ensure_resource('nest::lib::package', $extra_packages, {
    'ensure' => 'present',
  })

  if 'media-gfx/inkscape' in $extra_packages {
    nest::lib::package_use { 'hermes-inkscape-poppler':
      package => 'app-text/poppler',
      use     => ['cairo'],
    }

    nest::lib::package_use { 'hermes-inkscape-pillow':
      package => 'dev-python/pillow',
      use     => ['tiff', 'webp'],
    }

    nest::lib::package_use { 'hermes-inkscape-tiff':
      package => 'media-libs/tiff',
      use     => ['jpeg'],
    }

    Nest::Lib::Package_use['hermes-inkscape-poppler']
    -> Nest::Lib::Package_use['hermes-inkscape-pillow']
    -> Nest::Lib::Package_use['hermes-inkscape-tiff']
    -> Nest::Lib::Package['media-gfx/inkscape']
  }

  file { $profile_dir:
    ensure  => directory,
    mode    => '0700',
    owner   => $user,
    group   => $user,
    require => File[$profiles_dir],
  }

  ensure_resource('file', "${profile_dir}/plugins", {
    'ensure'  => 'directory',
    'mode'    => '0700',
    'owner'   => $user,
    'group'   => $user,
    'require' => File[$profile_dir],
  })

  $extracted_plugins = $camofox_enabled ? {
    true    => ['honcho', 'github-copilot', 'camofox'],
    default => ['honcho', 'github-copilot'],
  }
  $extracted_plugins.each |String $plugin_name| {
    file { "${profile_dir}/plugins/${plugin_name}":
      ensure  => link,
      target  => "${install_dir}/extracted-plugins/${plugin_name}",
      owner   => $user,
      group   => $user,
      require => [File["${profile_dir}/plugins"], Class['nest::app::hermes::extracted_plugins'], Exec['install_hermes_agent']],
    }
  }

  $broker_ready = $nest::app::hermes::pm_enabled ? {
    true    => Exec['install_hermes_agent'],
    default => Exec['install_hermes_agent_request_broker'],
  }

  file { "${profile_dir}/plugins/nest-agent-request-broker":
    ensure  => link,
    target  => "${install_dir}/agent-request-broker",
    owner   => $user,
    group   => $user,
    require => [File["${profile_dir}/plugins"], $broker_ready],
  }

  file { "${profile_dir}/SOUL.md":
    ensure  => file,
    mode    => '0600',
    owner   => $user,
    group   => $user,
    content => $soul_seed,
    require => File[$profile_dir],
  }

  if $release_digest_enabled {
    file { "${profile_dir}/scripts":
      ensure  => directory,
      mode    => '0700',
      owner   => $user,
      group   => $user,
      require => File[$profile_dir],
    }

    file { "${profile_dir}/scripts/release_digest.py":
      ensure  => file,
      mode    => '0755',
      owner   => $user,
      group   => $user,
      source  => 'puppet:///modules/nest/app/hermes/release_digest.py',
      require => File["${profile_dir}/scripts"],
    }
  }

  if $ssh_private_key != undef or $ssh_config_content != undef {
    file { $ssh_dir:
      ensure  => directory,
      mode    => '0700',
      owner   => $user,
      group   => $user,
      require => File[$profile_dir],
    }
  }

  if $ssh_private_key != undef {
    $effective_ssh_private_key = $ssh_private_key =~ Sensitive ? {
      true    => $ssh_private_key,
      default => Sensitive($ssh_private_key),
    }

    file { $ssh_private_key_path:
      ensure    => file,
      mode      => '0600',
      owner     => $user,
      group     => $user,
      content   => $effective_ssh_private_key,
      show_diff => false,
      require   => File[$ssh_dir],
    }
  }

  if $ssh_config_content != undef {
    file { "${ssh_dir}/config":
      ensure  => file,
      mode    => '0600',
      owner   => $user,
      group   => $user,
      content => $ssh_config_content,
      require => File[$ssh_dir],
    }
  }

  if $gitlab_enabled and $gitlab_token != undef {
    $glab_config_token = $gitlab_token =~ Sensitive[String[1]] ? {
      true    => $gitlab_token.unwrap,
      default => $gitlab_token,
    }
    $glab_config_hosts = [$gitlab_host] + $gitlab_additional_hosts
    $glab_config_host_entries = $glab_config_hosts.map |$host| {
      "  ${host}:\n    token: ${glab_config_token}"
    }.join("\n")

    file { $glab_config_dir:
      ensure  => directory,
      mode    => '0700',
      owner   => $user,
      group   => $user,
      require => File[$profile_dir],
    }

    $glab_managed_content = Sensitive(@("YAML"))
        git_protocol: ssh
        editor: null
        browser: null
        glamour_style: dark
        check_update: false
        display_hyperlinks: false
        host: ${gitlab_host}
        no_prompt: true
        telemetry: true
        hosts:
        ${glab_config_host_entries}
        | YAML

    file { "${glab_config_path}.puppet":
      ensure    => file,
      mode      => '0600',
      owner     => $user,
      group     => $user,
      content   => $glab_managed_content,
      show_diff => false,
      require   => File[$glab_config_dir],
    }

    # glab writes last_seen_version during normal commands. Seed once, then
    # reconcile policy/auth semantically without fighting that runtime field.
    file { $glab_config_path:
      ensure    => file,
      mode      => '0600',
      owner     => $user,
      group     => $user,
      content   => $glab_managed_content,
      replace   => false,
      show_diff => false,
      require   => File[$glab_config_dir],
    }

    exec { "configure_hermes_glab_${profile}":
      command => "${venv_python} ${install_dir}/bin/manage-glab-config apply ${glab_config_path} ${glab_config_path}.puppet",
      unless  => "${venv_python} ${install_dir}/bin/manage-glab-config check ${glab_config_path} ${glab_config_path}.puppet",
      user    => $user,
      require => [
        File[$glab_config_path],
        File["${glab_config_path}.puppet"],
        File["${install_dir}/bin/manage-glab-config"],
        Exec['install_hermes_agent'],
      ],
    }
  }

  $glab_config_subscribe = ($gitlab_enabled and $gitlab_token != undef) ? {
    true    => [File[$glab_config_path], Exec["configure_hermes_glab_${profile}"]],
    default => [],
  }

  if $google_workspace_enabled or $profile == 'star' {
    file { "${profile_dir}/skills":
      ensure  => directory,
      mode    => '0700',
      owner   => $user,
      group   => $user,
      require => File[$profile_dir],
    }

    file { "${profile_dir}/skills/productivity":
      ensure  => directory,
      mode    => '0700',
      owner   => $user,
      group   => $user,
      require => File["${profile_dir}/skills"],
    }
  }

  if $google_workspace_enabled {
    file { "${profile_dir}/skills/productivity/google-workspace":
      ensure  => link,
      target  => "${install_dir}/src/skills/productivity/google-workspace",
      links   => manage,
      owner   => $user,
      group   => $user,
      require => [
        Exec['install_hermes_agent'],
        File["${profile_dir}/skills/productivity"],
      ],
    }
  }

  if $profile == 'star' {
    file { "${profile_dir}/skills/productivity/star-firefox-ui":
      ensure  => directory,
      mode    => '0700',
      owner   => $user,
      group   => $user,
      require => File["${profile_dir}/skills/productivity"],
    }

    file { "${profile_dir}/skills/productivity/star-firefox-ui/SKILL.md":
      ensure  => file,
      mode    => '0600',
      owner   => $user,
      group   => $user,
      source  => 'puppet:///modules/nest/app/hermes/skills/star-firefox-ui/SKILL.md',
      require => File["${profile_dir}/skills/productivity/star-firefox-ui"],
    }
  }


  $gitlab_env_lines = $gitlab_token ? {
    undef   => [],
    default => $gitlab_enabled ? {
      true    => ["GITLAB_URL=${gitlab_url}", "GITLAB_HOST=${gitlab_host}", "GLAB_CONFIG_DIR=${glab_config_dir}"],
      default => [],
    },
  }

  $release_digest_gitlab_token_env_lines = $gitlab_token ? {
    undef   => [],
    default => ($gitlab_enabled and $release_digest_enabled) ? {
      true    => $gitlab_token =~ Sensitive[String[1]] ? {
        true    => ["RELEASE_DIGEST_GITLAB_URL=${gitlab_url}", "RELEASE_DIGEST_GITLAB_TOKEN=${gitlab_token.unwrap}"],
        default => ["RELEASE_DIGEST_GITLAB_URL=${gitlab_url}", "RELEASE_DIGEST_GITLAB_TOKEN=${gitlab_token}"],
      },
      default => [],
    },
  }

  $web_backend_env_lines = [
    $firecrawl_api_url ? {
      undef   => [],
      default => ["FIRECRAWL_API_URL=${firecrawl_api_url}"],
    },
    $searxng_url ? {
      undef   => [],
      default => ["SEARXNG_URL=${searxng_url}"],
    },
  ].flatten

  $telegram_env_lines = $telegram_bot_token ? {
    undef   => [],
    default => $telegram_enabled ? {
      true    => $telegram_bot_token =~ Sensitive[String[1]] ? {
        true    => ["TELEGRAM_BOT_TOKEN=${telegram_bot_token.unwrap}", "TELEGRAM_ALLOWED_USERS=${telegram_allowed}", "TELEGRAM_HOME_CHANNEL=${telegram_home}"],
        default => ["TELEGRAM_BOT_TOKEN=${telegram_bot_token}", "TELEGRAM_ALLOWED_USERS=${telegram_allowed}", "TELEGRAM_HOME_CHANNEL=${telegram_home}"],
      },
      default => [],
    },
  }

  $openrouter_env_lines = $openrouter_api_key ? {
    undef   => [],
    default => $openrouter_api_key =~ Sensitive[String[1]] ? {
      true    => ["OPENROUTER_API_KEY=${openrouter_api_key.unwrap}"],
      default => ["OPENROUTER_API_KEY=${openrouter_api_key}"],
    },
  }

  $voice_tools_openai_env_lines = $voice_tools_openai_key ? {
    undef   => [],
    default => $voice_tools_openai_key =~ Sensitive[String[1]] ? {
      true    => ["VOICE_TOOLS_OPENAI_KEY=${voice_tools_openai_key.unwrap}"],
      default => ["VOICE_TOOLS_OPENAI_KEY=${voice_tools_openai_key}"],
    },
  }

  $agent_request_gitlab_token_env_lines = $gitlab_token ? {
    undef   => [],
    default => $gitlab_enabled ? {
      true    => $gitlab_token =~ Sensitive[String[1]] ? {
        true    => ["AGENT_REQUEST_GITLAB_URL=${gitlab_url}", "AGENT_REQUEST_GITLAB_TOKEN=${gitlab_token.unwrap}"],
        default => ["AGENT_REQUEST_GITLAB_URL=${gitlab_url}", "AGENT_REQUEST_GITLAB_TOKEN=${gitlab_token}"],
      },
      default => [],
    },
  }
  $agent_request_gitlab_joy_token_env_lines = $gitlab_joy_token ? {
    undef   => [],
    default => $gitlab_joy_token =~ Sensitive[String[1]] ? {
      true    => ["AGENT_REQUEST_GITLAB_JOY_TOKEN=${gitlab_joy_token.unwrap}"],
      default => ["AGENT_REQUEST_GITLAB_JOY_TOKEN=${gitlab_joy_token}"],
    },
  }
  $agent_request_env_lines = $agent_requests_enabled ? {
    true    => [
      "AGENT_REQUEST_KANBAN_BOARD=${agent_request_kanban_board}",
      $agent_request_gitlab_token_env_lines,
      $agent_request_gitlab_joy_token_env_lines,
      $voice_auto_tts ? {
        true    => ['AGENT_REQUEST_TELEGRAM_VOICE_NOTIFY=true'],
        default => [],
      },
    ].flatten,
    default => [],
  }
  $kubeconfig_env_lines = $kubeconfig_path ? {
    undef   => $kubeconfig_content ? {
      undef   => [],
      default => ["KUBECONFIG=${effective_kubeconfig_path}"],
    },
    default => ["KUBECONFIG=${effective_kubeconfig_path}"],
  }
  $kubeconfig_subscribe = $kubeconfig_content ? {
    undef   => [],
    default => [File[$effective_kubeconfig_path]],
  }
  $ssh_env_lines = $ssh_private_key ? {
    undef   => [],
    default => [
      "HERMES_SSH_PRIVATE_KEY=${ssh_private_key_path}",
      "GIT_SSH_COMMAND=\"ssh -i ${ssh_private_key_path} -o IdentitiesOnly=yes -o ControlMaster=no -o ControlPath=none\"",
    ],
  }
  $effective_git_signing_key = $git_signing_key ? {
    undef   => $ssh_private_key ? {
      undef   => undef,
      default => $ssh_private_key_path,
    },
    default => $git_signing_key,
  }
  $git_ssh_command = $ssh_private_key ? {
    undef   => $environment['GIT_SSH_COMMAND'],
    default => "ssh -i ${ssh_private_key_path} -o IdentitiesOnly=yes -o ControlMaster=no -o ControlPath=none",
  }
  $git_config_signing_lines = $effective_git_signing_key ? {
    undef   => $git_commit_sign ? {
      false   => [
        'GIT_CONFIG_KEY_2=commit.gpgsign',
        'GIT_CONFIG_VALUE_2=false',
      ],
      default => [],
    },
    default => [
      'GIT_CONFIG_KEY_2=user.signingkey',
      "GIT_CONFIG_VALUE_2=${effective_git_signing_key}",
      'GIT_CONFIG_KEY_3=gpg.format',
      'GIT_CONFIG_VALUE_3=ssh',
      'GIT_CONFIG_KEY_4=commit.gpgsign',
      "GIT_CONFIG_VALUE_4=${git_commit_sign}",
    ],
  }
  $git_config_ssh_index = 2 + (length($git_config_signing_lines) / 2)
  $git_config_ssh_lines = $git_ssh_command ? {
    undef   => [],
    default => [
      "GIT_CONFIG_KEY_${git_config_ssh_index}=core.sshCommand",
      "GIT_CONFIG_VALUE_${git_config_ssh_index}=${git_ssh_command}",
    ],
  }
  $git_config_count = 2 + (length($git_config_signing_lines) / 2) + (length($git_config_ssh_lines) / 2)
  $git_env_lines = ($git_user_name and $git_user_email) ? {
    true    => [
      "GIT_AUTHOR_NAME=${git_user_name}",
      "GIT_AUTHOR_EMAIL=${git_user_email}",
      "GIT_COMMITTER_NAME=${git_user_name}",
      "GIT_COMMITTER_EMAIL=${git_user_email}",
      "AGENT_REQUEST_GIT_USER_NAME=${git_user_name}",
      "AGENT_REQUEST_GIT_USER_EMAIL=${git_user_email}",
      $effective_git_signing_key ? {
        undef   => [],
        default => [
          "AGENT_REQUEST_GIT_SIGNING_KEY=${effective_git_signing_key}",
          "AGENT_REQUEST_GIT_COMMIT_GPGSIGN=${git_commit_sign}",
        ],
      },
      $git_ssh_command ? {
        undef   => [],
        default => ["AGENT_REQUEST_GIT_SSH_COMMAND=${git_ssh_command}"],
      },
      "GIT_CONFIG_COUNT=${git_config_count}",
      'GIT_CONFIG_KEY_0=user.name',
      "GIT_CONFIG_VALUE_0=${git_user_name}",
      'GIT_CONFIG_KEY_1=user.email',
      "GIT_CONFIG_VALUE_1=${git_user_email}",
      $git_config_signing_lines,
      $git_config_ssh_lines,
    ].flatten,
    default => [],
  }
  $extra_env_lines = $environment.map |String[1] $key, String[1] $value| { "${key}=${value}" }
  $tls_trust_env_lines = [
    "SSL_CERT_FILE=${ca_bundle_file}",
    "REQUESTS_CA_BUNDLE=${ca_bundle_file}",
    "CURL_CA_BUNDLE=${ca_bundle_file}",
    'SSL_CERT_DIR=/etc/ssl/certs',
  ]
  # Non-secret host ownership policy belongs in the managed process environment,
  # not the credential .env. Workers inherit it; terminal children opt in below.
  $external_owner_environment = $nest::app::hermes::pm_enabled ? {
    true    => {},
    default => {
      'HERMES_INSTALL_ROOT'  => "${install_dir}/src",
      'UV_PYTHON_DOWNLOADS'  => 'never',
      'UV_PYTHON_PREFERENCE' => 'only-system',
    },
  }
  $external_owner_env_lines = $external_owner_environment.map |String $key, String $value| { "${key}=${value}" }
  # The host gateway never imports a profile's systemd environment. Routed
  # workers and the Broker read these assignments from the owning home.
  $socket_env_lines = $ssh_auth_sock ? {
    undef   => [],
    default => ["SSH_AUTH_SOCK=${ssh_auth_sock}"],
  }
  $systemd_env_lines = [
    "HERMES_DASHBOARD_BIND_HOST=${dashboard_bind_host}",
    "HERMES_DASHBOARD_PORT=${dashboard_port}",
    "NEST_STANDALONE_DASHBOARD_PUBLIC_URL=${dashboard_public_url}",
    $socket_env_lines,
    $gitlab_env_lines,
    $release_digest_gitlab_token_env_lines,
    $telegram_env_lines,
    $openrouter_env_lines,
    $voice_tools_openai_env_lines,
    $agent_request_env_lines,
    $ssh_env_lines,
    $git_env_lines,
    $kubeconfig_env_lines,
    $extra_env_lines,
    $tls_trust_env_lines,
    $external_owner_env_lines,
    '',
  ].flatten

  $image_gen_config = $image_gen_provider ? {
    undef   => {},
    default => {
      'image_gen' => {
        'provider' => $image_gen_provider,
      } + ($image_gen_model ? {
        undef   => {},
        default => { 'model' => $image_gen_model },
      }),
    },
  }
  $image_gen_plugins = $image_gen_provider ? {
    undef   => [],
    default => ["image_gen/${image_gen_provider}"],
  }
  $browser_plugins = $camofox_enabled ? {
    true    => ['camofox'],
    default => [],
  }
  # Broker plugin metadata and runtime are installed for both ownership modes.
  $broker_plugins = $agent_requests_enabled ? {
    true    => ['nest-agent-request-broker'],
    default => [],
  }
  $disabled_broker_plugins = $agent_requests_enabled ? {
    true    => [],
    default => ['nest-agent-request-broker', 'agent-request-blocked-writer'],
  }
  $effective_plugins = ($enabled_plugins + $image_gen_plugins + $browser_plugins + $broker_plugins).unique
  $plugins_config = empty($effective_plugins + $disabled_broker_plugins) ? {
    true    => {},
    default => {
      'plugins' => {
        'disabled' => $disabled_broker_plugins,
        'enabled'  => $effective_plugins,
      },
    },
  }
  $display_skin_config = $skin_name ? {
    undef   => {},
    default => { 'skin' => $skin_name },
  }
  $skin_banner_hero_yaml = $skin_banner_hero_source ? {
    undef   => '',
    default => "banner_hero: |2\n${nest::ansi_to_rich($skin_banner_hero_source).split("\n").map |String $line| { "  ${line}" }.join("\n")}\n",
  }
  $dashboard_theme_config = $dashboard_theme ? {
    undef   => {},
    default => { 'theme' => $dashboard_theme },
  }
  $dashboard_profile_switcher_config = {
    'show_profile_switcher' => $dashboard_profile_switcher,
  }
  $providers_config = empty($providers) ? {
    true    => {},
    default => { 'providers' => $providers },
  }
  $managed_terminal = empty($external_owner_environment) ? {
    true    => $terminal,
    default => $terminal + {
      'env_passthrough' => unique(pick($terminal['env_passthrough'], []) + $external_owner_environment.keys),
    },
  }
  $terminal_config = empty($managed_terminal) ? {
    true    => {},
    default => { 'terminal' => $managed_terminal },
  }
  $browser_camofox_config = $browser_camofox_url ? {
    undef   => {},
    default => {
      'browser' => {
        'camofox' => {
          'url' => $browser_camofox_url,
        },
      },
    },
  }
  $agent_directory_profile_icon_config = $profile_icon ? {
    undef   => {},
    default => { 'profile_icon' => $profile_icon },
  }
  $telegram_bot_username_config = $telegram_bot_username ? {
    undef   => {},
    default => { 'expected_bot_username' => $telegram_bot_username },
  }
  $telegram_bot_id_config = $telegram_bot_id ? {
    undef   => {},
    default => { 'expected_bot_id' => $telegram_bot_id },
  }
  $telegram_config = $telegram_bot_username_config + $telegram_bot_id_config
  $telegram_gateway_config = {
    'platforms' => {
      'telegram' => {
        'extra' => {
          'rich_messages' => $telegram_rich_messages,
        },
      },
    },
  }
  $stt_voice_speech_condition_arg = $stt_voice_speech_prev_text ? {
    true    => '--condition-on-previous-text',
    default => '',
  }
  $stt_voice_speech_provider_config = $stt_voice_speech_endpoint ? {
    undef   => {},
    default => {
      'providers' => {
        'voice-speech' => {
          'type'     => 'command',
          'command'  => "${install_dir}/bin/hermes-voice-speech-stt --endpoint ${stt_voice_speech_endpoint} --input {input_path} --output {output_path} --model {model} --language {language} --format {format} --temperature ${stt_voice_speech_temp} --timeout ${stt_voice_speech_timeout} --initial-prompt '${stt_voice_speech_prompt}' ${stt_voice_speech_condition_arg}",
          'format'   => 'txt',
          'language' => $stt_voice_speech_language,
          'model'    => $stt_voice_speech_model,
          'timeout'  => $stt_voice_speech_timeout,
        },
      },
    },
  }
  $tts_voice_speech_providers = $tts_voice_speech_endpoint ? {
    undef   => {},
    default => {
      'voice-speech' => {
        'type'             => 'command',
        'command'          => "${install_dir}/bin/hermes-voice-speech-tts --endpoint ${tts_voice_speech_endpoint} --text-file {input_path} --output {output_path} --voice {voice} --model {model} --format {format} --speed {speed}",
        'output_format'    => 'wav',
        'voice'            => $tts_voice_speech_voice,
        'model'            => $tts_voice_speech_model,
        'timeout'          => $tts_voice_speech_timeout,
        'max_text_length'  => 4096,
        'voice_compatible' => true,
      },
    },
  }
  $tts_custom_providers = $tts_provider ? {
    'voice-speech'    => $tts_voice_speech_providers,
    'openai-realtime' => {
      'openai-realtime' => {
        'type'             => 'command',
        'command'          => "${venv_python} ${install_dir}/bin/hermes-realtime-tts ${hermes_env_path} {voice} {input_path} {output_path}",
        'voice'            => $tts_openai_voice,
        'output_format'    => 'ogg',
        'voice_compatible' => true,
        'max_text_length'  => 600,
        'timeout'          => 120,
      },
    },
    default           => {},
  }
  $tts_openai_config = $tts_provider ? {
    'openai' => {
      'model'    => $tts_openai_model,
      'voice'    => $tts_openai_voice,
      'base_url' => $tts_openai_base_url,
    },
    default  => {
      '__managed_absent__' => true,
    },
  }
  $effective_skin_content = $skin_content ? {
    undef   => undef,
    default => "${skin_content}${skin_banner_hero_yaml}",
  }
  $has_custom_skin = $skin_name != undef and $effective_skin_content != undef
  $credential_pool_strategy_config = $model_provider ? {
    'openai-codex' => {
      'credential_pool_strategies' => {
        'openai-codex' => 'fill_first',
      },
    },
    default         => {},
  }
  $model_max_tokens_config = $model_max_tokens ? {
    undef   => {},
    default => { 'max_tokens' => $model_max_tokens },
  }
  $model_api_mode_config = $model_api_mode ? {
    undef   => {},
    default => { 'api_mode' => $model_api_mode },
  }
  $agent_max_turns_config = $agent_max_turns ? {
    undef   => {},
    default => { 'max_turns' => $agent_max_turns },
  }
  $agent_reasoning_config = $agent_reasoning_effort ? {
    undef   => {},
    default => { 'reasoning_effort' => $agent_reasoning_effort },
  }
  $agent_request_tool_policy = $agent_requests_enabled ? {
    true    => {},
    default => { 'disabled_toolsets' => ['agent_requests'] },
  }
  # Keep Talon's skill editing deliberate while leaving memory review enabled
  $agent_request_skill_policy = $agent_requests_enabled ? {
    true    => $profile ? {
      'talon' => { 'skills' => { 'creation_nudge_interval' => 0 } },
      default => {},
    },
    default => {
      'skills' => {
        'disabled' => ['agent-request-program-orchestration', 'agent-request-gitlab-canary-operations', 'sdlc-review'],
      },
    },
  }
  $agent_values = $agent_max_turns_config + $agent_reasoning_config + $agent_request_tool_policy
  $agent_config = empty($agent_values) ? {
    true    => {},
    default => { 'agent' => $agent_values },
  }

  # Remove the merged section as a unit: omitted keys otherwise survive deep merge.
  $compression_config = $stock_compression ? {
    true    => { '__managed_absent__' => true },
    default => {
      'codex_responses_native'            => $responses_native,
      'codex_responses_compact_threshold' => $responses_threshold,
    },
  }

  $managed_config = {
    'toolsets'         => $effective_toolsets,
    'command_allowlist' => $command_allowlist,
    'streaming'        => {
      'enabled'   => $streaming_enabled,
      'transport' => $streaming_transport,
    },
    'model'            => {
      'provider' => $model_provider,
      'default'  => $model_name,
      'base_url' => $model_base_url,
    } + $model_api_mode_config + $model_max_tokens_config,
    'web'              => {
      'backend'         => 'firecrawl',
      'search_backend'  => 'firecrawl',
      'extract_backend' => 'firecrawl',
    },
    'voice'            => {
      'auto_tts' => $voice_auto_tts,
    },
    'approvals'        => {
      'mode' => $approval_mode,
    },
    'stt'              => {
      'enabled'  => $stt_enabled,
      'provider' => $stt_provider,
      'codex'    => {
        '__managed_absent__' => true,
      },
      'openai'   => {
        '__managed_absent__' => true,
      },
    } + $stt_voice_speech_provider_config,
    'tts'              => ({
      'provider'  => $tts_provider,
      'openai'    => $tts_openai_config,
      'providers' => $tts_custom_providers,
    }),
    'auxiliary'        => {
      'title_generation' => {
        'provider' => $auxiliary_provider,
        'model'    => $auxiliary_title_model,
      },
      'compression' => {
        'provider' => $auxiliary_provider,
        'model'    => $auxiliary_compress_model,
        'timeout'  => $compression_timeout,
      },
      'web_extract' => {
        'provider' => $auxiliary_provider,
        'model'    => $auxiliary_extract_model,
        'timeout'  => $web_extract_timeout,
      },
    },
    'delegation'       => {
      'provider' => $delegation_provider,
      'model'    => $delegation_model,
    },
    'compression'      => $compression_config,
    'platform_toolsets' => $platform_toolsets,
    'gateway'          => $telegram_gateway_config,
    'telegram'          => $telegram_config,
    'display'           => {
      'tool_progress'         => 'all',
      'tool_progress_command' => true,
      'platforms'             => {
        'telegram' => {
          'tool_progress' => 'all',
        },
      },
    } + $display_skin_config,
    'memory'           => {
      'provider' => 'honcho',
    },
    'agent_directory'  => {
      'enabled'                => $agent_directory_enabled,
      'board'                  => $agent_directory_board,
      'touch_interval_seconds' => $agent_directory_touch,
      'profile_name'           => $profile,
      'profile'                => {
        'display_name'    => $display_name,
        'freshness_notes' => $agent_directory_freshness_notes,
      } + $agent_directory_profile_icon_config,
    },
    'kanban'           => {
      'dispatch_in_gateway' => $kanban_dispatch_in_gateway,
      'wizard'              => $kanban_wizard,
    },
    'dashboard'        => {
      # Only the standalone dashboard answers this external URL
      'public_url' => '',
      'oauth'      => {
        'client_id'  => $dashboard_oauth_client_id_value,
        'portal_url' => $dashboard_oauth_portal_url_value,
      },
    } + $dashboard_theme_config + $dashboard_profile_switcher_config,
  } + $credential_pool_strategy_config + $providers_config + $terminal_config + $browser_camofox_config + $image_gen_config + $plugins_config + $agent_config + $agent_request_skill_policy

  $env_content = [$gitlab_env_lines, $release_digest_gitlab_token_env_lines, $web_backend_env_lines, $telegram_env_lines, $openrouter_env_lines, $voice_tools_openai_env_lines, $agent_request_env_lines, $ssh_env_lines, $socket_env_lines, $git_env_lines, $kubeconfig_env_lines, $extra_env_lines, $tls_trust_env_lines].flatten.join("\n")

  if $kubeconfig_content != undef {
    $effective_kubeconfig_content = $kubeconfig_content =~ Sensitive ? {
      true    => $kubeconfig_content,
      default => Sensitive($kubeconfig_content),
    }

    file { $kubeconfig_dir:
      ensure  => directory,
      mode    => '0700',
      owner   => $user,
      group   => $user,
      require => File[$profile_dir],
    }

    file { $effective_kubeconfig_path:
      ensure    => file,
      mode      => '0600',
      owner     => $user,
      group     => $user,
      content   => $effective_kubeconfig_content,
      show_diff => false,
      require   => File[$kubeconfig_dir],
    }
  }

  if empty($runtime_env_keys) {
    file { $hermes_env_path:
      ensure    => file,
      mode      => '0600',
      owner     => $user,
      group     => $user,
      content   => Sensitive([$env_content, ''].join("\n")),
      show_diff => false,
      require   => File[$profile_dir],
    }
    $hermes_env_change_resource = File[$hermes_env_path]
  } else {
    $runtime_env_key_args = $runtime_env_keys.map |String[1] $key| { "--preserve ${key}" }.join(' ')

    file { $hermes_managed_env_path:
      ensure    => file,
      mode      => '0600',
      owner     => $user,
      group     => $user,
      content   => Sensitive([$env_content, ''].join("\n")),
      show_diff => false,
      require   => File[$profile_dir],
    }

    exec { "sync_hermes_env_${profile}":
      command   => "${hermes_env_manager_path} sync --base ${hermes_managed_env_path} --target ${hermes_env_path} ${runtime_env_key_args}",
      unless    => "${hermes_env_manager_path} check --base ${hermes_managed_env_path} --target ${hermes_env_path} ${runtime_env_key_args}",
      user      => $user,
      logoutput => 'on_failure',
      require   => [
        File[$hermes_managed_env_path],
        File[$hermes_env_manager_path],
      ],
    }
    $hermes_env_change_resource = Exec["sync_hermes_env_${profile}"]
  }

  file { $hermes_config_path:
    ensure  => file,
    mode    => '0600',
    owner   => $user,
    group   => $user,
    content => "--- {}\n",
    replace => false,
    require => File[$profile_dir],
  }

  if $has_custom_skin {
    file { $hermes_skins_dir:
      ensure  => directory,
      mode    => '0700',
      owner   => $user,
      group   => $user,
      require => File[$profile_dir],
    }

    file { "${hermes_skins_dir}/${skin_name}.yaml":
      ensure    => file,
      mode      => '0600',
      owner     => $user,
      group     => $user,
      content   => $effective_skin_content,
      show_diff => false,
      require   => File[$hermes_skins_dir],
    }
  }

  if $profile_avatar_source != undef {
    file { $hermes_persona_media_dir:
      ensure  => directory,
      mode    => '0700',
      owner   => $user,
      group   => $user,
      require => File[$profile_dir],
    }

    file { "${hermes_persona_media_dir}/telegram-avatar.jpg":
      ensure  => file,
      mode    => '0600',
      owner   => $user,
      group   => $user,
      source  => "puppet:///modules/${profile_avatar_source}",
      require => File[$hermes_persona_media_dir],
    }
  }

  file { "${profile_dir}/systemd.env":
    ensure    => file,
    mode      => '0600',
    owner     => $user,
    group     => $user,
    content   => Sensitive($systemd_env_lines.join("\n")),
    show_diff => false,
    require   => File[$profile_dir],
  }

  # Allow Talon's prompt assets and plugin enablement to converge without
  # selecting unrelated profiles or gateway restart resources.
  $profile_config_tags = $profile ? {
    'talon' => ['hermes_managed_config', 'talon_operational_prompt'],
    default => ['hermes_managed_config'],
  }

  $managed_config_tags = $tts_provider ? {
    'openai-realtime' => $profile_config_tags + ['hermes_realtime_tts'],
    default           => $profile_config_tags,
  }

  file { $hermes_managed_config_path:
    ensure  => file,
    mode    => '0600',
    owner   => $user,
    group   => $user,
    content => $managed_config.stdlib::to_yaml,
    tag     => $managed_config_tags,
    require => File[$profile_dir],
  }

  file { $hermes_honcho_config_path:
    ensure  => file,
    mode    => '0600',
    owner   => $user,
    group   => $user,
    content => @("JSON"),
      {
        "dialecticCadence": 2,
        "baseUrl": "${honcho_base_url}",
        "hosts": {
          "hermes.${profile}": {
            "workspace": "${honcho_workspace}",
            "peerName": "${honcho_user_peer}",
            "aiPeer": "${honcho_ai_peer}",
            "enabled": true,
            "pinPeerName": true,
            "observationMode": "directional",
            "writeFrequency": "async",
            "recallMode": "hybrid",
            "dialecticCadence": 2,
            "dialecticReasoningLevel": "low",
            "sessionStrategy": "per-session",
            "saveMessages": true
          }
        }
      }
      | JSON
    require => File[$profile_dir],
  }

  $configure_require = $has_custom_skin ? {
    true    => [
      Exec['install_hermes_agent'],
      $honcho_dependency,
      File[$hermes_config_path],
      File[$hermes_config_manager_path],
      File[$hermes_managed_config_path],
      File[$hermes_honcho_config_path],
      File["${hermes_skins_dir}/${skin_name}.yaml"],
    ],
    default => [
      Exec['install_hermes_agent'],
      $honcho_dependency,
      File[$hermes_config_path],
      File[$hermes_config_manager_path],
      File[$hermes_managed_config_path],
      File[$hermes_honcho_config_path],
    ],
  }

  exec { "configure_hermes_managed_config_${profile}":
    command     => "${venv_python} ${hermes_config_manager_path} apply ${hermes_config_path} ${hermes_managed_config_path}",
    unless      => "${venv_python} ${hermes_config_manager_path} check ${hermes_config_path} ${hermes_managed_config_path}",
    user        => $user,
    environment => ["HOME=/home/${user}"],
    tag         => $managed_config_tags,
    require     => $configure_require,
  }

  if $stage_manager_templates and !$select_system_manager and !$facts['is_container'] {
    ['gateway', 'dashboard'].each |$role| {
      $unit = "hermes-${role}@${profile}.service"
      $peer_check = '/usr/local/bin/hermes-manager-peer-quiesced'
      exec { "verify_hermes_system_peer_${role}_${profile}":
        command => ['/usr/bin/false'],
        unless  => [['/usr/bin/python3', '-I', $peer_check, 'system', $user, $unit]],
        user    => $user,
        require => [File[$peer_check], Systemd::Daemon_reload['hermes-system-manager-daemon-reload']],
        before  => Nest::Lib::User_service["hermes-${role}-${profile}"],
      }
    }
  }

  if $select_system_manager {
    { 'gateway' => $gateway_enabled, 'dashboard' => $dashboard_enabled }.each |$role, $enabled| {
      $unit = "hermes-${role}@${profile}.service"
      $peer_check = '/usr/local/bin/hermes-manager-peer-quiesced'
      exec { "verify_hermes_user_peer_${role}_${profile}":
        command => ['/usr/bin/false'],
        unless  => [['/usr/bin/python3', '-I', $peer_check, 'masked-user', $user, $unit]],
        user    => $user,
        require => File[$peer_check],
      }
      $desired = $enabled ? { true => 'running', default => 'stopped' }
      service { $unit:
        ensure   => $desired,
        enable   => $enabled,
        provider => systemd,
        require  => [
          Exec["verify_hermes_user_peer_${role}_${profile}"],
          Systemd::Daemon_reload['hermes-system-manager-daemon-reload'],
          File["/etc/systemd/system/hermes-${role}@.service"],
          File["${profile_dir}/systemd.env"],
          Exec["configure_hermes_managed_config_${profile}"],
        ],
      }
    }
  }

  if $gateway_enabled and !$select_system_manager and !$shared_gateway {
    $gateway_linger_resource = $facts['is_container'] ? {
      true    => File["/var/lib/systemd/linger/${user}"],
      default => Loginctl_user[$user],
    }

    nest::lib::user_service { "hermes-gateway-${profile}":
      ensure    => running,
      enable    => true,
      unit      => "hermes-gateway@${profile}.service",
      unit_file => 'hermes-gateway@.service',
      user      => $user,
      require   => [
        $gateway_linger_resource,
        Systemd::Manage_unit['hermes-gateway@.service'],
        File["${profile_dir}/systemd.env"],
        Exec["configure_hermes_managed_config_${profile}"],
      ],
    }
  }

  if $shared_gateway {
    $profile_inputs = [
      $hermes_env_change_resource,
      File[$hermes_managed_config_path],
      File[$hermes_honcho_config_path],
      Exec["configure_hermes_managed_config_${profile}"],
    ] + $glab_config_subscribe + $kubeconfig_subscribe
    $profile_inputs ~> Exec['restart_hermes_host_gateway']
  }

  if $gateway_enabled and !$shared_gateway {
    $gateway_refresh_command = $select_system_manager ? {
      true    => "/usr/bin/systemctl try-restart hermes-gateway@${profile}.service",
      default => "/bin/sh -c 'XDG_RUNTIME_DIR=/run/user/$(id -u) ${install_dir}/bin/hermes-systemd-user-refresh hermes-gateway@${profile}.service 300'",
    }
    $gateway_refresh_user = $select_system_manager ? { true => 'root', default => $user }
    $gateway_refresh_require = $select_system_manager ? {
      true    => [Service["hermes-gateway@${profile}.service"]],
      default => [Nest::Lib::User_service["hermes-gateway-${profile}"], File["${install_dir}/bin/hermes-systemd-user-refresh"]],
    }
    exec { "restart_hermes_gateway_${profile}":
      command     => $gateway_refresh_command,
      # The selected overlay and its importing processes must converge in
      # the same tagged transaction, including source-only checkout updates.
      tag         => ['hermes_firefox_bridge', 'hermes_source'],
      refreshonly => true,
      onlyif      => '/usr/bin/test -d /run/systemd/system',
      user        => $gateway_refresh_user,
      subscribe   => [
        Exec['install_hermes_agent'],
        Exec['install_hermes_agent_request_broker'],
        File["${install_dir}/src/tools/secure_browser_legacy_support.py"],
        File["${install_dir}/src/tools/secure_browser_tool.py"],
        File["${install_dir}/src/tools/secure_browser_bidi.py"],
        $hermes_env_change_resource,
        File["${profile_dir}/systemd.env"],
        $glab_config_subscribe,
        $kubeconfig_subscribe,
        File[$hermes_managed_config_path],
        File[$hermes_honcho_config_path],
        Exec["configure_hermes_managed_config_${profile}"],
      ],
      require     => $gateway_refresh_require,
    }
  } elsif !$select_system_manager {
    nest::lib::user_service { "hermes-gateway-${profile}":
      ensure    => stopped,
      enable    => false,
      unit      => "hermes-gateway@${profile}.service",
      unit_file => 'hermes-gateway@.service',
      user      => $user,
      require   => Systemd::Manage_unit['hermes-gateway@.service'],
    }
  }

  if $dashboard_enabled and !$select_system_manager {
    $dashboard_linger_resource = $facts['is_container'] ? {
      true    => File["/var/lib/systemd/linger/${user}"],
      default => Loginctl_user[$user],
    }

    nest::lib::user_service { "hermes-dashboard-${profile}":
      ensure    => running,
      enable    => true,
      unit      => "hermes-dashboard@${profile}.service",
      unit_file => 'hermes-dashboard@.service',
      user      => $user,
      require   => [
        $dashboard_linger_resource,
        Systemd::Manage_unit['hermes-dashboard@.service'],
        File["${profile_dir}/systemd.env"],
        Exec["configure_hermes_managed_config_${profile}"],
      ],
    }
  }

  if $dashboard_enabled {
    $dashboard_refresh_command = $select_system_manager ? {
      true    => "/usr/bin/systemctl try-reload-or-restart hermes-dashboard@${profile}.service",
      default => "/bin/sh -c 'XDG_RUNTIME_DIR=/run/user/$(id -u) systemctl --user try-reload-or-restart hermes-dashboard@${profile}.service'",
    }
    $dashboard_refresh_user = $select_system_manager ? { true => 'root', default => $user }
    $dashboard_refresh_require = $select_system_manager ? {
      true    => [Service["hermes-dashboard@${profile}.service"]],
      default => [Nest::Lib::User_service["hermes-dashboard-${profile}"]],
    }
    exec { "restart_hermes_dashboard_${profile}":
      command     => $dashboard_refresh_command,
      tag         => ['hermes_firefox_bridge', 'hermes_source', 'hermes_dashboard_access'],
      refreshonly => true,
      onlyif      => '/usr/bin/test -d /run/systemd/system',
      user        => $dashboard_refresh_user,
      subscribe   => [
        File["${install_dir}/bin/hermes-dashboard"],
        Exec['install_hermes_agent'],
        File["${install_dir}/src/tools/secure_browser_legacy_support.py"],
        File["${install_dir}/src/tools/secure_browser_tool.py"],
        File["${install_dir}/src/tools/secure_browser_bidi.py"],
        File["${profile_dir}/systemd.env"],
        $kubeconfig_subscribe,
        File[$hermes_managed_config_path],
        Exec["configure_hermes_managed_config_${profile}"],
      ],
      require     => $dashboard_refresh_require,
    }
  } elsif !$select_system_manager {
    nest::lib::user_service { "hermes-dashboard-${profile}":
      ensure    => stopped,
      enable    => false,
      unit      => "hermes-dashboard@${profile}.service",
      unit_file => 'hermes-dashboard@.service',
      user      => $user,
      require   => Systemd::Manage_unit['hermes-dashboard@.service'],
    }
  }
}
