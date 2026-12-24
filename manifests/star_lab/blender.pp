# Owl's rootless Blender recipe. Builds are explicit, never part of an agent run.
class nest::star_lab::blender {
  $recipe = '/usr/local/lib/star-blender'
  file { $recipe:
    ensure => directory,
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
      mode   => $mode,
      source => "puppet:///modules/nest/star_lab/blender/${asset}",
    }
  }

  file { '/usr/local/bin/star-blender':
    ensure => link,
    target => "${recipe}/star-blender",
  }
}
