# Owl's rootless Blender recipe. Builds are explicit, never part of catalog application.
class nest::tool::blender {
  if $facts['networking']['hostname'] != 'owl' {
    fail('The headless Blender launcher requires Owl')
  }

  $recipe = '/usr/local/lib/blender-headless'
  file { $recipe:
    ensure => directory,
    owner  => 'root',
    group  => 'root',
    mode   => '0755',
  }

  $assets = {
    'build'            => '0755',
    'compile'          => '0644',
    'package.use'      => '0644',
    'check.py'         => '0644',
    'blender-headless' => '0755',
  }
  $assets.each |String $asset, String $mode| {
    file { "${recipe}/${asset}":
      ensure => file,
      owner  => 'root',
      group  => 'root',
      mode   => $mode,
      source => "puppet:///modules/nest/tool/blender/${asset}",
    }
  }

  file { '/usr/local/bin/blender-headless':
    ensure => link,
    target => "${recipe}/blender-headless",
  }
}
