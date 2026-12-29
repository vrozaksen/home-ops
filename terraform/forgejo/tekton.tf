# ─── Tekton (Pipelines as Code) ──
# The bot `tekton`, its token and the webhook secret are created once by hand:
# Forgejo does not let a token create tokens. The token needs write:repository,
# write:issue and read:organization. Also by hand: the team `ci` of Omnichassis,
# because the token of this module may not write to organizations.
data "infisical_secrets" "tekton" {
  env_slug     = "prod"
  workspace_id = var.infisical_workspace_id
  folder_path  = "/kubernetes/development/tekton"
  # used here: WEBHOOK_SECRET; the other keys are for the cluster
}

locals {
  # Repository -> Forgejo repository id. The Repository CR lives in kubernetes/platform/ci-*.
  tekton_repos = {
    "Omnichassis/engineering"      = 283
    "Omnichassis/firmware"         = 243
    "Omnichassis/fleet"            = 248
    "Omnichassis/infra"            = 244
    "Omnichassis/os"               = 249
    "vrozaksen/agent-skills"       = 250
    "vrozaksen/containers"         = 175
    "vrozaksen/mikrotik-terraform" = 174
    "vrozaksen/nix-config"         = 104
    "vrozaksen/qidi-q2"            = 284
    "vrozaksen/renovate-config"    = 172
    "vrozaksen/vroxide"            = 139
  }
}

# Write access, because commit statuses need it.
resource "forgejo_collaborator" "tekton" {
  for_each      = local.tekton_repos
  repository_id = each.value
  user          = "tekton"
  permission    = "write"
}

resource "forgejo_repository_webhook" "tekton" {
  for_each      = local.tekton_repos
  repository_id = each.value
  type          = "forgejo"
  active        = true
  # The whole pull_request family, for the reason given in multica.tf.
  events = [
    "push",
    "pull_request",
    "pull_request_assign",
    "pull_request_comment",
    "pull_request_label",
    "pull_request_milestone",
    "pull_request_review_approved",
    "pull_request_review_comment",
    "pull_request_review_rejected",
    "pull_request_review_request",
    "pull_request_sync",
  ]
  config = {
    content_type = "json"
    url          = "http://pipelines-as-code-controller.tekton-pipelines.svc.cluster.local:8080"
    secret       = data.infisical_secrets.tekton.secrets["WEBHOOK_SECRET"].value
  }
}
