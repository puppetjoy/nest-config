# Owl's rootless Blender recipe. Builds are explicit, never part of an agent run.
class nest::star_lab::blender {
  if $facts['networking']['hostname'] != 'owl' {
    fail('The Star Blender launcher requires Owl')
  }

  $recipe = '/usr/local/lib/star-blender'
  file { $recipe:
    ensure => directory,
    owner  => 'root',
    group  => 'root',
    mode   => '0755',
  }

  $assets = {
    'build'        => '0755',
    'compile'      => '0644',
    'package.use'  => '0644',
    'check.py'     => '0644',
    'star-blender' => '0755',
  }
  $assets.each |String $asset, String $mode| {
    file { "${recipe}/${asset}":
      ensure => file,
      owner  => 'root',
      group  => 'root',
      mode   => $mode,
      source => "puppet:///modules/nest/star_lab/blender/${asset}",
    }
  }

  file { '/usr/local/bin/star-blender':
    ensure => link,
    target => "${recipe}/star-blender",
  }
}
