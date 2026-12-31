class nest::host::kestrel::voice_speech {
  include 'apache::mod::proxy'
  include 'apache::mod::proxy_http'
  apache::mod { 'authz_host': }

  file { '/var/lib/bge-speech.lock':
    ensure => file,
    mode   => '0444',
  }

  file { '/usr/local/lib/nest-speech.py':
    ensure => file,
    mode   => '0644',
    source => 'puppet:///modules/nest/voice-speech/service.py',
  }

  unless $facts['is_container'] {
    File['/usr/local/lib/nest-speech.py'] ~> Service['container-voice-speech']
  }

  nest::lib::container { 'voice-speech':
    env     => ['NEST_SPEECH_GATE=/gate'],
    volumes => ['/var/lib/bge-speech.lock:/gate:ro', '/usr/local/lib/nest-speech.py:/opt/voice-speech/service.py:ro'],
    require => [File['/var/lib/bge-speech.lock'], File['/usr/local/lib/nest-speech.py']],
    image   => 'registry.gitlab.joyfullee.me/nest/tools/voice-speech@sha256:80ecea5a10c653a76e62c8ae4d20be4a2b1e38a839a5337f60e87c781818ca3a',
    devices => ['/dev/dri/renderD128'],
    publish => ['127.0.0.1:18090:8090'],
    tmpfs   => ['/tmp:rw,nosuid,nodev,mode=1777,size=1g'],
  }

  nest::lib::reverse_proxy { 'voice-speech.nest':
    destination  => '127.0.0.1:18090',
    ssl          => false,
    timeout      => 300,
    extra_params => {
      'custom_fragment' => "<Location />\n  Require ip 172.22.4.0/24 127.0.0.1 ::1\n</Location>",
    },
  }
}
