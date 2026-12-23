locals {
  project_id = "udm-2319d"
  pool_id    = "projects/842777373003/locations/global/workloadIdentityPools/udm-github"
  readers = [
    "artifactregistry.repositories.get", "artifactregistry.repositories.getIamPolicy",
    "firebase.projects.get", "firebase.clients.get",
    "iam.roles.get", "iam.serviceAccounts.get", "iam.serviceAccounts.getIamPolicy",
    "iam.workloadIdentityPools.get", "iam.workloadIdentityPoolProviders.get",
    "iam.workloadIdentityPools.getAttestationRules",
    "resourcemanager.projects.get", "resourcemanager.projects.getIamPolicy",
    "secretmanager.secrets.get", "secretmanager.secrets.getIamPolicy",
    "storage.buckets.get", "storage.buckets.getIamPolicy",
    "serviceusage.services.use", # Quota attribution for Firebase reads.
  ]
  managers = [
    "artifactregistry.repositories.create", "artifactregistry.repositories.update",
    "artifactregistry.repositories.delete", "artifactregistry.repositories.setIamPolicy",
    "firebase.projects.update", "firebase.clients.create", "firebase.clients.update", "firebase.clients.delete",
    "iam.roles.create", "iam.roles.update", "iam.roles.delete", "iam.roles.undelete",
    "iam.serviceAccounts.create", "iam.serviceAccounts.update", "iam.serviceAccounts.delete",
    "iam.serviceAccounts.undelete", "iam.serviceAccounts.setIamPolicy",
    "iam.workloadIdentityPools.create", "iam.workloadIdentityPools.update",
    "iam.workloadIdentityPools.delete", "iam.workloadIdentityPools.undelete",
    "iam.workloadIdentityPoolProviders.create", "iam.workloadIdentityPoolProviders.update",
    "iam.workloadIdentityPoolProviders.delete", "iam.workloadIdentityPoolProviders.undelete",
    "resourcemanager.projects.setIamPolicy",
    "secretmanager.secrets.create", "secretmanager.secrets.update",
    "secretmanager.secrets.delete", "secretmanager.secrets.setIamPolicy",
    "storage.buckets.create", "storage.buckets.update", "storage.buckets.setIamPolicy",
  ]
}

resource "google_storage_bucket" "state" {
  name                        = "udm-2319d-terraform-state"
  location                    = "US-CENTRAL1"
  storage_class               = "STANDARD"
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  force_destroy               = false
  versioning {
    enabled = true
  }
  soft_delete_policy {
    retention_duration_seconds = 604800
  }
  lifecycle_rule {
    action {
      type = "Delete"
    }
    condition {
      with_state         = "ARCHIVED"
      num_newer_versions = 8 # Live version plus seven noncurrent versions.
    }
  }
  lifecycle {
    prevent_destroy = true
  }
}

resource "google_service_account" "terraform" {
  for_each     = toset(["plan", "apply"])
  account_id   = each.key == "plan" ? "udm-terraform-planner" : "udm-terraform-applier"
  display_name = "UDM Terraform ${each.key}"
  lifecycle {
    prevent_destroy = true
  }
}

resource "google_project_iam_custom_role" "terraform" {
  for_each    = toset(["plan", "apply"])
  role_id     = each.key == "plan" ? "udmTerraformPlan" : "udmTerraformApply"
  title       = "UDM Terraform ${each.key}"
  description = "Terraform-managed infrastructure ${each.key}; no Secret version access"
  permissions = each.key == "plan" ? local.readers : concat(local.readers, local.managers)
}

resource "google_project_iam_member" "terraform" {
  for_each = google_service_account.terraform
  project  = local.project_id
  role     = google_project_iam_custom_role.terraform[each.key].name
  member   = each.value.member
}

resource "google_storage_bucket_iam_member" "state" {
  for_each = google_service_account.terraform
  bucket   = google_storage_bucket.state.name
  role     = each.key == "plan" ? "roles/storage.objectViewer" : "roles/storage.objectAdmin"
  member   = each.value.member
}

resource "google_iam_workload_identity_pool_provider" "terraform" {
  for_each                           = toset(["plan", "apply"])
  workload_identity_pool_id          = "udm-github"
  workload_identity_pool_provider_id = "github-terraform-${each.key}"
  attribute_mapping = {
    "google.subject"          = "assertion.sub"
    "attribute.repository_id" = "assertion.repository_id"
    # A distinct workload value prevents the existing general-purpose WIF
    # provider from impersonating either Terraform service account.
    "attribute.workload" = "'terraform-${each.key}'"
  }
  attribute_condition = each.key == "plan" ? join(" && ", [
    "assertion.repository_id == '1449648810'",
    "assertion.event_name == 'pull_request'",
    "'job_workflow_ref' in assertion",
    "assertion.job_workflow_ref == 'firstTimeFreeNow/UDM/.github/workflows/terraform-plan-execute.yml@refs/heads/main'",
    "assertion.workflow_ref.startsWith('firstTimeFreeNow/UDM/.github/workflows/terraform-plan.yml@refs/pull/')",
    ]) : join(" && ", [
    "assertion.repository_id == '1449648810'",
    "assertion.event_name == 'push'",
    "assertion.ref == 'refs/heads/main'",
    "assertion.workflow_ref == 'firstTimeFreeNow/UDM/.github/workflows/terraform-apply.yml@refs/heads/main'",
  ])
  oidc {
    issuer_uri = "https://token.actions.githubusercontent.com"
  }
}

resource "google_service_account_iam_member" "terraform_wif" {
  for_each           = google_service_account.terraform
  service_account_id = each.value.name
  role               = "roles/iam.workloadIdentityUser"
  member             = "principalSet://iam.googleapis.com/${local.pool_id}/attribute.workload/terraform-${each.key}"
}

output "github_variables" {
  value = {
    GCP_TERRAFORM_PLAN_SERVICE_ACCOUNT             = google_service_account.terraform["plan"].email
    GCP_TERRAFORM_PLAN_WORKLOAD_IDENTITY_PROVIDER  = google_iam_workload_identity_pool_provider.terraform["plan"].name
    GCP_TERRAFORM_APPLY_SERVICE_ACCOUNT            = google_service_account.terraform["apply"].email
    GCP_TERRAFORM_APPLY_WORKLOAD_IDENTITY_PROVIDER = google_iam_workload_identity_pool_provider.terraform["apply"].name
  }
}
