# Publish board projections locally; the web pods only read the exports.
class nest::service::flight_deck_snapshot {
  include nest::app::hermes

  $source = '/opt/flight-deck-snapshot'
  $hermes_home = $nest::app::hermes::managed_home
  # The serving pods still read this export. Only the source board follows Hermes.
  $root = '/home/joy/.hermes/flight-deck/snapshots'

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

  file { $root:
    ensure => directory,
    owner  => 'joy',
    group  => 'joy',
    mode   => '0700',
  }

  $boards = {
    'flight-deck-dev-snapshot'       => 'agent-requests-dev',
    'flight-deck-prod-snapshot'      => 'agent-requests',
    'flight-deck-directory-snapshot' => 'agent-directory',
  }
  $boards.each |$unit, $slug| {
    $export = "${root}/${slug}"
    $board = "${hermes_home}/kanban/boards/${slug}/kanban.db"

    file { [$export, "${export}/wizard-executions", "${export}/logs"]:
      ensure => directory,
      owner  => 'joy',
      group  => 'joy',
      mode   => '0700',
    }

    $seconds = $slug ? {
      'agent-requests-dev' => '00,30',
      'agent-directory'    => '07,37',
      default              => '15,45',
    }

    systemd::timer_wrapper { $unit:
      ensure            => present,
      command           => "/opt/hermes-agent/bin/hermes-python -I ${launcher} ${source}/board_snapshot.py --timeout 15 ${board} ${export}/kanban.db",
      on_active_sec     => '1s',
      on_calendar       => "*-*-* *:*:${seconds}",
      service_overrides => {
        'User'            => 'joy',
        'Group'           => 'joy',
        'Environment'     => ["HERMES_HOME=${hermes_home}"],
        'UMask'           => '0077',
        'TimeoutStartSec' => '20s',
        'NoNewPrivileges' => true,
      },
      timer_overrides   => { 'AccuracySec' => '1s' },
      require           => [Vcsrepo[$source], File[$launcher], File["${export}/wizard-executions"]],
    }
  }
}
