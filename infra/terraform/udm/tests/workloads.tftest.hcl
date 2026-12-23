mock_provider "google" {}
mock_provider "google-beta" {}

override_resource {
  target = google_storage_bucket.snapshots
}

override_resource {
  target = google_service_account.bff
  values = { name = "projects/udm-2319d/serviceAccounts/test@udm-2319d.iam.gserviceaccount.com" }
}

override_resource {
  target = google_iam_workload_identity_pool.github
}

override_resource {
  target = google_iam_workload_identity_pool_provider.github
}

override_resource {
  target = google_firebase_project.udm
}

override_resource {
  target = google_firebase_web_app.udm
}

override_resource {
  target = google_artifact_registry_repository.bff
}

override_resource {
  target = google_secret_manager_secret.bff
}

override_resource {
  target = google_project_iam_member.deployer
}

override_resource {
  target = google_storage_bucket_iam_member.deployer
}

override_resource {
  target = google_artifact_registry_repository_iam_member.deployer
}

override_resource {
  target = google_service_account_iam_member.deployer_runtime
}

override_resource {
  target = google_service_account_iam_member.github_deployer
}

override_resource {
  target = google_secret_manager_secret_iam_member.runtime
}

override_resource {
  target = google_secret_manager_secret_iam_member.deployer
}

run "separate_data_workloads" {
  command = plan
  assert {
    condition = alltrue([for binding in google_service_account_iam_member.data_workload :
      strcontains(binding.member, "/attribute.workload/") && !strcontains(binding.member, "/attribute.repository_id/")
    ])
    error_message = "Existing repository-wide WIF trust must not impersonate the new identities."
  }
  assert {
    condition     = google_storage_bucket_iam_member.web_packed.role == "roles/storage.objectViewer" && !strcontains(google_storage_bucket_iam_member.web_packed.condition[0].expression, "seeds/")
    error_message = "Web must read packed only."
  }
  assert {
    condition     = google_storage_bucket_iam_member.publisher_create.role == "roles/storage.objectCreator" && !strcontains(google_storage_bucket_iam_member.publisher_create.condition[0].expression, "datasets/")
    error_message = "Publisher must not delete objects or write inputs."
  }
  assert {
    condition     = strcontains(local.workload_conditions.web, "deploy.yml@") && strcontains(local.workload_conditions.web, "refs/tags/front/v") && strcontains(local.workload_conditions.talewiki, "assertion.job_workflow_ref") && strcontains(local.workload_conditions.talewiki, "talewiki-snapshot.yml@refs/heads/main")
    error_message = "Each identity must require its own release workflow."
  }
}
