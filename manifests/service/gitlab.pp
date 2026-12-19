class nest::service::gitlab (
  Optional[String]    $external_name          = undef,
  Optional[String]    $registry_external_name = undef,
  Optional[String]    $backups_namespace      = undef,
  Boolean             $https                  = false,
  String              $image                  = 'gitlab/gitlab-ce',
  Stdlib::Port        $ssh_port               = 22,
  Stdlib::Port        $web_port               = 80,
  Stdlib::Port        $registry_port          = 5050,
  Optional[Integer]   $default_theme          = undef,
  Optional[String]    $gmail_username         = undef,
  Optional[String]    $gmail_password         = undef,
  Integer             $puma_workers           = $nest::concurrency,
  Optional[Sensitive] $ssh_private_key        = undef,
) inherits nest {
  if defined(Class['nest::kubernetes']) {
    $ssh_load_balancer_ip = lookup('nest::host_records')["ssh.${nest::kubernetes::fqdn}"]
    $ssh_private_key_base64 = base64('encode', $ssh_private_key.unwrap)
    if $nest::kubernetes::namespace in ['default', 'test'] and $nest::kubernetes::service == 'gitlab-resources' {
      $production = $nest::kubernetes::namespace == 'default'
      $scope = $production ? { true => 'roost-s3-production', false => 'roost-s3-test' }
      $bucket = $production ? {
        true  => 'bucket-2a6ef29a-cca8-45a8-939c-8b7252931ce7',
        false => 'bucket-4dcdbf5f-a0a2-47c7-8472-a657299f0891',
      }
      $endpoint = $production ? { true => 'https://172.22.4.3:19443', false => 'https://172.22.4.3:18443' }
      $credential = generate('/bin/sh', '-c', "kubectl get secret -n ${scope} gitlab-cnpg-backups -o json").parsejson
      $info = base64('decode', $credential['data']['BucketInfo']).parsejson['spec']
      $s3 = $info['secretS3']
      if $info['bucketName'] != $bucket or $s3['endpoint'] != $endpoint or !$s3['accessKeyID'] or !$s3['accessSecretKey'] {
        fail('Invalid GitLab CNPG BucketInfo')
      }
      $cnpg_backups_bucket_config = {
        'BUCKET_NAME' => $info['bucketName'],
        'BUCKET_HOST' => $s3['endpoint'],
      }
      $cnpg_access = base64('encode', $s3['accessKeyID'])
      $cnpg_secret = base64('encode', $s3['accessSecretKey'])
    } elsif !($nest::kubernetes::namespace in ['default', 'test']) or $nest::kubernetes::service != 'gitlab' {
      $cnpg_backups_bucket_config = nest::kubernetes::bucket_config("${nest::kubernetes::main_service}-cnpg-backups")
    }

    if $nest::kubernetes::service == $nest::kubernetes::main_service {
      $effective_backups_namespace = $backups_namespace ? {
        undef   => $nest::kubernetes::namespace,
        default => $backups_namespace,
      }
      if $nest::kubernetes::namespace in ['default', 'test'] and $nest::kubernetes::service == 'gitlab' {
        $production = $nest::kubernetes::namespace == 'default'
        $scope = $production ? { true => 'roost-s3-production', false => 'roost-s3-test' }
        $endpoint = $production ? { true => 'https://172.22.4.3:19443', false => 'https://172.22.4.3:18443' }
        $expected = $production ? {
          true  => {
            'artifacts'     => 'bucket-37e76c99-cfe3-4002-8bcc-5c873534f135',
            'backups'       => 'bucket-b8f76091-ae70-406e-b989-64cc85d97ad0',
            'backups-tmp'   => 'bucket-774fe40d-dc92-4be1-bcef-ff8784431707',
            'lfs'           => 'bucket-857b02a8-49c2-47f9-ba1b-2d9704b00820',
            'packages'      => 'bucket-c8760b8f-73a7-4b41-b7b3-c940fc6310ec',
            'registry'      => 'bucket-c21e4051-9655-4e76-acba-09b3fea56600',
            'uploads'       => 'bucket-049b3667-7017-4359-a161-cc3d7a5dd536',
          },
          false => {
            'artifacts'    => 'bucket-61f6a090-c940-4f8e-b74b-d709ba4dabdb',
            'backups-tmp'  => 'bucket-ad0a20f8-8ba9-4a89-89cd-e5672f34c7f2',
            'lfs'          => 'bucket-2afe9a08-c172-4fc4-809a-ec3a62483629',
            'packages'     => 'bucket-821acbbf-6949-40f9-bd1c-fc513114835a',
            'registry'     => 'bucket-4aeb14df-cd19-41df-801a-35be647cb3bc',
            'uploads'      => 'bucket-f17221e1-0919-43ca-882c-ed7d867c699f',
          },
        }
        $stores = Hash($expected.map |$name, $bucket| {
          $secret = generate('/bin/sh', '-c', "kubectl get secret -n ${scope} gitlab-${name} -o json").parsejson
          $spec = base64('decode', $secret['data']['BucketInfo']).parsejson['spec']
          $client = $spec['secretS3']
          if $spec['bucketName'] != $bucket or $client['endpoint'] != $endpoint or
              empty($client['accessKeyID']) or empty($client['accessSecretKey']) {
            fail("Invalid ${scope} GitLab ${name} BucketInfo")
          }
          $toolbox_config = @("S3CFG")
            [default]
            access_key = ${client['accessKeyID']}
            secret_key = ${client['accessSecretKey']}
            host_base = ${client['endpoint'].regsubst('^https://', '')}
            host_bucket =
            bucket_location = us-east-1
            use_https = True
            | S3CFG
          $binding = {
            'config'      => base64('encode', $toolbox_config),
            'BUCKET_NAME' => $bucket,
            'client'      => $client,
            'connection'  => base64('encode', {
              'provider'              => 'AWS',
              'aws_access_key_id'     => $client['accessKeyID'],
              'aws_secret_access_key' => $client['accessSecretKey'],
              'endpoint'              => $client['endpoint'],
              'region'                => 'us-east-1',
              'path_style'            => true,
            }.to_json),
          }
          [$name, $binding]
        })
        $artifacts_bucket_config    = $stores['artifacts']
        $backups_tmp_bucket_config  = $stores['backups-tmp']
        $lfs_bucket_config          = $stores['lfs']
        $packages_bucket_config     = $stores['packages']
        $registry_bucket_config     = $stores['registry']
        $uploads_bucket_config      = $stores['uploads']
        $object_store_connection_base64 = $stores['artifacts']['connection']
        $registry = $registry_bucket_config['client']
        # Registry indents this fragment alongside delete and redirect keys.
        $driver = {
          'accesskey'      => $registry['accessKeyID'],
          'secretkey'      => $registry['accessSecretKey'],
          'region'         => 'us-east-1',
          'regionendpoint' => $registry['endpoint'],
          'bucket'         => $registry_bucket_config['BUCKET_NAME'],
          'chunksize'      => 67108864,
          'secure'         => true,
          'forcepathstyle' => true,
        }
        $registry_config_base64 = base64('encode', "s3: ${driver.to_json}")

        # No production backup credential in TEST. Toolbox defaults to scratch only.
        $backups_bucket_config = $production ? {
          true  => $stores['backups'],
          false => { 'BUCKET_NAME' => 'bucket-b8f76091-ae70-406e-b989-64cc85d97ad0' },
        }
        $backups_config_base64 = $production ? {
          true  => $stores['backups']['config'],
          false => $stores['backups-tmp']['config'],
        }
      } else {
        $backups_bucket_config      = nest::kubernetes::bucket_config("${nest::kubernetes::service}-backups", $effective_backups_namespace)
        $bucket_user = nest::kubernetes::bucket_user(lookup('ceph_object_store'), $nest::kubernetes::service, lookup('ceph_namespace'))

        $artifacts_bucket_config   = nest::kubernetes::bucket_config("${nest::kubernetes::service}-artifacts")
        $backups_tmp_bucket_config  = nest::kubernetes::bucket_config("${nest::kubernetes::service}-backups-tmp")
        $lfs_bucket_config         = nest::kubernetes::bucket_config("${nest::kubernetes::service}-lfs")
        $packages_bucket_config    = nest::kubernetes::bucket_config("${nest::kubernetes::service}-packages")
        $registry_bucket_config    = nest::kubernetes::bucket_config("${nest::kubernetes::service}-registry")
        $uploads_bucket_config     = nest::kubernetes::bucket_config("${nest::kubernetes::service}-uploads")

        $endpoint = $bucket_user['Endpoint']
        $host_base = $endpoint.regsubst('^https?://', '')

        # Expects s3cmd config
        # see: https://docs.gitlab.com/charts/backup-restore/#backups-to-s3
        # example: https://docs.gitlab.com/charts/advanced/external-object-storage/#backups-storage-example
        $backups_config = @("S3CFG")
          [default]
          access_key = ${backups_bucket_config['AWS_ACCESS_KEY_ID']}
          secret_key = ${backups_bucket_config['AWS_SECRET_ACCESS_KEY']}
          host_base = ${backups_bucket_config['BUCKET_HOST']}
          host_bucket = %(bucket)s.${backups_bucket_config['BUCKET_HOST']}
          use_https = False
          | S3CFG

        # Object Storage connection for GitLab Rails
        # see: https://docs.gitlab.com/charts/charts/globals/#connection
        # example: https://gitlab.com/gitlab-org/charts/gitlab/-/blob/master/examples/objectstorage/rails.s3.yaml
        $object_store_connection = @("YAML")
          provider: AWS
          aws_access_key_id: ${bucket_user['AccessKey']}
          aws_secret_access_key: ${bucket_user['SecretKey']}
          endpoint: ${endpoint}
          | YAML

        # Registry object storage config
        # see: https://docs.gitlab.com/charts/charts/registry/#storage
        # example: https://gitlab.com/gitlab-org/charts/gitlab/-/blob/master/examples/objectstorage/registry.s3.yaml
        $registry_config = @("YAML")
          s3:
            accesskey: ${bucket_user['AccessKey']}
            secretkey: ${bucket_user['SecretKey']}
            region: not-important
            regionendpoint: ${endpoint}
            bucket: ${registry_bucket_config['BUCKET_NAME']}
            chunksize: 67108864 # 64 MiB
            secure: false
          | YAML

        $backups_config_base64          = base64('encode', $backups_config)
        $object_store_connection_base64 = base64('encode', $object_store_connection)
        $registry_config_base64         = base64('encode', $registry_config)
      }

      if $gmail_password {
        $gmail_password_base64 = base64('encode', $gmail_password)
      } else {
        $gmail_password_base64 = undef
      }
    }
  } else {
    if empty($external_name) {
      fail('The external name must be set for the GitLab service')
    }

    if $https {
      $external_url = "https://${external_name}"

      if $registry_external_name {
        $registry_url = "https://${registry_external_name}"
      }
    } else {
      $external_url = $web_port ? {
        80      => "http://${external_name}",
        default => "http://${external_name}:${http_port}",
      }

      if $registry_external_name {
        $registry_url = $registry_port ? {
          5050    => "http://${registry_external_name}",
          default => "http://${registry_external_name}:${registry_port}",
        }
      }
    }

    $publish = [
      "${web_port}:${web_port}",

      $ssh_port ? {
        22      => '2222:22',
        default => "${ssh_port}:22",
      },

      $registry_external_name ? {
        undef   => [],
        default => "${registry_port}:${registry_port}",
      },
    ].flatten

    nest::lib::srv { 'gitlab': }
    ->
    file {
      default:
        owner => 'root',
        group => 'root',
      ;

      '/srv/gitlab/gitlab.rb':
        mode      => '0600',
        content   => template('nest/gitlab/gitlab.rb.erb'),
        show_diff => false,
      ;

      [
        '/srv/gitlab/config',
        '/srv/gitlab/logs',
        '/srv/gitlab/data',
      ]:
        ensure => directory,
      ;
    }
    ->
    nest::lib::container { 'gitlab':
      image   => $image,
      cap_add => ['SYS_CHROOT'],
      env     => ["GITLAB_OMNIBUS_CONFIG=from_file('/omnibus_config.rb')"],
      publish => $publish,
      volumes => [
        '/srv/gitlab/gitlab.rb:/omnibus_config.rb:ro',
        '/srv/gitlab/config:/etc/gitlab',
        '/srv/gitlab/logs:/var/log/gitlab',
        '/srv/gitlab/data:/var/opt/gitlab',
      ],
    }

    unless $facts['is_container'] {
      File['/srv/gitlab/gitlab.rb']
      ~> Service['container-gitlab']
    }
  }
}
