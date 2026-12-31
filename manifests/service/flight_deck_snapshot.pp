# Publish board projections locally; the web pods only read the exports.
class nest::service::flight_deck_snapshot {
  include nest::app::hermes

  $source = '/opt/flight-deck-snapshot'
  $hermes_home = $nest::app::hermes::managed_home
  # The serving pods still read this export. Only the source board follows Hermes.
  $root = '/home/joy/.hermes/flight-deck/snapshots'
  $parent = dirname($root)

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
    revision => '057b9638c48c9c1eec70c9f7a489768e63609a8a',
  }

  file { [$parent, $root]:
    ensure => directory,
    owner  => 'joy',
    group  => 'joy',
    mode   => '0700',
  }
  File[$hermes_home] -> File[$parent] -> File[$root]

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

    $command = "/opt/hermes-agent/bin/hermes-python -I ${launcher} ${source}/board_snapshot.py"
    $paths = "${board} ${export}/kanban.db"
    $credentials = {
      'User'            => 'joy',
      'Group'           => 'joy',
      'Environment'     => ["HERMES_HOME=${hermes_home}"],
      'UMask'           => '0077',
      'NoNewPrivileges' => true,
    }
    $dependencies = [Vcsrepo[$source], File[$launcher], File["${export}/wizard-executions"]]

    if $slug in ['agent-requests-dev', 'agent-requests'] {
      systemd::manage_unit { "${unit}-watch.service":
        enable        => true,
        active        => true,
        unit_entry    => { 'Description' => "Publish committed Flight Deck changes for ${slug}" },
        service_entry => $credentials + {
          'ExecStart'  => "${command} --watch ${paths}",
          'Restart'    => 'always',
          'RestartSec' => '5s',
        },
        install_entry => { 'WantedBy' => 'multi-user.target' },
        require       => $dependencies,
      }
      # Refresh the long-lived process when the pinned implementation changes.
      [Vcsrepo[$source], File[$launcher]] ~> Service["${unit}-watch.service"]
    }

    $calendar = $slug ? {
      'agent-requests-dev' => '*-*-* *:0/5:00',
      'agent-directory'    => '*-*-* *:*:07,37',
      default              => '*-*-* *:0/5:15',
    }

    systemd::timer_wrapper { $unit:
      ensure            => present,
      command           => "${command} --timeout 15 ${paths}",
      on_active_sec     => '1s',
      on_calendar       => $calendar,
      service_overrides => $credentials + { 'TimeoutStartSec' => '20s' },
      timer_overrides   => { 'AccuracySec' => '1s' },
      require           => $dependencies,
    }
  }
}
