# Native build in the Nest Stage1 tool container, never on the serving host.
class nest::tool::voice_speech {
  nest::lib::package { [
    'dev-build/cmake',
    'dev-build/meson',
    'dev-build/ninja',
    'dev-python/markupsafe',
    'dev-util/glslang',
    'dev-util/spirv-headers',
    'media-libs/shaderc',
    'x11-libs/libdrm',
  ]:
    ensure => installed,
    before => Exec['build_voice_speech'],
  }

  file { '/opt/voice-speech':
    ensure  => directory,
    source  => 'puppet:///modules/nest/voice-speech',
    recurse => true,
    mode    => '0755',
  }

  exec { 'build_voice_speech':
    command => '/bin/bash /opt/voice-speech/build.sh',
    creates => '/opt/voice-speech/bin/vkcheck',
    require => File['/opt/voice-speech'],
    timeout => 0,
  }
}
