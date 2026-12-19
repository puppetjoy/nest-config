class nest::service::registry (
  Sensitive $admin_password,
) {
  if defined(Class['nest::kubernetes']) {
    $admin_password_base64 = base64('encode', $admin_password.unwrap)
    $admin_salt = fqdn_rand_string(22, undef, "${nest::kubernetes::service_name}-admin")
    $admin_password_hash = pw_hash($admin_password, 'bcrypt', "05\$${admin_salt}")

    if $nest::kubernetes::namespace == 'test' and $nest::kubernetes::service == 'registry' {
      # The COSI controller owns the credential in its isolated namespace.
      $credential = generate('/bin/sh', '-c', 'kubectl get secret -n roost-s3-test registry -o json').parsejson
      $info = base64('decode', $credential['data']['BucketInfo']).parsejson['spec']
      $s3 = $info['secretS3']
      # Fail closed if a replacement claim points at a different bucket.
      if $info['bucketName'] != 'bucket-73089f27-1550-4bff-863b-0d3fdb4df7f0' or
          $s3['endpoint'] != 'https://172.22.4.3:18443' or !$s3['accessKeyID'] or !$s3['accessSecretKey'] {
        fail('Invalid TEST registry BucketInfo')
      }
      $bucket_config = {
        'AWS_ACCESS_KEY_ID'     => $s3['accessKeyID'],
        'AWS_SECRET_ACCESS_KEY' => $s3['accessSecretKey'],
        'BUCKET_HOST'           => $s3['endpoint'],
        'BUCKET_NAME'           => $info['bucketName'],
      }
    } else {
      $bucket_config = nest::kubernetes::bucket_config($nest::kubernetes::service)
    }

    # Random value used for load balancing
    $http_secret = fqdn_rand_string(32, undef, "${nest::kubernetes::service_name}-http")

    # Keep the UI signing key stable across resource-only upgrades.
    $existing_ui = if $nest::kubernetes::namespace in ['default', 'test'] and $nest::kubernetes::service == 'registry-resources' {
      generate('/bin/sh', '-c', "kubectl get secret -n ${nest::kubernetes::namespace} registry-ui --ignore-not-found -o json").strip
    } else {
      ''
    }
    $ui_secret = if $existing_ui == '' {
      base64('encode', generate('/usr/bin/openssl', 'rand', '-hex', '64').chomp)
    } else {
      $ui = $existing_ui.parsejson
      if $ui['metadata']['annotations']['meta.helm.sh/release-name'] != 'registry-resources' or !$ui['data']['SECRET_KEY_BASE'] {
        fail('Invalid registry UI secret')
      }
      base64('encode', base64('decode', $ui['data']['SECRET_KEY_BASE']))
    }
  }
}
