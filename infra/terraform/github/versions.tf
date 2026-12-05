# Versiones fijadas: el `apply` de mañana tiene que ser el de hoy.
# El .terraform.lock.hcl (versionado) fija además el hash exacto del provider.
terraform {
  required_version = "~> 1.14"

  required_providers {
    github = {
      source  = "integrations/github"
      version = "~> 6.13"
    }
  }

  # Sin bloque `backend`: estado LOCAL (excepción documentada en el README).
  # Repo personal sin nube; el estado de este módulo no contiene secretos
  # (el token entra por GITHUB_TOKEN y nunca se guarda) y es reconstruible
  # con `terraform import`.
}
