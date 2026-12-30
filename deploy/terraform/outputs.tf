output "enclave" {
  description = "For `scorewitness sealed join --enclave`."
  value       = "http://${google_compute_instance.enclave.network_interface[0].access_config[0].nat_ip}:8080"
}

output "workload" {
  description = "Goes into the terms."
  value       = split("@", var.image)[1]
}
