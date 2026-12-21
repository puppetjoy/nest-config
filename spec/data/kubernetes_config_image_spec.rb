require 'spec_helper'

RSpec.describe 'Kubernetes config image references' do
  let(:repo_root) { File.expand_path('../..', __dir__) }
  let(:common_yaml) { File.read(File.join(repo_root, 'data/kubernetes/common.yaml')) }
  let(:test_yaml) { File.read(File.join(repo_root, 'data/kubernetes/test.yaml')) }
  let(:hermes_webapp_yaml) { File.read(File.join(repo_root, 'data/kubernetes/app/hermes-webapp.yaml')) }
  let(:honcho_yaml) { File.read(File.join(repo_root, 'data/kubernetes/app/honcho.yaml')) }
  let(:monitoring_yaml) { File.read(File.join(repo_root, 'data/kubernetes/service/kube-prometheus-stack/monitoring.yaml')) }
  let(:monitoring_values) { YAML.safe_load(monitoring_yaml, aliases: true).fetch('values').fetch('kube-state-metrics') }
  let(:registry_yaml) { File.read(File.join(repo_root, 'data/kubernetes/app/registry.yaml')) }
  let(:ci_yaml) { File.read(File.join(repo_root, '.gitlab-ci.yml')) }

  it 'defines the Nest config image with an explicit tag' do
    expect(common_yaml).to include(%(config_image: "%{lookup('config_registry')}/nest/config/main:latest"))
  end

  it 'uses the tagged config image alias for the shared backup CronJob' do
    expect(common_yaml).to match(%r{kind: CronJob.*image: "%\{lookup\('config_image'\)\}"}m)
    expect(common_yaml).not_to include(%(image: "%{lookup('config_registry')}/nest/config/main"))
  end

  it 'lets recurring config-image durability jobs start from a cached image during registry outages' do
    durability_job_yamls = [common_yaml, test_yaml]

    expect(durability_job_yamls).to all(match(%r{kind: CronJob.*image: "%\{lookup\('config_image'\)\}"\n\s+imagePullPolicy: IfNotPresent}m))
  end

  it 'bounds Hermes full-home backups when the config image cannot be pulled or found in cache' do
    expect(hermes_webapp_yaml).to match(
      %r{kind: CronJob.*activeDeadlineSeconds: "%\{alias\('backup_job_active_deadline_seconds'\)\}".*imagePullPolicy: Always}m,
    )
  end

  it 'bounds shared backup jobs so image pull stalls cannot block future schedules' do
    expect(common_yaml).to include('backup_job_active_deadline_seconds: 7200')
    expect(common_yaml).to include(%(activeDeadlineSeconds: "%{alias('backup_job_active_deadline_seconds')}"))
  end

  it 'keeps Honcho backups on the Nest config image path with a tighter pull deadline' do
    expect(honcho_yaml).to include('backup_job_active_deadline_seconds: 1800')
    expect(honcho_yaml).not_to match(%r{^  backup:\n    apiVersion:})
  end

  it 'opts the standalone registry out of inherited full backups and restores' do
    expect(YAML.safe_load(registry_yaml, aliases: true).fetch('resources')).to include('backup' => {}, 'restore' => {})
  end

  it 'covers pinned Eyrie images in the offline bootstrap set' do
    images = File.readlines(File.join(repo_root, 'files/registry-bootstrap.images')).map { |line| line.split.first }
    pins = Dir[File.join(repo_root, 'data/kubernetes/app/**/*.yaml')].flat_map do |path|
      File.read(path).scan(%r{registry\.eyrie/[\w./-]+@sha256:[a-f0-9]{64}})
    end
    expect(pins - images).to be_empty
  end

  it 'bounds restores and allows services to override complete backup and restore schedules' do
    expect(common_yaml).to include(%(schedule: "%{lookup('backup_schedule')}"))
    expect(test_yaml).to include('restore_job_active_deadline_seconds: 7200')
    expect(test_yaml).to include(%(activeDeadlineSeconds: "%{alias('restore_job_active_deadline_seconds')}"))
    expect(test_yaml).to include(%(schedule: "%{lookup('restore_schedule')}"))
  end

  it 'keeps kube-state-metrics from listing Secret payloads cluster-wide' do
    collectors = monitoring_values.fetch('collectors')

    expect(collectors).to eq(
      [
        'certificatesigningrequests', 'configmaps', 'cronjobs', 'daemonsets',
        'deployments', 'endpoints', 'endpointslices', 'horizontalpodautoscalers',
        'ingresses', 'jobs', 'leases', 'limitranges',
        'mutatingwebhookconfigurations', 'namespaces', 'networkpolicies', 'nodes',
        'persistentvolumeclaims', 'persistentvolumes', 'poddisruptionbudgets', 'pods',
        'replicasets', 'replicationcontrollers', 'resourcequotas', 'services',
        'statefulsets', 'storageclasses', 'validatingwebhookconfigurations',
        'volumeattachments'
      ],
    )
  end

  it 'uses the tagged config image alias for Honcho init jobs' do
    expect(honcho_yaml).to include(%(image: "%{lookup('config_image')}"))
    expect(honcho_yaml).not_to include(%(image: "%{lookup('config_registry')}/nest/config/main"))
  end

  it 'publishes the config manifest with the explicit latest tag used by jobs' do
    expect(ci_yaml).to include('"${CI_REGISTRY}/${IMAGE}:latest"')
    expect(ci_yaml).to include('"registry.eyrie/${IMAGE}:latest"')
  end
end
