# Read-only key on the cnpg bucket for the monthly Ember Dominion restore test
# (kubernetes/apps/games/ember-dominion-restore-test). Read only, so the test
# cluster can never write into the production backup path.
resource "garage_key" "cnpg_restore_test" {
  name = "cnpg-restore-test-key"
}

resource "garage_bucket_key" "cnpg_restore_test" {
  access_key_id = garage_key.cnpg_restore_test.id
  bucket_id     = module.buckets["cnpg"].bucket_id
  owner         = false
  read          = true
  write         = false
}

resource "infisical_secret" "cnpg_restore_test_access_key_id" {
  name         = "CNPG_RESTORE_TEST_ACCESS_KEY_ID"
  value        = garage_key.cnpg_restore_test.access_key_id
  env_slug     = "prod"
  workspace_id = "da94b011-9a7d-408b-92d9-55be47efe750"
  folder_path  = "/terraform/garage/buckets"
}

resource "infisical_secret" "cnpg_restore_test_secret_access_key" {
  name         = "CNPG_RESTORE_TEST_SECRET_ACCESS_KEY"
  value        = garage_key.cnpg_restore_test.secret_access_key
  env_slug     = "prod"
  workspace_id = "da94b011-9a7d-408b-92d9-55be47efe750"
  folder_path  = "/terraform/garage/buckets"
}
