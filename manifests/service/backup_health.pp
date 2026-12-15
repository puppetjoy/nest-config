# Read-only backup observer embedded in the production monitoring release.
class nest::service::backup_health {
  $script = file('nest/backup-health.py')
  $encoded = base64('encode', $script)
  $digest = sha256($script)
}
