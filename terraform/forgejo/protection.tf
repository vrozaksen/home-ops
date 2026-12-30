# ─── Branch protection ──
# Existing rules are imported once; settings that are not listed here would fall back to
# the defaults, so look at the plan before a merge.
import {
  id = "vrozaksen/vroxide/main"
  to = forgejo_branch_protection.vroxide
}

resource "forgejo_branch_protection" "vroxide" {
  repository_id             = local.tekton_repos["vrozaksen/vroxide"]
  branch_name               = "main"
  enable_status_check       = true
  status_check_contexts     = ["Tekton CI / ci"]
  block_on_outdated_branch  = true
  block_on_rejected_reviews = true
  dismiss_stale_approvals   = true
  require_signed_commits    = true
}

locals {
  # The check is the pipeline that runs on every pull request. Pipelines that start only for some
  # paths (images, esp, dk2-panel) must not be listed: a check that never reports blocks the merge.
  omnichassis_protected = {
    for repo in ["engineering", "firmware", "fleet", "infra", "os"] :
    repo => local.tekton_repos["Omnichassis/${repo}"]
  }
}

# engineering has no rule yet, so there is nothing to import.
import {
  for_each = toset(["firmware", "fleet", "infra", "os"])
  id       = "Omnichassis/${each.value}/main"
  to       = forgejo_branch_protection.omnichassis[each.value]
}

resource "forgejo_branch_protection" "omnichassis" {
  for_each                 = local.omnichassis_protected
  repository_id            = each.value
  branch_name              = "main"
  enable_push              = true
  enable_push_whitelist    = true
  push_whitelist_usernames = ["vrozaksen"]
  enable_merge_whitelist   = true
  merge_whitelist_usernames = [
    "vrozaksen",
    "vzkn-agents",
  ]
  enable_status_check   = true
  status_check_contexts = ["Tekton CI / ci"]
}
