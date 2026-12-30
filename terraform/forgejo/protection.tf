# ─── Branch protection ──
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

moved {
  from = forgejo_branch_protection.omnichassis
  to   = forgejo_branch_protection.main
}

resource "forgejo_branch_protection" "main" {
  for_each                  = { for name, repo in local.repositories : basename(name) => merge(repo, { name = name }) if can(repo.check) }
  repository_id             = local.repository_ids[each.value.name]
  branch_name               = "main"
  enable_push               = true
  enable_push_whitelist     = true
  push_whitelist_usernames  = each.value.push
  enable_merge_whitelist    = true
  merge_whitelist_usernames = concat(each.value.push, can(each.value.agents) ? ["vzkn-agents"] : [])
  enable_status_check       = true
  status_check_contexts     = ["Tekton CI / ${each.value.check}"]
}
