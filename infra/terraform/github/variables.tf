variable "propietario" {
  description = "Cuenta u organización dueña del repositorio."
  type        = string
  default     = "NicolasAndresCL"

  validation {
    condition     = can(regex("^[A-Za-z0-9-]+$", var.propietario))
    error_message = "propietario solo admite letras, números y guiones."
  }
}

variable "repositorio" {
  description = "Nombre del repositorio cuya rama principal se protege."
  type        = string
  default     = "ApplyOps"

  validation {
    condition     = can(regex("^[A-Za-z0-9._-]+$", var.repositorio))
    error_message = "repositorio solo admite letras, números, punto, guion y guion bajo."
  }
}

variable "checks_requeridos" {
  description = <<-EOT
    Nombres EXACTOS de los jobs de .github/workflows/ci.yml que deben pasar antes
    de mergear. Un nombre mal escrito deja el PR esperando para siempre.
  EOT
  type        = set(string)
  default = [
    "Lint, formato y tipos",
    "Tests contra PostgreSQL",
    "Imagen Docker construye y arranca",
    "Infraestructura como código",
  ]

  validation {
    condition     = length(var.checks_requeridos) > 0
    error_message = "Debe haber al menos un check requerido."
  }
}

variable "id_app_checks" {
  description = <<-EOT
    ID de la GitHub App que debe emitir los checks (15368 = GitHub Actions). Evita
    que otra app publique un check homónimo y destrabe el merge. null = cualquiera.
  EOT
  type        = number
  default     = 15368
}

variable "rama_al_dia" {
  description = <<-EOT
    true = el PR debe estar actualizado con main antes de mergear (strict).
    Más seguro, pero con varios PRs abiertos (p. ej. Dependabot) obliga a
    actualizar cada uno tras mergear el anterior.
  EOT
  type        = bool
  default     = false
}

variable "admin_puede_saltar_por_pr" {
  description = <<-EOT
    true = el rol admin del repo puede mergear un PR saltándose las reglas (solo
    vía PR, nunca con push directo). Es la salida de emergencia del dueño.
  EOT
  type        = bool
  default     = true
}

variable "modo_aplicacion" {
  description = "active = reglas vigentes; evaluate = solo registra (necesita plan Enterprise); disabled = apagado."
  type        = string
  default     = "active"

  validation {
    condition     = contains(["active", "evaluate", "disabled"], var.modo_aplicacion)
    error_message = "modo_aplicacion debe ser active, evaluate o disabled."
  }
}
