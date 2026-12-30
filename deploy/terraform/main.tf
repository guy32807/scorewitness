# One Confidential Space VM: encrypted memory, a measured image, no login, and no logs from the container.
# Checked with `terraform validate` only. It has not been applied yet.

locals {
  metadata = {
    "tee-image-reference"                       = var.image
    "tee-restart-policy"                        = "Never"
    "tee-env-SCOREWITNESS_ENCLAVE_MAX_MODEL_MB" = tostring(var.max_model_mb)
    "tee-mount"                                 = "type=tmpfs,source=tmpfs,destination=/opened,size=${(var.max_model_mb + 256) * 1024 * 1024}"
  }
}

resource "google_project_service" "apis" {
  for_each = toset(["compute.googleapis.com", "confidentialcomputing.googleapis.com"])

  service            = each.value
  disable_on_destroy = false
}

resource "google_service_account" "enclave" {
  account_id   = "scorewitness-enclave"
  display_name = "Scorewitness enclave"
}

# The launcher needs these to ask for evidence and to write its own start-up log. If the image is in a private
# Artifact Registry, also give this account the role artifactregistry.reader there.
resource "google_project_iam_member" "enclave" {
  for_each = toset(["roles/confidentialcomputing.workloadUser", "roles/logging.logWriter"])

  project = var.project
  role    = each.value
  member  = google_service_account.enclave.member
}

resource "google_compute_network" "enclave" {
  name                    = "scorewitness-enclave"
  auto_create_subnetworks = false
  depends_on              = [google_project_service.apis]
}

resource "google_compute_subnetwork" "enclave" {
  name          = "scorewitness-enclave"
  network       = google_compute_network.enclave.id
  ip_cidr_range = "10.10.0.0/28"
}

resource "google_compute_firewall" "clients" {
  name          = "scorewitness-enclave-clients"
  network       = google_compute_network.enclave.id
  source_ranges = var.clients
  target_tags   = ["scorewitness-enclave"]

  allow {
    protocol = "tcp"
    ports    = ["8080"]
  }
}

# The production image, and never confidential-space-debug. A debug VM lets its operator read everything, and the
# evidence says so.
data "google_compute_image" "confidential_space" {
  family  = "confidential-space"
  project = "confidential-space-images"
}

# The launcher reads its settings only at the first boot, so a change needs a new VM.
resource "terraform_data" "metadata" {
  triggers_replace = local.metadata
}

resource "google_compute_instance" "enclave" {
  name             = "scorewitness-enclave"
  zone             = var.zone
  machine_type     = var.machine_type
  min_cpu_platform = "AMD Milan"
  tags             = ["scorewitness-enclave"]
  metadata         = local.metadata

  confidential_instance_config {
    enable_confidential_compute = true
    confidential_instance_type  = "SEV"
  }

  shielded_instance_config {
    enable_secure_boot          = true
    enable_vtpm                 = true
    enable_integrity_monitoring = true
  }

  scheduling {
    on_host_maintenance = "TERMINATE"
  }

  boot_disk {
    initialize_params {
      image = data.google_compute_image.confidential_space.self_link
      size  = 50
      type  = "pd-ssd"
    }
  }

  network_interface {
    subnetwork = google_compute_subnetwork.enclave.id
    access_config {}
  }

  service_account {
    email  = google_service_account.enclave.email
    scopes = ["cloud-platform"]
  }

  lifecycle {
    replace_triggered_by = [terraform_data.metadata]
  }

  depends_on = [google_project_iam_member.enclave]
}
