#!/usr/bin/env ruby
# frozen_string_literal: true

require 'base64'
require 'json'
require 'open3'
require 'yaml'

def resource(namespace, kind, name)
  output, status = Open3.capture2('kubectl', '-n', namespace, 'get', kind, name, '-o', 'json')
  abort 'Cannot verify registry binding' unless status.success?
  JSON.parse(output)
end

def secret(namespace, name, key)
  Base64.decode64(resource(namespace, 'secret', name).fetch('data').fetch(key))
end

standalone = ARGV.fetch(0) == 'standalone'
production = ARGV.first == 'production'
namespace = production ? 'default' : 'test'
scope = production ? 'roost-s3-production' : 'roost-s3-test'
endpoint = production ? 'https://172.22.4.3:19443' : 'https://172.22.4.3:18443'
name = standalone ? 'registry' : 'gitlab-registry'
access = resource(scope, 'bucketaccess', name)
claim = resource(scope, 'bucketclaim', name).fetch('status')
account = "ba-#{access.fetch('metadata').fetch('uid')}"
abort 'Unexpected access' unless access.dig('spec', 'bucketClaimName') == name && access.dig('status', 'accessGranted') && access.dig('status', 'accountID') == account
abort 'Bucket not ready' unless claim['bucketReady']
info = JSON.parse(secret(scope, name, 'BucketInfo')).fetch('spec')
client = info.fetch('secretS3')
if standalone
  abort 'Unexpected TEST account' unless account == 'ba-c713f459-18e7-48e3-9044-34d8dd56b0dc'
  abort 'Unexpected TEST bucket' unless claim['bucketName'] == 'bucket-73089f27-1550-4bff-863b-0d3fdb4df7f0'
  gc = resource(namespace, 'cronjob', 'registry-garbage-collect')
  abort 'Garbage collection not parked' unless gc.dig('spec', 'suspend') && Array(gc.dig('status', 'active')).empty?
  config = YAML.safe_load(secret(namespace, 'registry-config', 'config.yml')).fetch('storage')
else
  config = YAML.safe_load(secret(namespace, 'gitlab-registry-storage', 'config'))
end
s3 = config.fetch('s3')
abort 'Bucket mismatch' unless claim['bucketName'] == info['bucketName'] && s3['bucket'] == info['bucketName']
abort 'Endpoint mismatch' unless s3['secure'] && s3['regionendpoint'] == endpoint && client['endpoint'] == endpoint
abort 'Credential mismatch' unless s3.fetch('accesskey') == client.fetch('accessKeyID') && s3.fetch('secretkey') == client.fetch('accessSecretKey')
abort 'Unexpected registry prefix' unless s3.fetch('rootdirectory', '').empty?
puts "#{account} #{info.fetch('bucketName')}"
