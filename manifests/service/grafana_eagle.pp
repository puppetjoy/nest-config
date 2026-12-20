# Only the public trust anchor is distributed. The private key lives in NSS on Eagle.
class nest::service::grafana_eagle {
  $ca      = base64('encode', file('nest/grafana-eagle/client-ca.pem'))
  $queries = base64('encode', file('nest/grafana-eagle/queries.py'))
  $wall    = base64('encode', file('nest/grafana-eagle/wall.html'))
  $browser = base64('encode', file('nest/grafana-eagle/browser.py'))
  $version = sha256("${ca}${queries}${wall}${browser}")
}
