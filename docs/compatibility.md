# Compatibilidade do S3 Compatible

A versão 1.0.0 foi preparada em laboratório. As evidências de produção abaixo se referem às versões instaladas durante os testes.

## Proxmox VE

| Ambiente | Evidência | Limite |
|---|---|---|
| PVE 9.2.21 e 9.3.1 | Catálogo compartilhado de QEMU e LXC em três nós. Backup LXC em 9.2.21 e restauração em 9.3.1 com as revisões de cache das versões 0.9.0 e 1.0.0~rc1 | A versão 1.0.0 completa ainda requer validação em cada ambiente |
| PVE 9 em outros níveis de correção | Alvo do pacote | Conferir a versão da API de storage e o modelo da interface |
| PVE 8, PVE 10 e Proxmox Backup Server | Fora do escopo desta versão | Sem homologação |

O pacote Debian tem arquitetura `all`. O repositório de exemplo atende instalações amd64 de PVE 9 sobre Debian trixie. A integração visual exige a interface clássica do PVE. O comando `sufficit-s3-manage status` lê os arquivos do nó sem acessar o serviço S3.

## Provedores

Os testes locais geram e inspecionam requisições SigV4 com chaves fictícias, bloqueiam conexões e DNS e simulam uma resposta HTTP 412. Validam o endereço, a região, o caminho do índice, a condição assinada e a ausência de uma segunda tentativa sem proteção. A existência de um atalho no painel não comprova o suporte do serviço a todas as operações.

| Provedor | Endereço e referência | Evidência e pontos a conferir |
|---|---|---|
| MEGA S4 | [Especificação S4](https://github.com/meganz/s4-specs) | Envio multipart, leitura de metadados, listagem de órfãos e restauração LXC em outro nó. Os arquivos restaurados foram comparados por SHA-256 com o backup. A cópia permaneceu desligada. Confira o endereço e a região atribuídos à conta. |
| Google Cloud Storage | [API XML](https://docs.cloud.google.com/storage/docs/interoperability) em `storage.googleapis.com` | Suporta HMAC e OAuth 2.0 com conta de serviço local. Testes locais cobrem os dois métodos. A criação de índice exige [geração zero](https://docs.cloud.google.com/storage/docs/request-preconditions). Validar gravação, metadados e multipart no serviço antes do uso em produção. |
| Amazon S3 | [Gravação condicional](https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-writes.html) | Teste local com perfil regional e emulador Moto. Confira a região do bucket. |
| MinIO | [Compatibilidade da API](https://docs.min.io/aistor/developers/s3-api-compatibility/) | Teste local com URL personalizada. Validar a versão do servidor, a autoridade certificadora e o estilo de URL. |
| Cloudflare R2 | [API S3](https://developers.cloudflare.com/r2/api/s3/api/) e [operações condicionais](https://developers.cloudflare.com/r2/api/s3/conditional-operations/) | Teste local com região `auto`. Usar o endpoint da própria conta. |
| Wasabi | [Endereços por região](https://docs.wasabi.com/docs/service-urls-for-wasabis-storage-regions) | Teste local com o perfil de Virgínia. Ajustar região e endereço em conjunto. |

## Requisitos de um destino novo

- HTTPS com certificado reconhecido pelo nó, assinatura SigV4 e relógio sincronizado.
- Listagem paginada do prefixo de índices e leitura do índice por GET. O cache reutiliza ETags atuais e volta a baixar o índice na ausência de ETag.
- Criação condicional de índice via `If-None-Match: *`. Apenas para o host exato `storage.googleapis.com`, o cliente assina `x-goog-if-generation-match: 0`. Outros endereços seguem o protocolo S3 padrão. Uma colisão deve preservar o conteúdo anterior.
- PUT simples, criação e conclusão de multipart, reenvio de partes e interrupção de multipart. HEAD e GET devem preservar os metadados e o tamanho do objeto. A recuperação de índice usa GET com `If-Match`.
- A listagem de arquivos de dados é opcional para busca de órfãos. A remoção exige permissão própria e deve seguir a política de retenção. Para chaves sem exclusão, use `keep-all=1`.

Em um laboratório autorizado com um prefixo exclusivo, teste primeiro uma cópia pequena de cada tipo de máquina, restauração em outro nó e conferência de dados. Registre versão, região, operações executadas e resultado sem incluir chaves. O botão de diagnóstico do painel envia uma parte de 5 MiB por nó. Os testes automatizados locais não precisam de contas S3.
