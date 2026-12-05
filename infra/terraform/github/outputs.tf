output "ruleset_id" {
  description = "ID numérico del ruleset en GitHub (sirve para `terraform import` y para `gh api`)."
  value       = github_repository_ruleset.main.ruleset_id
}

output "ruleset_nodo" {
  description = "Node ID GraphQL del ruleset."
  value       = github_repository_ruleset.main.node_id
}

output "checks_exigidos" {
  description = "Checks que bloquean el merge a main."
  value       = sort(tolist(var.checks_requeridos))
}

output "url_reglas" {
  description = "Pantalla de GitHub donde ver el ruleset aplicado."
  value       = "https://github.com/${var.propietario}/${var.repositorio}/rules"
}
