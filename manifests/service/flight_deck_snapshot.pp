# Publish the DEV board projection locally; the web pod only reads the export.
class nest::service::flight_deck_snapshot {
  $source = '/opt/flight-deck-snapshot'
  $root = '/home/joy/.hermes/flight-deck/snapshots'
  $export = "${root}/agent-requests-dev"
  $board = '/home/joy/.hermes/kanban/boards/agent-requests-dev/kanban.db'
  $launcher = '/usr/local/bin/flight-deck-snapshot-admitted.py'

  file { $launcher:
    ensure => file,
    owner  => 'root',
    group  => 'root',
    mode   => '0644',
    source => 'puppet:///modules/nest/scripts/flight-deck-snapshot-admitted.py',
  }

  vcsrepo { $source:
    ensure   => present,
    provider => git,
    source   => 'https://gitlab.joyfullee.me/nest/flight-deck.git',
    revision => '76d982d49f48629c581720f29c578f23e0a36f60',
  }

  file { [$root, $export, "${export}/wizard-executions"]:
    ensure => directory,
    owner  => 'joy',
    group  => 'joy',
    mode   => '0700',
  }

  systemd::timer_wrapper { 'flight-deck-dev-snapshot':
    ensure            => present,
    command           => "/opt/hermes-agent/bin/hermes-python -I ${launcher} ${source}/board_snapshot.py --timeout 15 ${board} ${export}/kanban.db",
    on_active_sec     => '1s',
    on_calendar       => '*-*-* *:*:00,30',
    service_overrides => {
      'User'            => 'joy',
      'Group'           => 'joy',
      'Environment'     => ['HERMES_HOME=/home/joy/.hermes'],
      'UMask'           => '0077',
      'TimeoutStartSec' => '20s',
      'NoNewPrivileges' => true,
    },
    timer_overrides   => { 'AccuracySec' => '1s' },
    require           => [Vcsrepo[$source], File[$launcher], File["${export}/wizard-executions"]],
  }
}
