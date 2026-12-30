variable "project" {
  description = "The Google Cloud project of whoever operates the enclave. That can be a third party."
  type        = string
}

variable "region" {
  type    = string
  default = "us-east4"
}

variable "zone" {
  type    = string
  default = "us-east4-a"
}

variable "image" {
  description = "The enclave's image by digest, as in the terms: registry/name@sha256:..."
  type        = string

  validation {
    condition     = can(regex("@sha256:[0-9a-f]{64}$", var.image))
    error_message = "Name the image by its digest. A tag can point at other code tomorrow."
  }
}

variable "clients" {
  description = "The address ranges of the two sides, such as 203.0.113.7/32."
  type        = list(string)

  validation {
    condition     = length(var.clients) > 0 && !contains(var.clients, "0.0.0.0/0")
    error_message = "Give at least one range, and not the whole internet: anybody could fill up the enclave with runs."
  }
}

variable "machine_type" {
  type    = string
  default = "n2d-standard-8"
}

variable "max_model_mb" {
  description = "The largest model. It lies in memory next to the runtime, so give the machine about three times this."
  type        = number
  default     = 8192
}
