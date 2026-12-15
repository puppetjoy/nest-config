# Only the public trust anchor is distributed. The private key lives in NSS on Eagle.
class nest::service::grafana_eagle {
  $ca      = base64('encode', file('nest/grafana-eagle/client-ca.pem'))
  $queries = base64('encode', file('nest/grafana-eagle/queries.py'))
  $version = sha256("${ca}${queries}")
}
