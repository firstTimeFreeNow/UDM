locals {
  project_id     = "udm-2319d"
  project_number = "842777373003"
  deployer       = "serviceAccount:udm-bff-deployer@udm-2319d.iam.gserviceaccount.com"
  runtime        = "serviceAccount:udm-bff-runtime@udm-2319d.iam.gserviceaccount.com"
  secret_names = toset([
    "udm-bff-shared-secret",
    "udm-talewiki-database-url",
    "udm-talewiki-gemini-api-key",
  ])
}

# Adoption only: preserve existing settings and grants. Workload isolation is
# a later plan, after imports have produced a no-change baseline.
resource "google_storage_bucket" "snapshots" {
  name                        = "udm-talewiki-snapshots"
  location                    = "US-CENTRAL1"
  storage_class               = "STANDARD"
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  force_destroy               = false
  soft_delete_policy {
    retention_duration_seconds = 604800
  }
  lifecycle {
    prevent_destroy = true
  }
}

resource "google_service_account" "bff" {
  for_each     = toset(["udm-bff-deployer", "udm-bff-runtime"])
  account_id   = each.key
  display_name = each.key
  lifecycle {
    prevent_destroy = true
  }
}

resource "google_iam_workload_identity_pool" "github" {
  workload_identity_pool_id = "udm-github"
  display_name              = "UDM GitHub Actions"
  lifecycle {
    prevent_destroy = true
  }
}

resource "google_iam_workload_identity_pool_provider" "github" {
  workload_identity_pool_id          = google_iam_workload_identity_pool.github.workload_identity_pool_id
  workload_identity_pool_provider_id = "github"
  attribute_condition                = "assertion.repository_id == '1449648810' && assertion.ref == 'refs/heads/main'"
  attribute_mapping = {
    "google.subject"          = "assertion.sub"
    "attribute.repository_id" = "assertion.repository_id"
  }
  oidc {
    issuer_uri = "https://token.actions.githubusercontent.com"
  }
}

resource "google_firebase_project" "udm" {
  provider = google-beta
  project  = local.project_id
  lifecycle {
    prevent_destroy = true
  }
}

resource "google_firebase_web_app" "udm" {
  provider     = google-beta
  project      = local.project_id
  display_name = "udm-dev"
  lifecycle {
    prevent_destroy = true
  }
}

resource "google_artifact_registry_repository" "bff" {
  location               = "us-central1"
  repository_id          = "udm-bff"
  description            = "Go BFF runtime images"
  format                 = "DOCKER"
  cleanup_policy_dry_run = false
  cleanup_policies {
    id     = "delete-old-images"
    action = "DELETE"
    condition {
      tag_state  = "ANY"
      older_than = "604800s"
    }
  }
  cleanup_policies {
    id     = "keep-three-recent-images"
    action = "KEEP"
    most_recent_versions {
      keep_count = 3
    }
  }
  lifecycle {
    prevent_destroy = true
  }
}

# Secret containers and access grants only; no secret data/versions enter state.
resource "google_secret_manager_secret" "bff" {
  for_each  = local.secret_names
  secret_id = each.key
  replication {
    auto {}
  }
  lifecycle {
    prevent_destroy = true
  }
}

resource "google_project_iam_member" "deployer" {
  for_each = toset(["roles/run.admin", "roles/serviceusage.serviceUsageConsumer"])
  project  = local.project_id
  role     = each.key
  member   = local.deployer
}

resource "google_storage_bucket_iam_member" "deployer" {
  for_each = toset(["roles/storage.objectCreator", "roles/storage.objectViewer"])
  bucket   = google_storage_bucket.snapshots.name
  role     = each.key
  member   = local.deployer
}

resource "google_artifact_registry_repository_iam_member" "deployer" {
  location   = "us-central1"
  repository = google_artifact_registry_repository.bff.repository_id
  role       = "roles/artifactregistry.writer"
  member     = local.deployer
}

resource "google_service_account_iam_member" "deployer_runtime" {
  service_account_id = google_service_account.bff["udm-bff-runtime"].name
  role               = "roles/iam.serviceAccountUser"
  member             = local.deployer
}

resource "google_service_account_iam_member" "github_deployer" {
  service_account_id = google_service_account.bff["udm-bff-deployer"].name
  role               = "roles/iam.workloadIdentityUser"
  member             = "principalSet://iam.googleapis.com/projects/842777373003/locations/global/workloadIdentityPools/udm-github/attribute.repository_id/1449648810"
}

resource "google_secret_manager_secret_iam_member" "runtime" {
  for_each  = local.secret_names
  secret_id = google_secret_manager_secret.bff[each.key].secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = local.runtime
}

resource "google_secret_manager_secret_iam_member" "deployer" {
  secret_id = google_secret_manager_secret.bff["udm-bff-shared-secret"].secret_id
  role      = "roles/secretmanager.secretVersionManager"
  member    = local.deployer
}
