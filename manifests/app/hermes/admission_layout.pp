# Provision the stable lock inode without publishing a Native scope selection.
# Scope activation is a separate, quiesced operation; never manage its records
# or purge the runtime lease ledger in this class.
class nest::app::hermes::admission_layout (
  String[1] $service_user,
  String[1] $service_group,
  Boolean   $stage_owl_inventory = false,
) {
  $parent = '/var/lib/hermes-admission'
  $lock = "${parent}/.maintenance-admission-v1"

  file { $parent:
    ensure => directory,
    owner  => 'root',
    group  => 'root',
    mode   => '0755',
  }

  file { $lock:
    ensure  => directory,
    owner   => $service_user,
    group   => $service_group,
    mode    => '0700',
    require => File[$parent],
  }

  if $stage_owl_inventory {
    file { "${parent}/inventories":
      ensure  => directory,
      owner   => 'root',
      group   => 'root',
      mode    => '0755',
      require => File[$parent],
    }
    file { "${parent}/inventories/owl.json":
      ensure  => file,
      owner   => 'root',
      group   => 'root',
      mode    => '0644',
      content => file('nest/app/hermes/owl-maintenance-ledgers.json'),
      require => File["${parent}/inventories"],
    }
  }
}
