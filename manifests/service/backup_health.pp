# Read-only backup observer embedded in the production monitoring release.
class nest::service::backup_health {
  $dashboard = file('nest/backup-health.json')
  $script = file('nest/backup-health.py')
  $encoded = base64('encode', $script)
  $digest = sha256($script)
  $expiry = base64('encode', file('nest/joyride-expiry.py'))
}
