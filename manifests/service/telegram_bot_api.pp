# One loopback Bot API for Owl's multiplexed gateway. No public ingress.
class nest::service::telegram_bot_api (
  Sensitive[String[1]]                     $api_id,
  Sensitive[String[1]]                     $api_hash,
  Hash[String[1], Enum['paused', 'local']] $routes = {},
) {
  $revision = '5df614c91dab8662cfbb24a501ec89949fdcfebb'
  $source = "/usr/src/telegram-bot-api-${revision}"
  $target = "${source}/build/telegram-bot-api"
  $instances = lookup('nest::app::hermes::instances', Hash)
  $bots = $routes.map |$profile, $mode| {
    $id = assert_type(Pattern[/\A[1-9][0-9]+\z/], $instances.dig($profile, 'telegram_bot_id'))
    [$id, $mode]
  }
  $routing = $bots.reduce({}) |$memo, $bot| {
    $memo + { $bot[0] => $bot[1] }
  }
  if $routing.length != $routes.length {
    fail('Telegram profiles must have distinct bot IDs')
  }
  if $api_id.unwrap !~ /\A[1-9][0-9]{0,9}\z/ or $api_hash.unwrap !~ /\A[0-9a-fA-F]{32}\z/ {
    fail('Invalid Telegram application credentials')
  }

  vcsrepo { $source:
    ensure     => present,
    provider   => git,
    source     => 'https://github.com/tdlib/telegram-bot-api.git',
    revision   => $revision,
    submodules => true,
  }
  exec { 'build-telegram-bot-api':
    command  => [
      "test \"$(git rev-parse HEAD)\" = ${revision}",
      'test "$(git -C td rev-parse HEAD)" = f10611ee1f03f91ddae8185483a1ccfd3d664668',
      "cmake -S . -B build -GNinja -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_FLAGS_RELEASE='-O1 -DNDEBUG' -DTD_ENABLE_LTO=OFF",
      'nice -n 12 cmake --build build --target telegram-bot-api -j3',
    ].join(' && '),
    provider => shell,
    cwd      => $source,
    path     => ['/usr/bin', '/bin'],
    creates  => $target,
    timeout  => 0,
    require  => Vcsrepo[$source],
  }
  file { '/usr/local/bin/telegram-bot-api':
    ensure  => link,
    target  => $target,
    require => Exec['build-telegram-bot-api'],
  }
  file { '/etc/telegram-bot-api.env':
    ensure    => file,
    owner     => 'root',
    group     => 'root',
    mode      => '0600',
    show_diff => false,
    backup    => false,
    content   => Sensitive("TELEGRAM_API_ID=${api_id.unwrap}\nTELEGRAM_API_HASH=${api_hash.unwrap}\n"),
  }
  file { ['/etc/hermes', '/var/spool/telegram-media']:
    ensure => directory,
    owner  => 'root',
    group  => $nest::user,
    mode   => '0750',
  }
  $routing.keys.each |$id| {
    file { "/var/spool/telegram-media/${id}":
      ensure => directory,
      owner  => $nest::user,
      group  => $nest::user,
      mode   => '2700',
      before => File['/etc/hermes/telegram-local.json'],
    }
  }
  file { '/etc/tmpfiles.d/telegram-media.conf':
    mode    => '0644',
    content => "e /var/spool/telegram-media/* - - - 6h\n",
  }
  file { '/etc/telegram-bot-api.nft':
    mode    => '0644',
    content => @("NFT"),
      table inet telegram_local
      flush table inet telegram_local
      table inet telegram_local {
        chain input {
          type filter hook input priority filter; policy accept;
          iifname != "lo" ip daddr 127.0.0.1 tcp dport 8081 drop
        }
        chain output {
          type filter hook output priority filter; policy accept;
          ip daddr 127.0.0.1 tcp dport 8081 meta skuid != "${nest::user}" reject
        }
      }
      | NFT
  }
  systemd::unit_file { 'telegram-bot-api.service':
    source => 'puppet:///modules/nest/service/telegram-bot-api.service',
  }
  service { 'telegram-bot-api.service':
    ensure    => running,
    enable    => true,
    require   => File['/var/spool/telegram-media'],
    subscribe => [
      File['/usr/local/bin/telegram-bot-api', '/etc/telegram-bot-api.env', '/etc/telegram-bot-api.nft'],
      Systemd::Unit_file['telegram-bot-api.service'],
    ],
  }
  file { '/etc/hermes/telegram-local.json':
    ensure  => file,
    owner   => 'root',
    group   => $nest::user,
    mode    => '0640',
    content => stdlib::to_json($routing),
    require => Service['telegram-bot-api.service'],
  }
}
