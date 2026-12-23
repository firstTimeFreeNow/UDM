locals {
  object_root = "projects/_/buckets/${google_storage_bucket.snapshots.name}/objects/"
  workload_conditions = {
    web = join(" && ", [
      "assertion.repository_id == '1449648810'",
      "assertion.ref.startsWith('refs/tags/front/v')",
      "assertion.event_name in ['release', 'workflow_dispatch']",
      "assertion.workflow_ref == 'firstTimeFreeNow/UDM/.github/workflows/deploy.yml@' + assertion.ref",
    ])
    talewiki = join(" && ", [
      "assertion.repository_id == '1449648810'",
      "assertion.ref == 'refs/heads/main'",
      "assertion.event_name == 'workflow_dispatch'",
      "assertion.workflow_ref == 'firstTimeFreeNow/UDM/.github/workflows/talewiki-snapshot.yml@refs/heads/main'",
      "assertion.job_workflow_ref == 'firstTimeFreeNow/UDM/.github/workflows/talewiki-ingest.yml@refs/heads/main'",
    ])
  }
  workload_accounts = {
    web      = "udm-web-data-reader"
    talewiki = "udm-talewiki-publisher"
  }
}

resource "google_service_account" "data_workload" {
  for_each     = local.workload_accounts
  account_id   = each.value
  display_name = each.value
  lifecycle {
    prevent_destroy = true
  }
}

resource "google_iam_workload_identity_pool_provider" "data_workload" {
  for_each                           = local.workload_accounts
  workload_identity_pool_id          = google_iam_workload_identity_pool.github.workload_identity_pool_id
  workload_identity_pool_provider_id = "github-${each.key}"
  attribute_condition                = local.workload_conditions[each.key]
  attribute_mapping = {
    "google.subject"     = "assertion.sub"
    "attribute.workload" = "'${each.value}'"
  }
  oidc {
    issuer_uri = "https://token.actions.githubusercontent.com"
  }
}

resource "google_service_account_iam_member" "data_workload" {
  for_each           = local.workload_accounts
  service_account_id = google_service_account.data_workload[each.key].name
  role               = "roles/iam.workloadIdentityUser"
  member             = "principalSet://iam.googleapis.com/projects/${local.project_number}/locations/global/workloadIdentityPools/udm-github/attribute.workload/${each.value}"
}

resource "google_storage_bucket_iam_member" "web_packed" {
  bucket = google_storage_bucket.snapshots.name
  role   = "roles/storage.objectViewer"
  member = "serviceAccount:${google_service_account.data_workload["web"].email}"
  condition {
    title       = "web-packed-only"
    description = "Known packed object reads; no bucket listing or input data"
    expression  = "resource.name.startsWith('${local.object_root}packed/') || (resource.name.startsWith('${local.object_root}snapshots/') && resource.name.extract('/objects/snapshots/{remainder}').extract('/{file}') == 'packed.tar.gz')"
  }
}

resource "google_storage_bucket_iam_member" "publisher_read" {
  bucket = google_storage_bucket.snapshots.name
  role   = "roles/storage.objectViewer"
  member = "serviceAccount:${google_service_account.data_workload["talewiki"].email}"
  condition {
    title       = "talewiki-inputs-and-releases"
    description = "Read fixed input and release keys; no bucket listing"
    expression = join(" || ", [for prefix in ["crawl/", "seeds/", "datasets/", "snapshots/", "packed/"] :
      "resource.name.startsWith('${local.object_root}${prefix}')"
    ])
  }
}

resource "google_storage_bucket_iam_member" "publisher_create" {
  bucket = google_storage_bucket.snapshots.name
  role   = "roles/storage.objectCreator"
  member = "serviceAccount:${google_service_account.data_workload["talewiki"].email}"
  condition {
    title       = "talewiki-new-releases-only"
    description = "Create immutable outputs; no delete or input writes"
    expression  = "resource.name.startsWith('${local.object_root}snapshots/') || resource.name.startsWith('${local.object_root}packed/')"
  }
}

output "data_workload_github_variables" {
  value = {
    GCP_WEB_WORKLOAD_IDENTITY_PROVIDER      = google_iam_workload_identity_pool_provider.data_workload["web"].name
    GCP_WEB_DATA_SERVICE_ACCOUNT            = google_service_account.data_workload["web"].email
    GCP_TALEWIKI_WORKLOAD_IDENTITY_PROVIDER = google_iam_workload_identity_pool_provider.data_workload["talewiki"].name
    GCP_TALEWIKI_PUBLISH_SERVICE_ACCOUNT    = google_service_account.data_workload["talewiki"].email
  }
}
