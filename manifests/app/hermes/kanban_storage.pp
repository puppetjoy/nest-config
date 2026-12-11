# Stage an empty, protected location for a future Kanban board database.
# This class is opt-in and does not move or select any existing board data.
class nest::app::hermes::kanban_storage (
  String[1]           $service_group,
  Stdlib::Absolutepath $protected_parent = '/var/lib/hermes',
  Stdlib::Absolutepath $storage_path     = '/var/lib/hermes/kanban-board',
) {
  $database_path = "${storage_path}/board.sqlite3"

  file { $protected_parent:
    ensure => directory,
    tag    => 'hermes_kanban_storage_stage',
    owner  => 'root',
    group  => 'root',
    mode   => '0755',
  }

  file { $storage_path:
    ensure  => directory,
    tag     => 'hermes_kanban_storage_stage',
    owner   => 'root',
    group   => $service_group,
    mode    => '3770',
    require => File[$protected_parent],
  }

  # Native resolves named boards beneath <HERMES_KANBAN_HOME>/kanban/boards.
  # These paths remain unselected until the separately guarded cutover.
  $kanban = "${storage_path}/kanban"
  $boards = "${kanban}/boards"
  file { [$kanban, $boards]:
    ensure => directory,
    owner  => 'root',
    group  => $service_group,
    mode   => '0750',
    tag    => 'hermes_kanban_storage_stage',
  }
  File[$storage_path] -> File[$kanban] -> File[$boards]

  ['agent-requests', 'agent-requests-dev'].each |$slug| {
    $board_path = "${boards}/${slug}"
    file { $board_path:
      ensure  => directory,
      owner   => 'root',
      group   => $service_group,
      mode    => '3770',
      tag     => 'hermes_kanban_storage_stage',
      require => File[$boards],
    }
    file { "${board_path}/kanban.db":
      ensure  => file,
      owner   => 'root',
      group   => $service_group,
      mode    => '0660',
      tag     => 'hermes_kanban_storage_stage',
      require => File[$board_path],
    }
  }

  file { $database_path:
    ensure  => file,
    tag     => 'hermes_kanban_storage_stage',
    owner   => 'root',
    group   => $service_group,
    mode    => '0660',
    require => File[$storage_path],
  }
}
