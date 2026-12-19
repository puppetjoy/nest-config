class nest::service::patternkit (
  Sensitive $smoke_token,
  Sensitive $agent_token,
  Sensitive $studio_bridge_token,
) {
  if defined(Class['nest::kubernetes']) {
    $verified_image = $facts.dig('nest_patternkit_preview', 'verified_image')
    if $verified_image and $verified_image != '' and $verified_image != lookup('runtime_image', String) {
      fail('PatternKit staged preflight image does not match the configured runtime image')
    }
    $oauth_proxy_script_base64 = base64('encode', file('nest/app/patternkit/oauth_proxy.py'))
    $egress_proxy_script_base64 = base64('encode', file('nest/app/patternkit/egress_proxy.py'))
    $workbench_bridge_script_base64 = base64('encode', file('nest/app/patternkit/workbench_bridge.py'))
    $mobile_script_base64 = base64('encode', file('nest/app/patternkit/workbench_mobile.js'))
    $mobile_checksum = sha256($mobile_script_base64)
    $smoke_test_script_base64 = base64('encode', file('nest/app/patternkit/smoke_test.py'))
    $smoke_token_unwrapped = $smoke_token.unwrap
    $agent_token_unwrapped = $agent_token.unwrap
    $studio_bridge_token_unwrapped = $studio_bridge_token.unwrap

    notice('Pattern Kit Studio and its isolated workbench are managed by KubeCM')
  }
}
