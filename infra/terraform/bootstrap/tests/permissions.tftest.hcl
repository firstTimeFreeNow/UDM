mock_provider "google" {}

run "permissions_and_trust_boundaries" {
  command = plan

  assert {
    condition = alltrue([
      for permission in google_project_iam_custom_role.terraform["plan"].permissions :
      endswith(permission, ".get") || endswith(permission, ".getIamPolicy") || permission == "serviceusage.services.use" || permission == "iam.workloadIdentityPools.getAttestationRules"
    ])
    error_message = "The planner must have only infrastructure metadata read permissions."
  }
  assert {
    condition     = google_storage_bucket_iam_member.state["plan"].role == "roles/storage.objectViewer"
    error_message = "The planner must not write state or locks."
  }
  assert {
    condition     = google_storage_bucket_iam_member.state["apply"].role == "roles/storage.objectAdmin"
    error_message = "The applier must be able to lock and persist state."
  }
  assert {
    condition     = strcontains(google_service_account_iam_member.terraform_wif["apply"].member, "/attribute.workload/terraform-apply")
    error_message = "The generic repository WIF binding must not grant apply impersonation."
  }
  assert {
    condition     = strcontains(google_iam_workload_identity_pool_provider.terraform["plan"].attribute_condition, "terraform-plan-execute.yml@refs/heads/main")
    error_message = "Planner credentials must require the trusted reusable workflow."
  }
  assert {
    condition = alltrue([
      strcontains(google_iam_workload_identity_pool_provider.terraform["apply"].attribute_condition, "assertion.event_name == 'push'"),
      strcontains(google_iam_workload_identity_pool_provider.terraform["apply"].attribute_condition, "assertion.ref == 'refs/heads/main'"),
      strcontains(google_iam_workload_identity_pool_provider.terraform["apply"].attribute_condition, "terraform-apply.yml@refs/heads/main"),
    ])
    error_message = "Apply credentials must be restricted to main push in the apply workflow."
  }
}
