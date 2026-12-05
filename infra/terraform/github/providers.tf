# El token NO se declara aquí: el provider lee la variable de entorno GITHUB_TOKEN.
provider "github" {
  owner = var.propietario
}
