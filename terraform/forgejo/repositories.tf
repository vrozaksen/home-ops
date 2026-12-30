# ─── The one list of Forgejo repositories ──
# A new repository gets one line here, and one in kubernetes/ci/ci-catalog/repositories/app/resourceset.yaml
# when it has a .tekton/.
#
# ci:      builds on Tekton: access for the bot `tekton` and the webhook (tekton.tf)
# multica: Multica workspace that shows its pull requests (multica.tf)
# agents:  permission of the bot vzkn-agents; without it agents are read-only (multica.tf)
# check:   pipeline that must pass before a merge into main (protection.tf). Only one that runs on
#          every pull request: a check that never reports blocks the merge.
# push:    who may push to main without a pull request. Renovate merges by a push.
locals {
  repositories = {
    "Omnichassis/engineering"      = { ci = true, multica = "omc", agents = "write", check = "ci", push = ["vrozaksen"] }
    "Omnichassis/firmware"         = { ci = true, multica = "omc", agents = "write", check = "ci", push = ["vrozaksen"] }
    "Omnichassis/fleet"            = { ci = true, multica = "omc", agents = "write", check = "ci", push = ["vrozaksen"] }
    "Omnichassis/hardware"         = { multica = "omc", agents = "write" }
    "Omnichassis/infra"            = { ci = true, multica = "omc", agents = "write", check = "ci", push = ["vrozaksen"] }
    "Omnichassis/mech"             = { multica = "omc", agents = "write" }
    "Omnichassis/os"               = { ci = true, multica = "omc", agents = "write", check = "ci", push = ["vrozaksen"] }
    "vrozaksen/agent-skills"       = { ci = true, multica = "vzkn", check = "lint", push = ["vrozaksen"] }
    "vrozaksen/containers"         = { ci = true, multica = "vzkn", agents = "write" }
    "vrozaksen/mikrotik-terraform" = { ci = true, multica = "vzkn", check = "lint", push = ["renovate-bot", "vrozaksen"] }
    "vrozaksen/nix-config"         = { ci = true, multica = "vzkn", check = "lint", push = ["renovate-bot", "vrozaksen"] }
    "vrozaksen/qidi-q2"            = { ci = true }
    "vrozaksen/renovate-config"    = { ci = true }
    "vrozaksen/vroxide"            = { ci = true } # its stricter rule is in protection.tf
  }

  repository_ids = { for name, repo in data.forgejo_repository.managed : name => repo.id }
}

data "forgejo_repository" "managed" {
  for_each = local.repositories
  owner    = split("/", each.key)[0]
  name     = split("/", each.key)[1]
}
