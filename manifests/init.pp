class nest (
  # Required settings
  String              $kernel_tag,
  Stdlib::Host        $nestfs_hostname,
  Array[Stdlib::Host] $openvpn_servers,

  # Keys and user configuration
  String               $eyaml_public_key,
  Optional[Sensitive]  $eyaml_private_key = undef,
  Optional[Sensitive]  $puppet_forge_key  = undef,
  Optional[String]     $pw_hash           = undef,
  Hash[String, String] $ssh_host_keys     = {},
  Hash[String, String] $ssh_private_keys  = {},
  String               $user              = 'joy',
  String               $user_fullname     = 'Joyful Lee',

  Optional[Sensitive[String]] $linux_git_credential = undef,

  # Service discovery configuration
  Hash[Stdlib::Fqdn, Stdlib::Fqdn]        $cnames                  = {},
  Array[Stdlib::Host]                     $cups_servers            = [],
  Hash[Stdlib::Fqdn, String]              $dhcp_client_ids         = {},
  Hash[Stdlib::Host, Integer]             $distcc_hosts            = {},
  Hash[Stdlib::Fqdn, Stdlib::IP::Address] $fixed_ips               = {},
  Hash[String, Stdlib::IP::Address]       $host_records            = {},
  Hash[Stdlib::Fqdn, Hash]                $hosts                   = {},
  Array[Stdlib::Host]                     $openvpn_refresh_servers = [],
  Optional[Stdlib::Absolutepath]          $openvpn_ssl_directory   = undef,

  # Service toggles
  Boolean $distcc_server = false,
  Boolean $fileserver    = false,
  Boolean $fscache       = true,
  Boolean $puppet        = true,
  Boolean $public_ssh    = false,
  Boolean $router        = false,
  Boolean $vpn           = false,

  # Exact Nest CLI package revision
  Pattern[/\A\d+\.\d+\.\d+_p\d{8}-r\d+\z/] $cli_version = '0.9.0_p20261021-r9',

  # System settings
  Optional[String]                  $arm_firmware_tag    = undef,
  Variant[Boolean, Enum['sway']]    $autologin           = true,
  Optional[Nest::BirdRole]          $bird_role           = undef,
  Enum['systemd', 'u-root']         $bootloader          = systemd,
  Integer[0]                        $boot_menu_delay     = 3,
  Optional[Integer]                 $cpus                = undef,
  Optional[String]                  $dtb_file            = undef,
  Optional[String]                  $dtb_overlay         = undef,
  Array[String]                     $external_interfaces = [],
  Array[Stdlib::Absolutepath]       $initramfs_firmware  = [],
  Boolean                           $isolate_smt         = false,
  Enum['persistent', 'volatile']    $journal             = persistent,
  Hash[String, Nest::Kconfig]       $kernel_config       = {},
  Hash[String, Nest::Kconfig]       $storage_config      = {},
  Array[String]                     $kernel_cmdline      = [],
  String                            $kernel_defconfig    = 'defconfig',
  Boolean                           $kernel_llvm         = false,
  String                            $kernel_revision     = $kernel_tag,
  Boolean                           $kernel_stage_only   = false,
  Boolean                           $kexec               = false,
  Optional[String]                  $opensbi_tag         = undef,
  Array[String]                     $raspberrypi_config  = [],
  Array[String]                     $reset_filter_rules  = [],
  Boolean                           $update_state        = false,
  Optional[String]                  $soc                 = undef,
  Optional[String]                  $srv_zpool           = $facts['rpool'],
  Hash[String, Nest::Kconfig]       $uboot_config        = {},
  Optional[String]                  $uboot_defconfig     = undef,
  Optional[String]                  $uboot_tag           = undef,
  Optional[String]                  $uroot_tag           = undef,
  Optional[Integer]                 $uroot_delay         = undef,
  Boolean                           $usbnet_stable_mac   = false,
  Array[String]                     $use                 = [],
  Enum['tcp', 'udp']                $vpn_transport       = udp,
  Array[Pattern[/\A[\w-]{1,15}\z/]] $wired_uplinks       = [],
  Boolean                           $wifi                = false,
  Boolean                           $wifi_power_save     = true,
  Optional[Sensitive[Hash]]         $wlans               = undef,
  Variant[Boolean, Enum['fork']]    $zfs                 = true,
  Boolean                           $zswap               = true,

  # Mail settings
  Optional[String]              $gmail_username = undef,
  Optional[String]              $gmail_password = undef,
  Enum['nullmailer', 'postfix'] $mta            = nullmailer,

  # Package resources
  Array[String]      $packages         = [],
  Hash[String, Hash] $package_env      = {},
  Hash[String, Hash] $package_keywords = {},
  Hash[String, Hash] $package_unmask   = {},
  Hash[String, Hash] $package_use      = {},

  # Input settings
  Boolean $dvorak       = false,
  Boolean $swap_alt_win = false,

  # Output settings
  Optional[Boolean]         $ambient_enabled     = undef,
  Float                     $gui_scaling_factor  = 1.0,
  Optional[Integer[0, 100]] $idle_brightness     = undef,
  Optional[String]          $primary_monitor     = undef,
  Nest::SubpixelRendering   $subpixel_rendering  = rgb,
  Float                     $text_scaling_factor = $gui_scaling_factor,
  Array[String]             $monitor_layout      = [],

  # Other nest classes
  Array[String] $classes = [],
) {
  # Calculated values
  if $kernel_tag =~ /v([\d.]+(-rc\d+)?)/ {
    $kernel_source_version = $1
  } else {
    fail("Failed to determine kernel version from the tag '${kernel_tag}'")
  }

  $effective_kernel_config = $storage_config + $kernel_config

  # Keep boot entries and module lookups aligned with Kbuild on ABI rebuilds.
  $kernel_suffix = $effective_kernel_config['CONFIG_LOCALVERSION'] ? {
    undef   => '',
    default => $effective_kernel_config['CONFIG_LOCALVERSION'],
  }
  if $kernel_suffix !~ /\A(-[a-zA-Z0-9][a-zA-Z0-9._-]*)?\z/ {
    fail('CONFIG_LOCALVERSION must be empty or a dash-prefixed release suffix')
  }
  $kernel_version = "${kernel_source_version}${kernel_suffix}"
  # Stage an ABI rebuild alongside the existing unsuffixed boot release.
  $boot_kernel_version = $kernel_stage_only ? {
    true    => $kernel_source_version,
    default => $kernel_version,
  }
  if $kernel_version.length > 64 {
    fail('Kernel release exceeds the Linux UTS_RELEASE limit')
  }

  $dpi = Integer(inline_template('<%= (@text_scaling_factor * 96.0).round %>'))
  $gui_scaling_factor_rounded = Integer(inline_template('<%= @gui_scaling_factor.round %>'))
  $text_scaling_factor_percent_of_gui = Float(inline_template('<%= (@dpi / (@gui_scaling_factor * 96.0)).round(3) %>'))
  $text_scaling_factor_percent_of_rounded_gui = Float(inline_template('<%= (@dpi / (@gui_scaling_factor_rounded * 96.0)).round(3) %>'))

  $console_font_sizes        = [16, 18, 20, 22, 24, 28, 32]
  $console_font_size_ideal   = 16 * $nest::text_scaling_factor
  $console_font_size_smaller = inline_template('<%= @console_font_sizes.reverse.find(16) { |size| size - @console_font_size_ideal <= 0 } %>')
  $console_font_size         = $facts['virtual'] ? {
    'vmware' => min($console_font_sizes),
    default  => $console_font_size_smaller,
  }

  $cursor_sizes        = [24, 32, 36, 40, 48, 64, 96]
  $cursor_size_ideal   = 24 * $nest::gui_scaling_factor
  $cursor_size_smaller = inline_template('<%= @cursor_sizes.reverse.find(24) { |size| size - @cursor_size_ideal <= 0 } %>')
  $cursor_size         = $cursor_size_smaller

  if $cpus {
    $concurrency = $cpus
  } elsif $isolate_smt {
    $concurrency = $facts['processors']['count'] / 2
  } elsif $facts['processors'] and $facts['processors']['count'] {
    $concurrency = $facts['processors']['count']
  } else {
    $concurrency = 1
  }

  if $facts['profile'] and $facts['profile']['variant'] == 'mobile' {
    $vpn_lookup = lookup('nest::vpn', { default_value => '__nest_vpn_unset__' })
    if $vpn_lookup != '__nest_vpn_unset__' or $vpn {
      fail('Do not set nest::vpn on mobile nodes. VPN service state is managed by NetworkManager.')
    }

    $wifi_lookup = lookup('nest::wifi', { default_value => '__nest_wifi_unset__' })
    if $wifi_lookup != '__nest_wifi_unset__' {
      fail('Do not set nest::wifi on mobile nodes. WiFi is managed by NetworkManager.')
    }

    $wifi_power_save_lookup = lookup('nest::wifi_power_save', { default_value => '__nest_wifi_power_save_unset__' })
    if $wifi_power_save_lookup != '__nest_wifi_power_save_unset__' {
      fail('Do not set nest::wifi_power_save on mobile nodes. WiFi is managed by NetworkManager.')
    }

    $gui_scaling_factor_lookup = lookup('nest::gui_scaling_factor', { default_value => '__nest_gui_scaling_factor_unset__' })
    if $gui_scaling_factor_lookup != '__nest_gui_scaling_factor_unset__' {
      fail('Do not set nest::gui_scaling_factor on mobile nodes. Graphical scaling is managed by GNOME.')
    }
  } else {
    $ambient_enabled_lookup = lookup('nest::ambient_enabled', { default_value => '__nest_ambient_enabled_unset__' })
    if $ambient_enabled_lookup != '__nest_ambient_enabled_unset__' {
      fail('Only set nest::ambient_enabled on mobile nodes.')
    }

    $idle_brightness_lookup = lookup('nest::idle_brightness', { default_value => '__nest_idle_brightness_unset__' })
    if $idle_brightness_lookup != '__nest_idle_brightness_unset__' {
      fail('Only set nest::idle_brightness on mobile nodes.')
    }
  }

  # Resource defaults
  if $facts['os'] {
    case $facts['os']['family'] {
      'Gentoo': {
        Firewalld_zone {
          interfaces       => [],
          sources          => [],
          masquerade       => false,
          purge_rich_rules => true,
          purge_services   => true,
          purge_ports      => true,
        }

        # MariaDB defaults
        Mysql::Db {
          charset => 'utf8mb3',
          collate => 'utf8mb3_general_ci',
        }

        Service {
          provider => 'systemd',
        }

        Sysctl {
          target  => '/etc/sysctl.d/nest.conf',
          require => File['/etc/sysctl.d'],
        }

        # Effectively disable resources that can't be managed in containers
        if $facts['is_container'] {
          Service <||> {
            ensure => undef,
          }

          # OpenVox's live systemd provider requires systemd as PID 1.
          # Keep image enablement policy without connecting to a live manager.
          if !$facts['systemd'] {
            Service <||> {
              provider => 'systemd_offline',
            }
          }

          Sysctl <||> {
            apply => false,
          }

          Systemd::Daemon_reload <||> {
            enable => false,
          }
        }
      }

      'Darwin': {
        Package {
          provider => 'homebrew',
        }
      }
    }
  }

  # Defaults above are dynamically scoped to classes contained below
  # See: https://www.puppet.com/docs/puppet/8/lang_scope.html#dynamic-scope

  # Contain classes and process knockouts from Hiera such that
  # Class['nest'] represents a complete configuration
  $knockouts = $classes.filter |$c| { $c =~ /^--/ }
  # A live host also receives stage3 classes through the empty build path.
  # Only image builds and explicit kernel operations own the next boot.
  $manage_boot = $facts['build'] in ['stage2', 'stage3', 'kernel'] or $facts['force_kernel_install'] in [1, '1', true]
  contain $classes.filter |$c| {
    $boot_class = $c in ['nest::base::bootloader', 'nest::base::kexec'] or $c =~ /^nest::firmware::/
    !($c in $knockouts or "--${c}" in $knockouts) and ($manage_boot or !$boot_class)
  }
}
