# Stage an empty, protected location for a future Kanban board database.
# This class is opt-in and does not move or select any existing board data.
class nest::app::hermes::kanban_storage (
  Stdlib::Absolutepath $protected_parent = '/var/lib/hermes',
  Stdlib::Absolutepath $storage_path     = '/var/lib/hermes/kanban-board',
  String[1]           $service_group,
) {
  $database_path = "${storage_path}/board.sqlite3"

  file { $protected_parent:
    ensure => directory,
    owner  => 'root',
    group  => 'root',
    mode   => '0755',
  }

  file { $storage_path:
    ensure  => directory,
    owner   => 'root',
    group   => $service_group,
    mode    => '3770',
    require => File[$protected_parent],
  }

  file { $database_path:
    ensure  => file,
    owner   => 'root',
    group   => $service_group,
    mode    => '0660',
    require => File[$storage_path],
  }
}
