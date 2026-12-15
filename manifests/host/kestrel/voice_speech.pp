class nest::host::kestrel::voice_speech {
  include 'apache::mod::proxy'
  include 'apache::mod::proxy_http'
  apache::mod { 'authz_host': }

  nest::lib::container { 'voice-speech':
    image   => 'registry.gitlab.joyfullee.me/nest/tools/voice-speech@sha256:f066a56bdd90fa542d4e9d65c49cdc7476d409f46a4b18d04e5a2c0428317283',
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
