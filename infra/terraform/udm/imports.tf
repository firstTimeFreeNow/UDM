# Import blocks remain idempotent after adoption. Review an import-only plan
# before the first apply; ordinary automatic applies require initialized state.
import {
  to = google_storage_bucket.snapshots
  id = "udm-2319d/udm-talewiki-snapshots"
}
import {
  for_each = toset(["udm-bff-deployer", "udm-bff-runtime"])
  to       = google_service_account.bff[each.key]
  id       = "projects/udm-2319d/serviceAccounts/${each.key}@udm-2319d.iam.gserviceaccount.com"
}
import {
  to = google_iam_workload_identity_pool.github
  id = "projects/udm-2319d/locations/global/workloadIdentityPools/udm-github"
}
import {
  to = google_iam_workload_identity_pool_provider.github
  id = "projects/udm-2319d/locations/global/workloadIdentityPools/udm-github/providers/github"
}
import {
  to = google_firebase_project.udm
  id = "projects/udm-2319d"
}
import {
  to = google_firebase_web_app.udm
  id = "projects/udm-2319d/webApps/1:842777373003:web:1242d28a8c22233191a0ce"
}
import {
  to = google_artifact_registry_repository.bff
  id = "projects/udm-2319d/locations/us-central1/repositories/udm-bff"
}
import {
  for_each = local.secret_names
  to       = google_secret_manager_secret.bff[each.key]
  id       = "projects/udm-2319d/secrets/${each.key}"
}
import {
  for_each = toset(["roles/run.admin", "roles/serviceusage.serviceUsageConsumer"])
  to       = google_project_iam_member.deployer[each.key]
  id       = "udm-2319d ${each.key} ${local.deployer}"
}
import {
  for_each = toset(["roles/storage.objectCreator", "roles/storage.objectViewer"])
  to       = google_storage_bucket_iam_member.deployer[each.key]
  id       = "b/udm-talewiki-snapshots ${each.key} ${local.deployer}"
}
import {
  to = google_artifact_registry_repository_iam_member.deployer
  id = "projects/udm-2319d/locations/us-central1/repositories/udm-bff roles/artifactregistry.writer ${local.deployer}"
}
import {
  to = google_service_account_iam_member.deployer_runtime
  id = "projects/udm-2319d/serviceAccounts/udm-bff-runtime@udm-2319d.iam.gserviceaccount.com roles/iam.serviceAccountUser ${local.deployer}"
}
import {
  to = google_service_account_iam_member.github_deployer
  id = "projects/udm-2319d/serviceAccounts/udm-bff-deployer@udm-2319d.iam.gserviceaccount.com roles/iam.workloadIdentityUser principalSet://iam.googleapis.com/projects/842777373003/locations/global/workloadIdentityPools/udm-github/attribute.repository_id/1449648810"
}
import {
  for_each = local.secret_names
  to       = google_secret_manager_secret_iam_member.runtime[each.key]
  id       = "projects/udm-2319d/secrets/${each.key} roles/secretmanager.secretAccessor ${local.runtime}"
}
import {
  to = google_secret_manager_secret_iam_member.deployer
  id = "projects/udm-2319d/secrets/udm-bff-shared-secret roles/secretmanager.secretVersionManager ${local.deployer}"
}
