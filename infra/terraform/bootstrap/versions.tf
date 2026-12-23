terraform {
  required_version = "= 1.17.3"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "= 8.12.0"
    }
  }

  backend "gcs" {
    bucket = "udm-2319d-terraform-state"
    prefix = "terraform/bootstrap"
  }
}

provider "google" {
  project                         = "udm-2319d"
  region                          = "us-central1"
  add_terraform_attribution_label = false
}
