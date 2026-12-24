output "access_key_id" {
  value = garage_key.access_key.access_key_id
}

output "access_key_secret" {
  value = garage_key.access_key.secret_access_key
}

output "bucket_id" {
  value = garage_bucket.bucket.id
}
