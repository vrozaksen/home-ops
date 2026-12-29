# Map: repository -> { secret name -> Infisical value }.
#
# Add a new repo by inserting another key ("owner/name" for a repository
# outside var.forgejo_owner, e.g. an organisation); add a new secret to an existing
# repo by extending its inner map. `gitea_repository_action_secret` is
# created per (repo, name) pair via the flatten loop in `actions.tf`.
locals {
  repo_secrets = {
    # Everything else builds on Tekton (kubernetes/platform/ci-*). The HIL job of the firmware
    # still runs in Forgejo Actions, on the bench, and unlocks the ECUs with this key.
    "Omnichassis/firmware" = {
      OMNI_TESTER_MASTER_KEY = data.infisical_secrets.omnichassis_tester.secrets["OMNI_TESTER_MASTER_KEY"].value
    }
  }

  # Flatten {repo: {name: value}} -> [{repo, name, value, key}] for for_each.
  flat_secrets = flatten([
    for repo, secrets in local.repo_secrets : [
      for name, value in secrets : {
        key   = "${repo}/${name}"
        repo  = repo
        name  = name
        value = value
      }
    ]
  ])
}
