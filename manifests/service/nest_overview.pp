# Keep Grafana legend templates opaque to Helm.
class nest::service::nest_overview {
  $encoded = base64('encode', file('nest/nest-overview.json'))
}
