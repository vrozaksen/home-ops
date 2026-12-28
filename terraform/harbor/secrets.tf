resource "infisical_secret_folder" "robot" {
  for_each = toset(["containers", "home-ops", "cluster-puller", "vroxide"])

  environment_slug = "prod"
  folder_path      = "/kubernetes/harbor/robots"
  name             = each.key
  project_id       = var.infisical_workspace_id
}

resource "infisical_secret" "containers_ci_name" {
  name         = "HARBOR_ROBOT_NAME"
  value        = harbor_robot_account.containers_ci.full_name
  env_slug     = "prod"
  workspace_id = var.infisical_workspace_id
  folder_path  = "/kubernetes/harbor/robots/containers"

  depends_on = [infisical_secret_folder.robot]
}

resource "infisical_secret" "containers_ci_token" {
  name         = "HARBOR_ROBOT_TOKEN"
  value        = harbor_robot_account.containers_ci.secret
  env_slug     = "prod"
  workspace_id = var.infisical_workspace_id
  folder_path  = "/kubernetes/harbor/robots/containers"

  depends_on = [infisical_secret_folder.robot]
}

resource "infisical_secret" "homeops_ci_name" {
  name         = "HARBOR_ROBOT_NAME"
  value        = harbor_robot_account.homeops_ci.full_name
  env_slug     = "prod"
  workspace_id = var.infisical_workspace_id
  folder_path  = "/kubernetes/harbor/robots/home-ops"

  depends_on = [infisical_secret_folder.robot]
}

resource "infisical_secret" "homeops_ci_token" {
  name         = "HARBOR_ROBOT_TOKEN"
  value        = harbor_robot_account.homeops_ci.secret
  env_slug     = "prod"
  workspace_id = var.infisical_workspace_id
  folder_path  = "/kubernetes/harbor/robots/home-ops"

  depends_on = [infisical_secret_folder.robot]
}

resource "infisical_secret" "cluster_puller_name" {
  name         = "HARBOR_ROBOT_NAME"
  value        = harbor_robot_account.cluster_puller.full_name
  env_slug     = "prod"
  workspace_id = var.infisical_workspace_id
  folder_path  = "/kubernetes/harbor/robots/cluster-puller"

  depends_on = [infisical_secret_folder.robot]
}

resource "infisical_secret" "cluster_puller_token" {
  name         = "HARBOR_ROBOT_TOKEN"
  value        = harbor_robot_account.cluster_puller.secret
  env_slug     = "prod"
  workspace_id = var.infisical_workspace_id
  folder_path  = "/kubernetes/harbor/robots/cluster-puller"

  depends_on = [infisical_secret_folder.robot]
}

resource "infisical_secret" "vroxide_ci_name" {
  name         = "HARBOR_ROBOT_NAME"
  value        = harbor_robot_account.vroxide_ci.full_name
  env_slug     = "prod"
  workspace_id = var.infisical_workspace_id
  folder_path  = "/kubernetes/harbor/robots/vroxide"

  depends_on = [infisical_secret_folder.robot]
}

resource "infisical_secret" "vroxide_ci_token" {
  name         = "HARBOR_ROBOT_TOKEN"
  value        = harbor_robot_account.vroxide_ci.secret
  env_slug     = "prod"
  workspace_id = var.infisical_workspace_id
  folder_path  = "/kubernetes/harbor/robots/vroxide"

  depends_on = [infisical_secret_folder.robot]
}

# In the folder of Tekton, not in one of its own: Infisical allows 100 folders.
resource "infisical_secret" "vzkn_games_ci_name" {
  name         = "HARBOR_VZKN_GAMES_ROBOT_NAME"
  value        = harbor_robot_account.vzkn_games_ci.full_name
  env_slug     = "prod"
  workspace_id = var.infisical_workspace_id
  folder_path  = "/kubernetes/development/tekton"
}

resource "infisical_secret" "vzkn_games_ci_token" {
  name         = "HARBOR_VZKN_GAMES_ROBOT_TOKEN"
  value        = harbor_robot_account.vzkn_games_ci.secret
  env_slug     = "prod"
  workspace_id = var.infisical_workspace_id
  folder_path  = "/kubernetes/development/tekton"
}
