# Instalação, atualização e remoção

Use a mesma versão em todos os nós e aguarde o fim dos backups e das restaurações antes de atualizar cada host. Reserve espaço para os arquivos completos no cache local. A criptografia opcional requer espaço adicional. Os comandos de administração são executados como root no nó de destino.

## Instalação por pacote local

Após compilar o pacote ou verificar a assinatura do manifesto recebido, instale o arquivo da versão escolhida. O exemplo usa a versão 1.0.0.

```bash
apt install ./sufficit-proxmox-s3_1.0.0_all.deb
sufficit-s3-manage enable
systemctl reload pvedaemon pvestatd pveproxy
sufficit-s3-manage status
```

O comando `enable` ativa o hook global de backup e a integração visual, guarda o hook anterior e desfaz a alteração se a segunda etapa falhar. Use `enable-hook` ou `enable-ui` para configurar só um componente. Os recursos ficam desativados em uma instalação nova até uma ação do administrador. A instalação do pacote inclui os horários de limpeza e a chamada da auditoria. A auditoria só executa nos armazenamentos em que foi habilitada.

O comando `status` verifica a versão e a configuração local. Confira `hook`, `previous_record`, `ui`, `ui_enabled` e `template_supported`. O resultado esperado após a ativação completa é verdadeiro nos cinco campos. Essa consulta não mede a disponibilidade do S3. Recarregue o navegador sem cache.

## Contas de serviço Google

A versão 1.0.0 inclui o adaptador OAuth e depende dos pacotes Debian python3-jwt e python3-cryptography. O perfil privado do armazenamento continua compatível com a variante 1.0.0~rc1+trb1. Antes de atualizar um nó dessa variante, configure o vínculo local descrito em [Google Cloud Storage com OAuth 2.0](../README.md#google-cloud-storage-com-oauth-20). A versão base 1.0.0~rc1 usa apenas chaves HMAC. Evite reverter para ela enquanto houver destinos OAuth ativos.

## APT após a publicação oficial

Ainda não há URL pública nem chave de produção anunciadas para esta versão. O repositório de laboratório tem uma chave descartável. Não o cadastre nos nós. Quando houver distribuição oficial, obtenha a URL HTTPS e a impressão digital da chave pública por canais independentes. O procedimento abaixo segue a verificação por repositório do [APT](https://manpages.debian.org/trixie/apt/apt-secure.8.en.html). Use somente os valores oficiais.

```bash
set -eu
: "${APT_URL:?informe a URL oficial sem barra final}"
: "${EXPECTED_FPR:?informe a impressão digital verificada em outro canal}"
case "$APT_URL" in https://*) ;; *) exit 1 ;; esac
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
curl --proto '=https' -fsS --max-time 30 "$APT_URL/sufficit-proxmox-s3.gpg" -o "$tmp/key.gpg"
gpg --batch --show-keys --with-colons "$tmp/key.gpg" > "$tmp/keys"
test "$(awk -F: '$1=="pub" {n++} END {print n}' "$tmp/keys")" = 1
test "$(awk -F: '$1=="fpr" {print $10; exit}' "$tmp/keys")" = "$EXPECTED_FPR"
install -Dm644 "$tmp/key.gpg" /etc/apt/keyrings/sufficit-proxmox-s3.gpg
cat >/etc/apt/sources.list.d/sufficit-proxmox-s3.sources <<EOF
Types: deb
URIs: $APT_URL
Suites: trixie
Components: main
Architectures: amd64
Signed-By: /etc/apt/keyrings/sufficit-proxmox-s3.gpg
EOF
apt update
apt-cache policy sufficit-proxmox-s3
apt install sufficit-proxmox-s3
```

Para a primeira instalação, execute a ativação e a recarga dos serviços indicadas acima. É possível verificar os downloads avulsos no diretório que contém os dois arquivos de versão, o manifesto e sua assinatura.

```bash
gpgv --keyring /etc/apt/keyrings/sufficit-proxmox-s3.gpg SHA256SUMS.asc SHA256SUMS &&
    sha256sum --check SHA256SUMS
```

## Atualização e reversão

Guarde uma cópia verificada da versão anterior. Atualize um nó de cada vez. Com o repositório oficial configurado, use `apt install --only-upgrade sufficit-proxmox-s3`. Para pacote local, use `apt install ./arquivo.deb` com o caminho da nova versão. O instalador mantém a opção de interface anterior. Execute a recarga dos serviços e confira `sufficit-s3-manage status` antes de avançar para outro nó.

Se o modelo visual da nova versão do PVE for incompatível, o pacote preserva o arquivo e emite um aviso. Use `sufficit-s3-manage refresh-ui` após revisar a compatibilidade. A reversão de laboratório para 0.9.0 mantém o hook e uma só referência ao JavaScript. Para reverter o pacote, instale a cópia anterior com `apt install --allow-downgrades ./sufficit-proxmox-s3_0.9.0_all.deb` e recarregue os serviços. A versão anterior só oferece os comandos separados de ativação. Antes da reversão, confirme que o destino e as operações em uso são suportados pela versão anterior.

## Remoção

Resolva envios pendentes. Retire o destino dos jobs, desative sua auditoria e remova o cadastro no PVE antes de retirar o pacote dos nós. O cadastro do armazenamento é compartilhado pelo cluster. A remoção local do pacote não deve apagar os dados do bucket, credenciais, identidades age ou arquivos de cache preservados. Guarde as chaves necessárias para recuperar os arquivos.

```bash
sufficit-s3-manage disable
apt remove sufficit-proxmox-s3
systemctl reload pvedaemon pvestatd pveproxy
```

O gerenciador tenta restaurar o hook anterior. Se o executável anterior não existir, revise a configuração antes de remover a integração. Se desejar retirar também a fonte APT, remova somente os arquivos de fonte e chave exclusivos do plugin instalados acima.
