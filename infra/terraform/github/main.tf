# Protección de la rama por defecto (main) mediante un ruleset de repositorio.
# Alcance deliberado: SOLO este ruleset. El repo (`github_repository`) no se gestiona.
resource "github_repository_ruleset" "main" {
  name        = "proteger-main"
  repository  = var.repositorio
  target      = "branch"
  enforcement = var.modo_aplicacion

  conditions {
    ref_name {
      include = ["~DEFAULT_BRANCH"]
      exclude = []
    }
  }

  # Salida de emergencia: el admin salta las reglas, pero solo a través de un PR.
  dynamic "bypass_actors" {
    for_each = var.admin_puede_saltar_por_pr ? [1] : []
    content {
      actor_id    = 5 # rol base `admin` del repositorio
      actor_type  = "RepositoryRole"
      bypass_mode = "pull_request"
    }
  }

  rules {
    deletion                = true # no se puede borrar main
    non_fast_forward        = true # no se admite force-push
    required_linear_history = true # historia lineal (squash)

    pull_request {
      required_approving_review_count   = 0 # dev solo: GitHub no deja aprobar el PR propio
      allowed_merge_methods             = ["squash"]
      dismiss_stale_reviews_on_push     = false
      require_code_owner_review         = false
      require_last_push_approval        = false
      required_review_thread_resolution = false
    }

    required_status_checks {
      strict_required_status_checks_policy = var.rama_al_dia

      dynamic "required_check" {
        for_each = var.checks_requeridos
        content {
          context        = required_check.value
          integration_id = var.id_app_checks
        }
      }
    }
  }
}
