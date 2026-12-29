# ─── Branch protection ──
# Existing rules are imported once; settings that are not listed here would fall back to
# the defaults, so look at the plan before a merge.
import {
  id = "vrozaksen/vroxide/main"
  to = forgejo_branch_protection.vroxide
}

resource "forgejo_branch_protection" "vroxide" {
  repository_id         = local.tekton_repos["vrozaksen/vroxide"]
  branch_name           = "main"
  enable_status_check   = true
  status_check_contexts = ["Tekton CI / ci"]
}
