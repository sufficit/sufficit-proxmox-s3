# Preparar uma distribuição do S3 Compatible

## Compilação

Use uma máquina de compilação Debian ou Ubuntu com Python 3.11 ou superior, pip, venv, Perl, Node.js, make, tar, dpkg, apt-utils e GnuPG. Para testar a criptografia instale também age. Os testes de integração executam partes do código público do PVE fixadas por revisão e SHA-256. O SDK do pacote é instalado separadamente com hashes obrigatórios.

```bash
/usr/bin/python3 -m venv .venv
.venv/bin/pip install -r tests/requirements.txt
make test PYTHON=.venv/bin/python
make release
(cd dist && sha256sum --check SHA256SUMS)
make test-apt
```

Para construir novamente com a mesma referência de tempo, exporte `SOURCE_DATE_EPOCH` em segundos Unix. O código-fonte vem da lista explícita em `tools/source.files`. Confira essa lista ao incluir arquivos novos. O pacote Debian recebe a versão de `bin/sufficit-s3-manage --version`. Na ordem de versões Debian, `1.0.0` sucede `1.0.0~rc3`. Ao validar uma atualização, use o pacote de origem instalado no nó e ensaie também a reversão.

## Testes de distribuição

`make test-apt` cria uma chave GPG temporária de laboratório, verifica as assinaturas, consulta apenas um repositório local, simula a resolução das dependências e baixa o pacote. Também exige recusa de um pacote modificado e de um InRelease adulterado. O diretório da chave privada é descartado.

Em uma máquina descartável de laboratório, como root, use o ensaio de scripts de instalação com uma cópia confiável da versão anterior. O teste executa os scripts do pacote, portanto só use código revisado. O diretório raiz do dpkg, a configuração de backup, o modelo da tela e os cadastros de dependências são isolados. Não há daemon do Proxmox nesse ambiente.

```bash
make test-dpkg PREVIOUS_DEB=dist/sufficit-proxmox-s3_0.9.0_all.deb
```

Sem `PREVIOUS_DEB`, o teste instala e reinstala a versão atual. Para guardar um exemplo descartável do repositório, execute `/usr/bin/python3 -IB tests/distribution.py --keep-repo /tmp/ss3-lab-apt` com um caminho inexistente. Nunca promova essa chave ou esse diretório a produção.

## Assinatura para produção

A assinatura de produção é uma etapa separada. Use um chaveiro GnuPG controlado pelo mantenedor com uma chave de assinatura autorizada. Não salve a chave privada no projeto. O programa exige a impressão digital completa da chave primária OpenPGP v4. O agente GPG deve estar pronto para assinar.

```bash
make apt-repo SIGNING_KEY="$FPR" APT_OUTPUT="$NOVO_DIRETORIO"
```

O comando gera um diretório novo e não envia arquivos. Confira `FINGERPRINT`, a chave pública, as assinaturas de `InRelease`, `Release.gpg` e `SHA256SUMS.asc`, a pasta `pool` e os downloads em `releases/<versão>`. O diretório de saída contém uma versão do pacote. Antes de trocar a raiz servida por HTTPS, mantenha as versões anteriores disponíveis para reversão e para leitores com índices antigos. Os metadados expiram em 14 dias. Reassine e redistribua antes do prazo, inclusive quando não houver alteração no plugin.

A [documentação do APT](https://manpages.debian.org/trixie/apt/apt-secure.8.en.html) descreve como o índice assinado protege os hashes dos pacotes. Para os clientes, publique a impressão digital em um segundo canal confiável e use uma fonte com `Signed-By` conforme o [guia de instalação](installation.md).

## Preparação do GitHub

1. Confirme o repositório oficial, a visibilidade e os responsáveis pela chave e pelo domínio de distribuição.
2. Revise o conteúdo do tarball, a licença MIT-0 e os avisos de terceiros no SDK. O diretório `dist` e os relatórios internos devem ficar fora do histórico do código.
3. Rode o fluxo de verificação no repositório. Ele não publica artefatos, não acessa credenciais de produção e não exige contas de armazenamento.
4. Disponibilize a versão como pré-lançamento, com os arquivos da pasta `releases/<versão>`, a matriz de compatibilidade e instruções de verificação. Atualize a versão estável somente após homologação dos ambientes anunciados.
5. Depois que houver URL pública, verifique se o projeto já está na lista [Awesome Proxmox VE](https://github.com/Corsinvest/awesome-proxmox-ve). Siga as [orientações de contribuição](https://github.com/Corsinvest/awesome-proxmox-ve/blob/master/CONTRIBUTING.md) ao sugeri-lo em **Backup Tools**.

Sugestão de descrição curta para a publicação em português

> S3 Compatible integra backups do Proxmox VE com armazenamento de objetos S3. O plugin permite restaurar máquinas QEMU e contêineres LXC em outro nó, retomar envios interrompidos e acompanhar transferências pelo painel. Licença MIT-0.

Sugestão para a lista em inglês, substituindo o marcador pelo repositório oficial

```markdown
- [S3 Compatible](URL_OFICIAL) - Shared S3 backup storage for Proxmox VE with resumable uploads and verified QEMU and LXC restores.
```
