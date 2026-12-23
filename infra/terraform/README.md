# UDM infrastructure

Terraform 1.17.3 and Google / Google Beta provider 8.12.0 are pinned. Provider
lock files are committed; state, binary plans and provider caches are ignored.

| Root | Responsibility |
| --- | --- |
| `bootstrap` | Private state bucket, Terraform identities, custom roles and WIF |
| `udm` | Adoption of existing GCS, BFF IAM, Firebase, Artifact Registry and Secret containers |

The initial `udm` configuration preserves existing settings and IAM grants.
Dedicated web and TaleWiki identities restrict object access and release workflow
trust. The BFF deployer has no snapshot bucket grants; application storage access uses
only the dedicated workload identities. Cloud Run releases remain managed by the existing
deployment workflow. Firebase Auth users, sign-in methods, Secret payloads,
snapshot data and FCM keys are not Terraform resources in this configuration.

## Pull requests

Changes under this directory, `tools/terraform`, `tests/terraform`, or the
Terraform workflows trigger format, validation and local tests. Same-repository
PRs also run a speculative plan for both roots. Forks receive no GCP credentials.

The credential-bearing job comes from `terraform-plan-execute.yml` on trusted
`main`; WIF checks its `job_workflow_ref`. Editing the PR's workflow cannot remove
the trusted job's fork guard. Terraform from a same-repository PR is executable
code: repository write access must remain limited to trusted maintainers.

The planner reads infrastructure metadata and the dedicated state bucket. It
cannot update infrastructure or state, create locks, access Secret versions,
read snapshot inputs, or apply. Plans use `-lock=false` and are advisory.

Open the PR's **Checks → Read-only Terraform plan → Summary** to see the human
plan, with Terraform-sensitive values masked. No state, binary plan, or plan JSON
is uploaded as an artifact or posted in a PR comment.

## Merged changes

A matching push to `main` triggers `terraform-apply.yml`. Before GCP authentication,
the job verifies that the commit belongs to a merged PR targeting this repository's
main branch. It checks out that exact commit and processes bootstrap, then udm.
For each root it refreshes and creates a new saved plan, then applies exactly that
plan. No-change plans skip apply; failed plans stop the job.

Apply uses a separate identity with permissions for the managed resource types,
including IAM changes, and state object writes. This is a privileged identity;
it is restricted to the main push apply workflow. Applies are serialized, use
state locking with a five-minute timeout, and are not cancelled by later pushes.
Terraform rejects a saved plan if state changed before apply. Credentials use
WIF, without service account keys.

## Initial adoption

Automatic workflows require an existing backend, initialized states, WIF grants,
and the four Variables below. They cannot create their own initial credentials.
The trusted reusable plan workflow must also be present on main before PRs can
call it; establish that workflow in the initial setup PR before normal plan PRs.
Initial setup is a separate, reviewed administrator operation.

1. Prepare a fresh local-state copy, without modifying the versioned backend:

   ```sh
   python3 tools/terraform/prepare_bootstrap.py /tmp/udm-bootstrap-initial
   terraform -chdir=/tmp/udm-bootstrap-initial init -input=false
   terraform -chdir=/tmp/udm-bootstrap-initial plan -out=bootstrap.tfplan
   ```

   Use existing administrator authentication. Review the new bucket, identities,
   custom permissions and trust conditions before applying. No bootstrap apply
   is implied by preparing the copy or running plan. The local directory contains
   sensitive state/plan material and must remain outside Git.
2. After the initial saved plan is approved and applied, replace the temporary
   `versions.tf` with `bootstrap/versions.tf`, then run `terraform init
   -migrate-state` in that temporary directory to migrate its state to
   `terraform/bootstrap`. Preserve the local backup until migration is verified.
3. Initialize `udm`, review the import plan, and require **imports only, zero
   resource additions, updates, replacements or deletions**. Apply that reviewed
   import plan, then require an ordinary no-change plan.
4. Set Repository Variables at **firstTimeFreeNow/UDM → Settings → Secrets and
   variables → Actions → Variables**, using bootstrap's `github_variables` output:

   | Variable | Value |
   | --- | --- |
   | `GCP_TERRAFORM_PLAN_SERVICE_ACCOUNT` | `udm-terraform-planner@udm-2319d.iam.gserviceaccount.com` |
   | `GCP_TERRAFORM_PLAN_WORKLOAD_IDENTITY_PROVIDER` | `projects/842777373003/locations/global/workloadIdentityPools/udm-github/providers/github-terraform-plan` |
   | `GCP_TERRAFORM_APPLY_SERVICE_ACCOUNT` | `udm-terraform-applier@udm-2319d.iam.gserviceaccount.com` |
   | `GCP_TERRAFORM_APPLY_WORKLOAD_IDENTITY_PROVIDER` | `projects/842777373003/locations/global/workloadIdentityPools/udm-github/providers/github-terraform-apply` |

   These are new, nonsecret values. Existing BFF and Firebase Variables remain
   unchanged; no new GitHub Secret is required.
5. Verify a same-repository PR plan, a fork's credential-free validation, and a
   merged no-change apply run before relying on this pipeline.

The state bucket uses Standard/us-central1, enforced public access prevention,
uniform bucket IAM, versioning and seven-day soft delete. Its lifecycle keeps
seven noncurrent versions plus the live version; lifecycle processing is
asynchronous and soft-deleted versions remain billed until expiry. State has its
own retention policy and is excluded from TaleWiki's two-generation cleanup.

## Local checks

```sh
terraform fmt -check -recursive infra/terraform
python3 tools/terraform/ci.py validate bootstrap
python3 tools/terraform/ci.py validate udm
terraform -chdir=infra/terraform/bootstrap test -no-color
python3 -m unittest discover -s tests/terraform -v
```

Validation uses `init -backend=false`; mock Terraform tests do not contact GCP.
