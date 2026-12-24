# Read-only backup observer embedded in the production monitoring release.
class nest::service::backup_health {
  $dashboard = file('nest/backup-health.json')
  $falcon_dashboard = file('nest/falcon-watch/dashboard.json')
  $script = file('nest/backup-health.py')
  $encoded = base64('encode', $script)
  $digest = sha256($script)
  $bootstrap = base64('encode', file('nest/registry-bootstrap.sh'))
  $images = base64('encode', file('nest/registry-bootstrap.images'))
  $runbook = base64('encode', file('nest/registry-bootstrap.md'))
  $expiry = base64('encode', file('nest/joyride-expiry.py'))
}
