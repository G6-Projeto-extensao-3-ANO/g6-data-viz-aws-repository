#!/usr/bin/env bash

set -Eeuo pipefail

echo "========================================="
echo "Configurando imagem Kali para o Kasm"
echo "========================================="

if [ "$(id -u)" -ne 0 ]; then
    echo "ERRO: execute este script como root."
    exit 1
fi

# Confirma que o usuário padrão existe.
if ! id kasm-user >/dev/null 2>&1; then
    echo "ERRO: o usuário kasm-user não existe na imagem-base."
    exit 1
fi

# A imagem deve utilizar somente os repositórios Kali Rolling.
# Isso evita misturar versões de pacotes do Debian Unstable.
mkdir -p /etc/apt/sources.list.d

find /etc/apt/sources.list.d \
    -maxdepth 1 -type f \
    -delete

: > /etc/apt/sources.list

# Obtém e valida a chave oficial de assinatura do Kali.
# Não desativa a validação GPG do APT.
KEY_URL="https://archive.kali.org/archive-key.asc"
KEY_FILE="$(mktemp)"
GNUPG_HOME="$(mktemp -d)"

cleanup() {
    rm -f "$KEY_FILE"
    rm -rf "$GNUPG_HOME"
}
trap cleanup EXIT

export GNUPGHOME="$GNUPG_HOME"

if command -v curl >/dev/null 2>&1; then
    curl --fail --silent --show-error --location \
        "$KEY_URL" -o "$KEY_FILE"
elif command -v wget >/dev/null 2>&1; then
    wget -q "$KEY_URL" -O "$KEY_FILE"
else
    echo "ERRO: curl ou wget é necessário para obter a chave oficial."
    exit 1
fi

# Confirma a impressão digital publicada pelo Kali.
FINGERPRINT="$(
    gpg --batch --show-keys --with-colons "$KEY_FILE" |
    awk -F: '$1 == "fpr" { print toupper($10); exit }'
)"

EXPECTED_FINGERPRINT="827C8569F2518CC677FECA1AED65462EC8D5E4C5"

if [ "$FINGERPRINT" != "$EXPECTED_FINGERPRINT" ]; then
    echo "ERRO: impressão digital inesperada para a chave do Kali."
    echo "Obtida: $FINGERPRINT"
    exit 1
fi

install -d -m 0755 /usr/share/keyrings

gpg --batch --yes --dearmor \
    --output /usr/share/keyrings/kali-archive-keyring.gpg \
    "$KEY_FILE"

chmod 0644 /usr/share/keyrings/kali-archive-keyring.gpg

# Usa a chave verificada explicitamente pelo repositório.
# [LEVE] Somente "main": índice de pacotes menor.
cat > /etc/apt/sources.list.d/kali.sources <<'EOF'
Types: deb
URIs: http://http.kali.org/kali/
Suites: kali-rolling
Components: main
Signed-By: /usr/share/keyrings/kali-archive-keyring.gpg
EOF

export DEBIAN_FRONTEND=noninteractive

# [LEVE] Não baixa traduções, não instala recommends/suggests e tenta de novo em falhas de rede.
cat > /etc/apt/apt.conf.d/99lean <<'EOF'
APT::Install-Recommends "false";
APT::Install-Suggests "false";
Acquire::Languages "none";
Acquire::Retries "3";
EOF

# [LEVE] Um único apt-get update (o original rodava duas vezes).
# Atualiza o índice e alinha a base do sistema (libc6/dpkg) antes de instalar pacotes do Kali Rolling
apt-get update
apt-get full-upgrade -y \
    -o Dpkg::Options::="--force-confdef" \
    -o Dpkg::Options::="--force-confold"

# Instala apenas as ferramentas de rede/segurança e suporte a venv (sem autopsy/sleuthkit que quebram dependências gráficas)
# [LEVE] awscli saiu do apt (vai pelo pip no venv) e o metasploit é instalado em passo separado.
apt-get install -y --no-install-recommends \
    -o Dpkg::Options::="--force-confdef" \
    -o Dpkg::Options::="--force-confold" \
    sudo \
    nano \
    nmap \
    hydra \
    mosquitto-clients \
    jq \
    uuid-runtime \
    curl \
    ca-certificates \
    gnupg \
    python3-venv \
    python3-pip

# [LEVE] Metasploit separado: se falhar, o log mostra claramente que foi ele.
apt-get install -y --no-install-recommends \
    -o Dpkg::Options::="--force-confdef" \
    -o Dpkg::Options::="--force-confold" \
    metasploit-framework

# Isola as bibliotecas Python em /opt/venv para não conflitar com o Python 3.14 do sistema
# [LEVE] awscli instalado pelo pip, no lugar do pacote apt.
python3 -m venv /opt/venv
/opt/venv/bin/pip install --no-cache-dir flask boto3 paho-mqtt requests awscli

ln -sf /opt/venv/bin/python3 /usr/local/bin/python3
ln -sf /opt/venv/bin/pip /usr/local/bin/pip
ln -sf /opt/venv/bin/aws /usr/local/bin/aws

# Configura o sudo sem duplicar linhas a cada execução.
# NOPASSWD é intencional para o laboratório descartável.
install -d -m 0750 /etc/sudoers.d

printf '%s\n' \
    'kasm-user ALL=(ALL:ALL) NOPASSWD: ALL' \
    > /etc/sudoers.d/kasm-user

chmod 0440 /etc/sudoers.d/kasm-user

visudo -cf /etc/sudoers

# Garante a propriedade do diretório pessoal.
mkdir -p /home/kasm-user
chown -R 1000:1000 /home/kasm-user

# [LEVE] Limpeza final para reduzir o tamanho da imagem.
apt-get autoremove -y
apt-get clean
rm -rf /var/lib/apt/lists/* /var/cache/apt/* /root/.cache

echo "========================================="
echo "Configuração concluída"
echo "========================================="