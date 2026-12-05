# Controller Jenkins de ApplyOps: imagen oficial FIJADA + CLI de Docker + plugins pinneados.
# Nunca `lts` a secas: cambia de JDK sin avisar y rompe plugins.
FROM jenkins/jenkins:2.580.3-lts-jdk21

USER root

# Cliente de Docker (solo el CLI y el plugin compose): el demonio es el del host,
# al que se llega por el socket montado. Sin el binario, todo `sh 'docker ...'` muere
# con "docker: not found".
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl \
    && install -m 0755 -d /etc/apt/keyrings \
    && curl -fsSL https://download.docker.com/linux/debian/gpg -o /etc/apt/keyrings/docker.asc \
    && echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/debian $(. /etc/os-release && echo "$VERSION_CODENAME") stable" \
        > /etc/apt/sources.list.d/docker.list \
    && apt-get update \
    && apt-get install -y --no-install-recommends docker-ce-cli docker-compose-plugin \
    && rm -rf /var/lib/apt/lists/* \
    # El checkout lee un repo montado desde el host (otro dueño): sin esto git responde
    # "detected dubious ownership".
    && git config --system --add safe.directory '*'

USER jenkins

# Sin asistente de instalación: la configuración viene de JCasC (casc.yaml).
ENV JAVA_OPTS="-Djenkins.install.runSetupWizard=false" \
    CASC_JENKINS_CONFIG=/usr/share/jenkins/ref/casc.yaml

COPY --chown=jenkins:jenkins plugins.txt /usr/share/jenkins/ref/plugins.txt
RUN jenkins-plugin-cli --plugin-file /usr/share/jenkins/ref/plugins.txt

# Va FUERA de /var/jenkins_home (que es un volumen): la configuración la manda la imagen
# y se versiona; un volumen viejo no la pisa.
COPY --chown=jenkins:jenkins casc.yaml /usr/share/jenkins/ref/casc.yaml
