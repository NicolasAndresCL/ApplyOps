// Pipeline Jenkins de ApplyOps: equivalente al CI de GitHub Actions (.github/workflows/ci.yml).
// Misma cascada rápido -> lento; cada etapa corre en un contenedor EFÍMERO, así que el build de hoy
// ve el mismo entorno limpio que el de mañana. No se necesita ninguna credencial: la contraseña de
// PostgreSQL de las etapas es desechable y vive y muere con el build. Si algún día hace falta una
// de verdad, va en el credential store de Jenkins (withCredentials), nunca aquí.
//
// Controller de prueba reproducible: infra/jenkins/ (ver su README).

// Imágenes fijadas por versión: «latest» cambiaría el resultado de un build sin que cambie el código.
def IMG_PYTHON = 'python:3.14-slim'               // misma versión de Python que el CI y el Dockerfile
def IMG_POSTGRES = 'postgres:16-alpine'            // la misma que docker-compose.yml y el CI
def IMG_CURL = 'curlimages/curl:8.11.1'            // prueba de humo dentro de la red del stack
def IMG_KUBECTL = 'registry.k8s.io/kubectl:v1.34.1'
def IMG_KUBECONFORM = 'ghcr.io/yannh/kubeconform:v0.8.0'
def IMG_TERRAFORM = 'hashicorp/terraform:1.14.0'   // igual que required_version y el CI
def IMG_TFLINT = 'ghcr.io/terraform-linters/tflint:v0.66.0'   // la misma versión que el CI
// Esquemas de CRDs (el Middleware de Traefik del overlay vps): catálogo de datree.
def CRD_SCHEMAS = 'https://raw.githubusercontent.com/datreeio/CRDs-catalog/main/{{.Group}}/{{.ResourceKind}}_{{.ResourceAPIVersion}}.json'

pipeline {
    // Sin agente global: cada etapa elige el suyo (así ninguna hereda uno por descuido).
    agent none

    options {
        timeout(time: 30, unit: 'MINUTES')          // ningún job cuelga para siempre
        disableConcurrentBuilds()                   // dos builds pisarían la red/contenedores de prueba
        buildDiscarder(logRotator(numToKeepStr: '20', artifactNumToKeepStr: '5'))
        timestamps()                                // hora en cada línea del log (plugin timestamper)
    }

    environment {
        // Desechable: solo existe para esta ejecución. NO es una credencial real.
        POSTGRES_PASSWORD = 'ci-solo-para-este-job'
        PIP_DISABLE_PIP_VERSION_CHECK = '1'
        PIP_ROOT_USER_ACTION = 'ignore'
    }

    stages {
        // 1) Lint, formato y tipos: segundos. Si esto falla, no se gasta un minuto de build.
        stage('Lint y tipos') {
            agent { docker { image "${IMG_PYTHON}" } }
            steps {
                sh 'pip install -q -e ".[dev]"'
                sh 'ruff check .'
                sh 'ruff format --check .'
                sh 'mypy'
            }
        }

        // 2) Tests con PostgreSQL REAL como sidecar en una red propia (como el service de Actions).
        stage('Tests') {
            agent any
            steps {
                script {
                    // Nombres únicos por build: nada choca con otro stack ni con el del desarrollador.
                    def red = "applyops-ci-test-${env.BUILD_NUMBER}"
                    def bd = "${red}-db"
                    sh "docker network create ${red}"
                    try {
                        sh """docker run -d --name ${bd} --network ${red} --network-alias db \
                            -e POSTGRES_USER=applyops -e POSTGRES_PASSWORD=\$POSTGRES_PASSWORD \
                            -e POSTGRES_DB=applyops_test ${IMG_POSTGRES}"""
                        // Esperar a que acepte conexiones (el equivalente al --health-cmd de Actions).
                        timeout(time: 2, unit: 'MINUTES') {
                            sh "until docker exec ${bd} pg_isready -U applyops -d applyops_test; do sleep 2; done"
                        }
                        docker.image(IMG_PYTHON).inside("--network ${red}") {
                            // Con la variable, los tests de integración usan PostgreSQL; sin ella caen a SQLite.
                            withEnv(["DATABASE_URL_TEST=postgresql+psycopg://applyops:${env.POSTGRES_PASSWORD}@db:5432/applyops_test"]) {
                                sh 'pip install -q -e ".[dev]"'
                                // -rs muestra los skips: un test de integración saltado = no corrió contra PostgreSQL.
                                sh '''pytest -rs --cov --cov-report=term-missing \
                                    --cov-report=xml:reports/coverage.xml --cov-fail-under=80 \
                                    --junitxml=reports/junit.xml'''
                            }
                        }
                    } finally {
                        sh "docker rm -f ${bd} || true"
                        sh "docker network rm ${red} || true"
                    }
                }
            }
            post {
                always {
                    junit allowEmptyResults: true, testResults: 'reports/junit.xml'
                    archiveArtifacts artifacts: 'reports/coverage.xml', allowEmptyArchive: true
                }
            }
        }

        // 3) La imagen construye y ARRANCA: lo que un linter no ve.
        stage('Imagen') {
            agent any
            environment {
                COMPOSE_PROYECTO = "applyops-ci-${env.BUILD_NUMBER}"
                COMPOSE_ARCHIVOS = '-f docker-compose.yml -f infra/jenkins/compose.ci.yml'
            }
            steps {
                // Proyecto propio y SIN puertos publicados (compose.ci.yml): imposible chocar con 8000/8080/5433.
                sh 'docker compose -p $COMPOSE_PROYECTO $COMPOSE_ARCHIVOS up -d --build --wait --wait-timeout 180'
                // La prueba de humo entra por la red interna del proyecto, no por localhost.
                sh """docker run --rm --network ${env.COMPOSE_PROYECTO}_default ${IMG_CURL} \
                        --fail --silent --show-error http://api:8000/health"""
                sh """docker run --rm --network ${env.COMPOSE_PROYECTO}_default ${IMG_CURL} \
                        --fail --silent --show-error --output /dev/null http://ui:8080/"""
                sh """docker run --rm --network ${env.COMPOSE_PROYECTO}_default ${IMG_CURL} \
                        --fail --silent --show-error --output /dev/null http://ui:8080/ajustes"""
            }
            post {
                failure {
                    sh 'docker compose -p $COMPOSE_PROYECTO $COMPOSE_ARCHIVOS logs --no-color --tail 80 || true'
                }
                always {
                    // down -v siempre: ni contenedores, ni red, ni volumen, ni imágenes del build quedan.
                    sh 'docker compose -p $COMPOSE_PROYECTO $COMPOSE_ARCHIVOS down -v --remove-orphans --rmi local || true'
                }
            }
        }

        // 4) Infraestructura como código. Los directorios los crean otras ramas de trabajo: si
        //    todavía no existen, la etapa se salta en vez de fallar.
        stage('Validar infraestructura') {
            agent any
            stages {
                stage('Kubernetes: kustomize + kubeconform') {
                    when { expression { fileExists('deploy/k8s/overlays') } }
                    steps {
                        // Cada overlay se renderiza con kubectl y se valida contra los esquemas de la API.
                        // --volumes-from: las herramientas ven el workspace del controller sin rutas de host.
                        // bash y pipefail: con el sh por defecto (dash) un kustomize roto en un pipe pasaría en verde.
                        sh '''#!/bin/bash
                            set -eo pipefail
                            for d in deploy/k8s/overlays/*/; do
                              echo "== $d"
                              # El secretGenerator exige secretos.env (no versionado): el ejemplo basta para validar.
                              [ -f "${d}secretos.env" ] || cp "${d}secretos.env.example" "${d}secretos.env"
                              docker run --rm --volumes-from "$HOSTNAME" -w "$WORKSPACE" ''' + IMG_KUBECTL + ''' kustomize "$d" \
                                | docker run -i --rm ''' + IMG_KUBECONFORM + ''' -strict -summary -kubernetes-version 1.34.1 \
                                    -schema-location default -schema-location "''' + CRD_SCHEMAS + '''" -
                            done
                        '''
                    }
                }
                stage('Terraform: fmt + validate + tflint') {
                    when { expression { fileExists('infra/terraform/github') } }
                    steps {
                        // validate necesita init, pero sin backend: no toca estado ni credenciales.
                        sh '''#!/bin/bash
                            set -eo pipefail
                            TF="docker run --rm --volumes-from $HOSTNAME -w $WORKSPACE/infra/terraform/github ''' + IMG_TERRAFORM + '''"
                            $TF fmt -check -recursive -diff
                            $TF init -backend=false -input=false
                            $TF validate
                            # tflint como en el CI: sin esto, un hallazgo solo de tflint dejaba Jenkins en verde
                            # y Actions en rojo. --init baja el ruleset al contenedor efímero.
                            docker run --rm --volumes-from "$HOSTNAME" -w "$WORKSPACE/infra/terraform/github" \
                              --entrypoint sh ''' + IMG_TFLINT + ''' -c 'tflint --init && tflint --format compact'
                        '''
                    }
                }
            }
        }
    }

    post {
        success { echo 'ApplyOps: todas las etapas en verde.' }
        // Contexto útil: qué etapa rompió está en el log; no hay que reintentar a ciegas.
        failure { echo 'ApplyOps: build ROJO. Mira la primera etapa en rojo del log; no reintentes a ciegas.' }
    }
}
