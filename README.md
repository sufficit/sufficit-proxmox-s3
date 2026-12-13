# S3 Compatible para Proxmox VE

Plugin `sufficits3` para Proxmox VE 9, dedicado a backups vzdump de máquinas QEMU e contêineres LXC em serviços S3 compatíveis. Licença [MIT-0](LICENSE) para o código próprio. O pacote 1.0.0 inclui um SDK Python privado, com versões e hashes em `debian/runtime.lock`. As bibliotecas mantêm as licenças originais nos diretórios de metadados dos pacotes.

O PVE enxerga um storage compartilhado com conteúdo `backup`. Um nó pode restaurar o que outro gravou. Os discos da VM ou do CT restaurado devem ir para um storage de execução. Não exige PBS ou FUSE. Cada nó usa espaço local para o arquivo inteiro. O plugin não oferece incrementais ou deduplicação.

## Versão 1.0.0

Esta versão corrige a expiração das cópias locais quando outro nó exclui o backup. Mantém o suporte a OAuth 2.0 e HMAC para o Google Cloud Storage e a criação condicional de índices na API XML. O código de distribuição cria um repositório APT local assinado. A URL pública e a chave oficial ainda dependem da publicação pelo mantenedor.

- [Instalação, atualização, reversão e remoção](docs/installation.md)
- [Matriz de compatibilidade e limites da validação](docs/compatibility.md)
- [Compilação, assinatura e distribuição](docs/distribution.md)

## Instalação em laboratório

1. Execute `make deb` no projeto com Python 3.11+, pip e acesso ao PyPI. Instale o mesmo pacote em cada nó do cluster, inclusive os que atendem a interface web. O pacote instala uma rotina de limpeza horária via cron. Ative o hook separadamente.
2. Reserve espaço em `/var/cache/sufficit-s3` para uploads, restaurações e falhas. Prefira um volume separado do disco do etcd. O cache precisa acomodar os arquivos completos de todos os jobs simultâneos. O resumo informa o disco local separadamente do armazenamento remoto.
3. Nos nós de laboratório, execute como root, um nó de cada vez, fora de jobs ativos.

```bash
apt install ./dist/sufficit-proxmox-s3_1.0.0_all.deb
sufficit-s3-manage enable
systemctl reload pvedaemon pvestatd pveproxy
sufficit-s3-manage status
```

O gerenciador substitui a linha `script` em `/etc/vzdump.conf` e guarda o script anterior em `/etc/sufficit-s3/previous-hook`. O dispatcher o executa para os demais destinos. Não sobrescreva o script com outro hook no job S3. Quando a política permite indicar o hook por job, pode-se usar `--script /usr/libexec/sufficit-s3-hook` em vez de habilitar o hook global. A ausência do hook impede a criação do diretório de trabalho do job.

A integração opcional da tela acrescenta uma única referência JS em `/usr/share/pve-manager/index.html.tpl`. O comando `enable-ui` grava a opção local em `/etc/sufficit-s3/ui-enabled`. Ao atualizar o pacote ou o modelo do pve-manager, o dpkg reaplica a referência apenas nos nós que habilitaram a integração. Desde a versão 0.9.0, o gerenciador reconhece a referência da versão anterior. O comando `disable-ui` retira a referência e o marcador. Se o formato do modelo mudar, o instalador preserva o arquivo, emite um aviso e permite concluir a atualização do PVE. Nesse caso, confira o modelo antes de executar `sufficit-s3-manage refresh-ui`. Atualize o navegador sem cache. Também é possível configurar via CLI sem alterar a tela.

## Idioma da interface

O plugin segue o idioma que o Proxmox VE selecionou para a sessão. Em inglês, as abas são **Credentials** e **S3 Preferences** e o botão de teste é **Test Connection**. Em português, aparecem **Credenciais**, **Preferências S3** e **Testar conexão**. Nos demais idiomas, o plugin usa o catálogo do PVE e exibe em inglês os textos sem tradução. O nome **S3 Compatible** permanece igual. Após atualizar o pacote, recarregue a página para carregar a versão nova do painel.

## Capacidade e cache

Selecione **Datacenter → Armazenamento → Adicionar → S3 Compatible** no menu clássico do PVE 9.2 ou no seletor do PVE 9.3. O identificador interno continua sendo `sufficits3` para manter a compatibilidade com os storages existentes. A integração usa o formulário do PVE para criar e editar o storage.

Abra **Datacenter → Armazenamento → Editar → Preferências S3** ou use o botão **Preferências S3** no resumo do storage. A gravação usa a API de configuração do PVE, verifica a versão da configuração e requer `Datastore.Allocate` em `/storage`. Os valores valem para o cluster.

| Preferência | Efeito |
|---|---|
| Capacidade no Proxmox | **Cota ou plano estimado** usa a cota do prefixo, se definida. **Somente o prefixo de backups** oculta a estimativa. Os dois modos usam o índice de backups. |
| Plano estimado (GB) | Referência visual do gráfico, da barra de uso e do ícone na árvore quando não há cota. Para 3 TB use 3000. O valor não entra no cálculo de espaço livre. |
| Cota dos backups (GB) | Parcela destinada ao prefixo. O cálculo usa a soma dos arquivos catalogados. Essa referência não impede novas gravações. |
| Alerta de cache livre (GB) | Aviso visual por nó quando o disco do cache tem menos espaço livre que o valor indicado. Não remove arquivos nem bloqueia tarefas. |
| Limite do cache (GB) | Teto de admissão para arquivos de jobs e restaurações no nó. Zero deixa o uso limitado pelo disco e pela margem. |
| Margem livre (GB) | Reserva de espaço no disco. O padrão é 2 GB. |
| Expirar restaurações (h) | Prazo desde a última ativação bem-sucedida, com padrão de 24 horas. Zero desativa a limpeza. |

As unidades de capacidade são GB decimais. Zero desativa o respectivo limite. A chave e as permissões S3 são independentes das preferências.

No resumo de cada nó, **Backups no prefixo S3** soma os tamanhos em bytes dos dumps publicados, a partir do catálogo validado. Os dados de outros prefixos, versões antigas, objetos órfãos, índices e envios incompletos ficam fora dessa soma. O plugin reutiliza os tamanhos por ETag e descarta medições com mais de cinco minutos. Uma varredura interrompida não publica um total parcial.

**Disco do cache local** mede o sistema de arquivos que contém `/var/cache/sufficit-s3`, incluindo o uso por outros serviços. **Cache S3 no nó** discrimina os blocos de arquivos em jobs e restaurações de todos os storages deste plugin e o espaço disponível para novos arquivos. O espaço de cada nó é independente. O histórico RRD anterior à atualização ainda representa o disco local.

Antes de cada backup, o plugin soma os tamanhos provisionados dos volumes incluídos pelo PVE e acrescenta 1% e 64 MiB. Pode recusar um backup que caberia comprimido ou com discos esparsos. Se uma das proteções estiver ativa, um tamanho desconhecido também interrompe o job antes do dump. Zerar limite e margem desativa essa estimativa. Para restaurações, o tamanho exato vem do índice. O controle serializa as reservas no nó e desconta as operações em andamento. É uma verificação prévia, sem quota física. Gravações de outros processos ainda podem esgotar o disco.

A limpeza horária roda no minuto 17 pelo cron de cada nó. O prazo vale para cópias verificadas em `restore/` desde a versão 0.5.0. A rotina confere a identidade do arquivo e o registro da última restauração sob lock local. Preserva arquivos em uso e cópias alteradas.

- Se o índice existir, o identificador do envio e o SHA-256 devem coincidir com o registro local. A rotina também verifica os metadados do arquivo remoto por HEAD.
- Se o índice retornar 404, a rotina exige listagens completas de `index/` e `dump/` sem o nome do backup e um HEAD com 404 para o objeto do envio original. Compartilha as duas listagens entre as cópias expiradas da mesma execução. O armazenamento precisa permitir essas listagens. Falha de rede, acesso negado, bucket ausente, listagem incompleta ou remoção parcial preservam o cache.
- A limpeza só remove o arquivo local e seu marcador. Não mexe nos objetos do S3, em jobs interrompidos ou em arquivos sem registro. Após uma queda, confira os jobs antes de liberar eventuais reservas abandonadas.

Sem cota, a opção **Cota ou plano estimado** compara o uso dos backups catalogados com o plano informado nas preferências. O resumo mostra quando o índice foi atualizado. A tela indica que a capacidade é estimada. No histórico, o plano atual só preenche amostras com uso conhecido e total zero. A indicação é visual. O plugin preserva o histórico RRD, as medições reais e as lacunas. Alterar o plano não altera a capacidade livre reportada pela API nem o cache local.

Na árvore de recursos, o ícone de ocupação usa sempre a escala completa. Quando o total é desconhecido e há plano estimado aplicável, o ícone compara o uso atual do catálogo com o plano. Passe o mouse sobre o nome do armazenamento para ver os bytes formatados e a porcentagem. Um uso de 76,84 MB em 3 TB aparece como 0,0026% e o ícone pode parecer vazio. A cota do prefixo tem prioridade sobre a estimativa. A consulta da estimativa é compartilhada entre os nós do mesmo armazenamento por 30 segundos.

O gráfico mantém o preenchimento original do Proxmox VE. Quando o pico de uso é maior que zero e fica abaixo de 10% da maior capacidade do período, o gráfico amplia a área de consumo, com espaço acima do pico. O eixo continua linear, em bytes, a partir de zero. O título mostra o pico e sua porcentagem da capacidade registrada naquela amostra. Se o total era zero e há um plano estimado aplicável, a porcentagem usa essa estimativa. Clique na capacidade na legenda para voltar à escala completa. A escolha vale até fechar o painel. Consulte a barra do resumo para ver a ocupação atual.

### Capacidade informada ao Proxmox

O uso vem exclusivamente do índice de backups do prefixo. A partir da versão 0.7.0 o plugin usa apenas as chaves S3 e ignora amostras antigas de uso da conta. Outros buckets, prefixos e arquivos fora do índice não entram no cálculo.

- Com cota configurada, o PVE recebe o total da cota, os bytes catalogados e a diferença disponível, limitada a um mínimo de zero.
- Sem cota, o PVE recebe o uso catalogado e zero nos campos numéricos de total e espaço disponível, indicando capacidade desconhecida. Confira o campo `active` para distinguir esse caso de indisponibilidade.
- Sem índice válido, o painel informa que aguarda a leitura. A consulta de detalhes exige `Datastore.Audit` ou `Datastore.AllocateSpace` no storage e usa os dados locais do índice e do cache.

```bash
pvesh get /nodes/"$(hostname -s)"/storage/mega-s4/sufficit-s3-capacity --output-format json
```

## Cadastro

Na criação, o campo **Provedor** preenche endereço, região e estilo de URL. Selecione MEGA S4, Google Cloud Storage, Amazon S3, Wasabi, Cloudflare R2, MinIO ou S3 personalizado. Os campos continuam editáveis. Confira a região e o endpoint da sua conta antes de testar. Em R2, informe o [endereço com o identificador da conta](https://developers.cloudflare.com/r2/api/s3/api/). Em MinIO, informe o endereço HTTPS da instalação. Para o Google, ajuste a [localização](https://docs.cloud.google.com/storage/docs/authentication/signatures) de acordo com o bucket. A seleção não altera bucket, prefixo ou chaves e não é gravada no cluster. Os atalhos não certificam a compatibilidade de cada provedor.

Crie um bucket privado de teste e um prefixo **exclusivo por storage e cluster**. Não compartilhe o mesmo prefixo entre clusters independentes ou entre dois IDs. O lock distribuído depende do ID de storage no pmxcfs. Todos os nós precisam de conectividade HTTPS direta e hora sincronizada. Para as operações normais, permita listar `<prefixo>/index/`, ler e gravar em `index/*` e `dump/*` e abortar uploads multipart em `dump/*`. Para procurar órfãos, permita também a listagem exata de `<prefixo>/dump/`. O serviço deve aceitar criação condicional do índice com `If-None-Match: *`. No host `storage.googleapis.com`, o plugin usa [a condição de geração zero do Google](https://docs.cloud.google.com/storage/docs/request-preconditions). Para credenciais de backup sem exclusão, use `keep-all=1` e evite jobs com remoção automática. Não aplique expiração automática aos objetos gerenciados.

### Credenciais no painel

Em **Datacenter → Armazenamento**, use **Adicionar → S3 Compatible** ou selecione o storage existente e clique em **Editar → Credenciais**. O cadastro vale para o cluster e requer `Datastore.Allocate` em `/storage`. A integração foi validada nas APIs de storage 16 e 17 do PVE 9.2 e 9.3.

1. No cadastro, complete o destino na aba **Geral**. Informe o **ID da chave de acesso** e a **Chave secreta** em **Credenciais**. Use as chaves de API do provedor. Nunca informe a senha da conta do MEGA.
2. **Testar conexão** valida os nós selecionados em **Geral**. A ausência de seleção inclui todos os membros, inclusive os offline. Em cada nó, o teste lista até 100 entradas do índice e, quando encontra um backup, lê os metadados e solicita o primeiro byte do arquivo. A tabela detalha a listagem de índices, leitura, início do multipart, envio da parte e interrupção. A coluna **Listar arquivos** testa a listagem adicional de `dump/`. Uma recusa nessa coluna impede a busca de órfãos, mas permite validar a chave para os demais usos. Um traço indica que não houve confirmação. A tabela separa a latência da listagem e a taxa de envio de uma única parte, que não representa a velocidade de um backup inteiro.
3. Cada teste envia 5 MiB por nó sob `dump/` e solicita o cancelamento multipart em seguida. Não publica um objeto nem requer DeleteObject. A operação consome tráfego. Se a conexão cair ou a interrupção falhar, confira os uploads incompletos no provedor. Uma amostra ausente aparece no painel e não impede o primeiro cadastro. Essa verificação não garante a gravação do índice, a conclusão de um multipart ou a restauração integral.
4. Para manter um par já salvo, deixe ambos os campos vazios. Para trocar, informe os dois e confirme a edição. Salvar repete o teste. Falha de leitura ou envio, nó offline ou inacessível impedem a substituição. Verifique o acesso antes de revogar a chave anterior no provedor.

O nó que atende a solicitação usa a topologia e o SSH de administração do PVE, com validação da chave do host. As chaves candidatas seguem pela entrada padrão do comando remoto e são gravadas uma única vez após a aprovação de todos os nós. O diagnóstico de uma chave salva usa a cópia privada em cada nó. O histórico da última verificação é local ao nó que solicitou o teste e não armazena o par. Instale a mesma versão em todos os nós habilitados antes de trocar credenciais.

O PVE extrai os campos `ss3-access-key` e `ss3-secret-key` como propriedades sensíveis antes de gravar a configuração. O plugin salva o par em `/etc/pve/priv/sufficit-s3/<ID>.json`, acessível ao root e replicado pelo pmxcfs. Os valores ficam em texto claro nesse arquivo, sem criptografia adicional pelo plugin. O painel recebe apenas o estado e, para IDs com pelo menos oito caracteres, até quatro caracteres finais. O segredo salvo nunca volta para o formulário.

A credencial é vinculada ao ID, endpoint HTTPS, região, bucket, prefixo e estilo de URL. O teste de um storage existente usa exclusivamente o destino salvo. A remoção do storage mantém o arquivo privado. Ao reutilizar um ID, confira se ele ainda corresponde ao mesmo destino.

### Google Cloud Storage com OAuth 2.0

A [API XML do Google](https://docs.cloud.google.com/storage/docs/authentication) também aceita OAuth. Essa opção usa o endpoint exato `https://storage.googleapis.com`, o estilo `path` e uma conta de serviço por destino. A região lógica `auto` é aceita porque o token independe da região de assinatura. A opção HMAC permanece disponível.

Em **cada nó** configure o vínculo local em `/etc/sufficit-s3/google/<ID>.json`. Esse arquivo e a chave indicada devem pertencer ao root, com modo 0600, em diretórios protegidos. Não use links simbólicos. Exemplo para o ID `gcs-backups` com cache em volume separado

```json
{
  "project_id": "projeto-exemplo",
  "key_file": "/root/.gcs/backup.json",
  "require_cache_mount": true
}
```

O campo `project_id` identifica o projeto da conta de serviço. A opção `require_cache_mount` assume verdadeiro e impede o uso do destino se `/var/cache/sufficit-s3` não estiver montado. Defina explicitamente como falso apenas se o cache fizer parte do sistema de arquivos do host. Use a mesma identidade da conta em todos os nós.

Cadastre o perfil pelo terminal. O painel identifica a credencial salva como Google OAuth 2.0 e permite testar o acesso com os campos de chave vazios.

```bash
/usr/libexec/sufficit-s3 credentials gcs-backups --google-oauth \
  --endpoint https://storage.googleapis.com --region auto \
  --bucket exemplo-backups --prefix pve/cluster-a --style path
pvesm add sufficits3 gcs-backups --content backup --shared 1 \
  --ss3-endpoint https://storage.googleapis.com --ss3-region auto \
  --ss3-bucket exemplo-backups --ss3-prefix pve/cluster-a --ss3-style path \
  --prune-backups keep-all=1
```

A validação passa aos outros nós apenas a identidade esperada e o destino. Cada nó assina a solicitação de token com sua própria chave local. O perfil compartilhado contém a identidade e o escopo, sem chave privada ou token. Para trocar a identidade use `--replace --google-oauth` depois de provisionar o novo vínculo em todos os nós. Teste uma restauração antes de descartar a possibilidade de reversão. A restrição de prefixo do cliente complementa a política IAM do bucket.

### Cadastro pelo terminal com chaves HMAC

O utilitário solicita as duas chaves em modo oculto. Para rotação via CLI use `--replace`. A CLI executa o mesmo teste nos nós configurados. Para um ID novo sem restrição, testa todos os membros. Use o painel para restringir os nós antes do primeiro cadastro. Não insira chaves em argumentos ou em `storage.cfg`.

Exemplo para Google Cloud Storage, via [API XML e chaves HMAC](https://docs.cloud.google.com/storage/docs/interoperability). Troque os nomes e a região pelos valores reais do laboratório.

```bash
/usr/libexec/sufficit-s3 credentials s3-lab \
  --endpoint https://storage.googleapis.com --region southamerica-east1 \
  --bucket exemplo-lab-s3 --prefix pve/cluster-a --style path

pvesm add sufficits3 s3-lab --content backup --shared 1 \
  --ss3-endpoint https://storage.googleapis.com --ss3-region southamerica-east1 \
  --ss3-bucket exemplo-lab-s3 --ss3-prefix pve/cluster-a --ss3-style path \
  --prune-backups keep-all=1
```

Para [MEGA S4](https://github.com/meganz/s4-specs), repita com outro ID e as chaves S4, o endpoint regional informado pelo painel, por exemplo `https://s3.eu-amsterdam.megas4.com`, a região de assinatura correspondente e `path`. Para um serviço com endereçamento virtual, use `virtual` nos dois comandos. Não inclua o bucket no endpoint. Os campos de destino precisam coincidir com a credencial.

## Backup, restauração e retenção

- A execução cria um diretório exclusivo em `jobs/`. O arquivo é enviado sob `<prefixo>/dump/<UUID>/<nome-vzdump>`. O cliente confere tamanho e metadado SHA-256 via HEAD, publica o índice JSON em `<prefixo>/index/` sob lock e relê o registro antes de confirmar sucesso. O HEAD confere os metadados fornecidos pelo cliente. A verificação do conteúdo remoto por SHA-256 ocorre na restauração.
- Se o vzdump pedir prune antes de `backup-end`, a publicação ocorre antes da seleção de cópias. Com `keep-all=1`, ocorre em `backup-end`. O algoritmo do PVE marca cada grupo por tipo e VMID. A remoção revalida a identidade e a proteção sob lock e usa DELETE individual.
- Qualquer nó pode listar o catálogo compartilhado. Na ativação de um backup, o cliente confere o cache ou baixa para arquivo temporário e verifica tamanho e SHA-256 antes da troca atômica. Para backups grandes, pré-carregue no nó de recuperação com o comando abaixo antes de abrir a tela de restauração, que pode exceder o tempo da API.
- O storage só mostra arquivos publicados por este plugin. Mantenha os destinos antigos para consultar os dumps históricos. As notas e a proteção ficam no índice. A proteção é aplicada pelo plugin e não substitui uma política de imutabilidade do provedor.

### Homologação em dois nós

Use somente guests descartáveis. No nó A substitua os IDs pelos do laboratório.

```bash
pvesm status --storage s3-lab
vzdump 101 202 --storage s3-lab --mode snapshot --compress zstd
pvesm list s3-lab --content backup --vmid 101
```

No nó B, copie o identificador de volume de `pvesm list` para cada variável, confira que os IDs novos estão livres e use um destino de discos apropriado.

```bash
pvesm list s3-lab --content backup
perl -MPVE::Storage -MPVE::Cluster -e 'PVE::Cluster::cfs_update(); PVE::Storage::activate_volumes(PVE::Storage::config(), [@ARGV]);' "$VOLUME_VM" "$VOLUME_CT"
qmrestore "$VOLUME_VM" 9101 --storage local-lvm
pct restore 9202 "$VOLUME_CT" --storage local-lvm
pvesm prune-backups s3-lab --keep-last 1 --dry-run 1
```

Compare arquivos de controle em rede isolada. Depois de duas cópias, confira proteção, retenção, interrupção de rede e erro de credencial antes de habilitar retenção automática. Valide em cada provedor real antes de migrar jobs.

## Rede e alertas

Abra **Datacenter → Armazenamento → Editar → Rede e alertas**. Os valores são configurados no cluster e valem para novas transferências. Não é preciso cadastrar as chaves novamente.

| Opção | Padrão | Efeito |
|---|---|---|
| `ss3-upload-mbps` | 0 | Limite de envio em megabits por segundo, de 1 a 1.000.000. Zero desativa o limite. |
| `ss3-upload-workers` | 3 | Máximo de 1 a 8 partes simultâneas por arquivo. O cliente pode reduzir o paralelismo em conexões lentas. |
| `ss3-max-age-hours` | 0 | Horas até o alerta de atraso em auditoria. Zero desativa. |
| `ss3-notify` | 0 | Habilita avisos no sistema de notificações do PVE. |

O limite é compartilhado pelos envios e reenvios do mesmo armazenamento **em um nó**. Cada nó tem sua própria banda. Três nós com 100 Mb/s podem transmitir até cerca de 300 Mb/s juntos. O controle considera o corpo dos dados enviados, inclusive tentativas repetidas. Cabeçalhos, tráfego de controle, diagnóstico de conexão, leitura de auditoria e downloads ficam fora do cálculo.

O vzdump grava o arquivo completo em disco. O plugin calcula o SHA-256 e envia partes do arquivo em requisições independentes, com possibilidade de reutilizar a conexão. Com limite configurado, a meta de dimensionamento é de até 30 segundos por parte com um único backup usando a banda disponível. A referência é 32 MiB, com um piso de 5 MiB ou o necessário para ficar dentro de [10.000 partes](https://docs.aws.amazon.com/AmazonS3/latest/userguide/qfacts.html). Arquivos menores que a parte escolhida usam um único PUT.

Por exemplo, 1 TB decimal a 100 Mb/s exige pelo menos 22h13 de envio. Com três partes simultâneas de 96 MiB, cada uma leva cerca de 24 segundos em condições ideais. Congestionamento, outros backups e limites do serviço podem ampliar esse tempo. Em 10 Mb/s o mesmo arquivo exige pelo menos 9 dias e 6 horas. Confira com o provedor a expiração de envios incompletos e reserve espaço local para toda a janela.

O envio síncrono mantém a tarefa de backup aberta até a confirmação ou falha. O plugin não impõe mais o corte de 24 horas ao envio. O SDK usa 8 segundos para conexão e 90 segundos para espera de leitura, com até quatro tentativas por requisição nas falhas transitórias. O cliente monitora 15 minutos sem progresso de leitura local ou envio. Esses tempos não limitam a duração de cada parte. A política do provedor pode encerrar uma requisição ou expirar um multipart. A tarefa pode falhar e exigir retomada manual.

As notificações usam a severidade de aviso e os campos `type=sufficit-s3`, `hostname` e `storage` para o encaminhamento configurado no PVE. Abrangem falhas do hook e das operações de manutenção. A auditoria também sinaliza erros de integridade, candidatos sem índice, cache abaixo do limiar e atrasos. A idade considera o backup válido mais recente de cada combinação de tipo e VMID já presente no catálogo, pela data do nome no horário local. Com o aviso de atraso ativo, um catálogo vazio também gera aviso. Máquinas sem nenhum registro não podem ser identificadas. Os avisos de auditoria dependem de uma execução manual ou agendada. Não há coletor de conta.

## Transferências e previsão de capacidade

Abra **nó → armazenamento S3 → Transferências** com a permissão `Datastore.Allocate` em `/storage`. A aba acompanha o cálculo de SHA-256, criptografia, envio, recebimento e validação enquanto está aberta. A atualização é local, a cada 2,5 segundos durante a transferência e 12 segundos em repouso. O tempo restante considera a velocidade média da etapa de rede. Quedas de conexão, novas tentativas e a conferência final podem prolongar a operação.

O histórico registra as últimas 100 transferências por nó e destino. Mostra bytes úteis transferidos nesta tentativa, média de rede, duração total, falhas, interrupções e repetições automáticas do SDK. A retomada manual cria outra linha. O envio concluído confirma a transferência ao serviço. A publicação do índice ocorre depois, sob lock do cluster. Confirme a conclusão do job e a presença do arquivo em **Backups**. A leitura de uma cópia já disponível no cache local não cria uma transferência. Os registros privados em `/var/cache/sufficit-s3/<ID>/transfers/` podem ser descartados com o cache. Nenhuma credencial ou mensagem bruta do provedor integra os registros.

A previsão usa a última medição completa de cada dia UTC nos últimos 30 dias. Após pelo menos três dias distintos com dados e intervalo de 48 horas entre as pontas, extrapola o crescimento líquido médio até a cota ou o plano estimado. Sem crescimento positivo, o painel evita apresentar uma data de esgotamento. A conta considera apenas os backups indexados no prefixo e usa as consultas periódicas já realizadas pelo Proxmox. A cota de transferência do provedor é independente dessa estimativa.

### Cache de catálogo

Cada listagem renova a relação de nomes e ETags diretamente no S3. Cada nó mantém uma cópia privada dos índices em `/var/cache/sufficit-s3/<ID>/catalog/`. Um índice só pode ser reutilizado por até 24 horas quando destino, nome e ETag conferem. Um objeto sem ETag exige nova leitura. Uma listagem completa bem-sucedida descarta as cópias de índices removidos. Falha na consulta do S3 não produz listagem local desatualizada. Restauração, alterações, auditoria, retenção e exclusão leem o índice remoto antes de agir.

## Criptografia opcional com age

A chave pública `ss3-age-recipient` controla a criptografia dos novos arquivos. Por padrão o campo fica vazio. Use apenas uma identidade X25519 nativa do [age](https://github.com/FiloSottile/age). Antes de ativar, instale o pacote `age` em todos os nós que fazem backup ou restauração e no nó que atende o painel. Mantenha a mesma versão do plugin no cluster inteiro.

1. Gere uma identidade com [age-keygen](https://manpages.debian.org/trixie/age/age-keygen.1.en.html) em uma máquina confiável. Mantenha uma cópia privada fora do cluster e teste a recuperação em laboratório.
2. A identidade que o Proxmox lê deve conter uma única chave privada sem senha, acessível apenas ao root. Provisione-a uma vez no pmxcfs com o nome abaixo. No exemplo, `/root/backup.age` é uma cópia previamente disponibilizada em local protegido e `mega-s4` é o ID do storage. O comando se recusa a substituir uma identidade existente.
3. Em **Editar → Rede e alertas → Chave pública age**, informe apenas a linha pública `age1…`. Salve e confira o próximo job. O plugin verifica a identidade local ao configurar a chave e antes do backup. Se a identidade ou o programa faltar, o envio criptografado falha sem recorrer ao envio em claro.

```bash
set -eu
umask 077
id=mega-s4
src=/root/backup.age
public=$(age-keygen -y "$src")
test -n "$public"
dest="/etc/pve/priv/sufficit-s3/$id.$public.age"
mkdir -p /etc/pve/priv/sufficit-s3
( set -C && cat "$src" > "$dest" )
test "$(age-keygen -y "$dest")" = "$public"
printf '%s\n' "$public"
```

O dump original e a cópia criptografada coexistem em disco até a publicação. Reserve espaço para ambos no envio e na restauração. A chave privada fica na área privada replicada do cluster e nunca viaja na API do painel ou no S3. O nome, as notas, o tamanho, a chave pública e os hashes continuam visíveis nos metadados do destino. A criptografia cobre o conteúdo do dump. Durante a restauração o cliente confere o SHA-256 do objeto, descriptografa localmente e confere o tamanho e o SHA-256 do arquivo original antes de colocá-lo no cache. A auditoria integral no S3 verifica os bytes armazenados. Ela não testa a disponibilidade da identidade privada.

Para trocar a chave, provisione a nova identidade e atualize a chave pública. Para desligar, apague o campo público. Faça qualquer mudança depois de resolver os envios pendentes. A retomada exige a mesma política e o mesmo arquivo criptografado da primeira tentativa. Preserve todas as identidades antigas enquanto houver cópias que dependam delas. Perder a chave privada impede a recuperação dos respectivos backups. Arquivos anteriores sem criptografia continuam restauráveis.

## Manutenção pelo painel

Selecione **nó → armazenamento S3 → Manutenção**. A aba exige `Datastore.Allocate` em `/storage`. As operações usam tarefas do PVE no nó escolhido e continuam se o navegador for fechado.

- **Auditar agora** verifica o catálogo. Opcionalmente, leia o conteúdo inteiro ou procure objetos sem índice. A aba mostra o relatório local e permite programar ou desativar a auditoria nesse nó.
- **Carregar backups → Preparar no cache** baixa o arquivo no nó que fará a restauração. Acompanhe o percentual, a velocidade média e a estimativa de tempo. Aguarde a confirmação do SHA-256 antes de iniciar a restauração pela aba **Backups**.
- **Retomar envio** exige o nó de origem e o arquivo local íntegro. Selecione a pendência após encerrar o job. A cópia local permanece no disco após a retomada manual.
- **Recuperar índice** aceita um arquivo por vez, identificado em uma busca de órfãos concluída sem erros. O objeto deve ter pelo menos 24 horas e o nome precisa estar livre. O plugin lê o conteúdo completo, confere tamanho e SHA-256, revalida o ETag sob lock e cria condicionalmente o índice protegido, sem notas. Não substitui índices existentes e não apaga candidatos. Execute nova auditoria para atualizar o relatório.

## Recuperação de envios no nó de origem

A partir da 0.6.0 o plugin cria um registro privado com sufixo `.upload.json` no diretório do job quando o PVE entrega um arquivo finalizado para publicação. Um arquivo incompleto ou um registro `.failed.json` sozinho não autoriza um reenvio. Execute como root no nó que fez o backup.

```bash
admin=/usr/libexec/sufficit-s3-admin
"$admin" pending mega-s4
"$admin" retry mega-s4 "$JOB" "$ARQUIVO"
```

Use os valores `job` e `name` retornados por `pending`. O nome é o do arquivo, sem diretório. O comando lista somente as tentativas do storage local. Aguarde o fim do job. Um marcador ativo da mesma inicialização impede a retomada manual. Depois de uma reinicialização, o plugin reconhece o marcador antigo e volta a conferir a identidade do arquivo.

- O plugin confere o destino, a identidade do arquivo e o SHA-256 local. O envio multipart usa o tamanho de parte registrado na primeira tentativa, mesmo após uma mudança de banda ou paralelismo. Salva os números das partes confirmadas e seus ETags para retomar a mesma transferência, sem exigir `ListParts`. Partes sem confirmação local podem ser retransmitidas. Arquivos menores voltam a ser enviados inteiros.
- Se o upload foi concluído e faltou publicar o índice, o plugin reutiliza o objeto, confere seus metadados e publica sob o lock do cluster. Uma colisão de nome com outro backup impede a publicação. O reenvio preserva notas e proteção, mantém a cópia local e não dispara retenção. A confirmação muda o sufixo local para `.upload.confirmed`.
- Se o provedor informar que o multipart expirou e confirmar a ausência do objeto, repita o comando para iniciar outro envio. Em caso de erro de permissão, revise o acesso antes de prosseguir. Monitore os uploads incompletos no provedor. Uma regra de expiração curta pode interromper a janela de retomada.

## Auditoria de backups

Execute como root em um nó habilitado. Os comandos de auditoria só leem o armazenamento remoto. A gravação do relatório e da programação é local.

```bash
admin=/usr/libexec/sufficit-s3-admin
"$admin" audit mega-s4
"$admin" audit mega-s4 --full
"$admin" audit mega-s4 --orphans
"$admin" audit-report mega-s4
```

A verificação padrão valida o catálogo e confere tamanho e metadado SHA-256 por HEAD. Use `--full` para ler cada backup em blocos de 1 MiB e recalcular o SHA-256. Essa modalidade transfere todo o acervo pela rede e pode gerar cobranças. Não consome espaço para uma cópia local do dump.

A opção `--orphans` requer listagem adicional restrita a `<prefixo>/dump/`. Ela considera apenas nomes do plugin com pelo menos 24 horas e compara o identificador de cada objeto com o índice atualizado. A ausência do índice ou um identificador diferente gera um candidato para revisão. Confira também os envios pendentes antes de avaliar uma limpeza. O plugin não exclui candidatos. Uploads multipart ainda abertos não são objetos completos.

As opções podem ser combinadas. Confira `ok`, `checked`, `verified_bytes`, `errors`, `candidates`, `recent` e `orphan_scan`. São exibidos até 100 detalhes. Se a listagem falhar, `incomplete` indica uma varredura parcial. O relatório em andamento ainda não tem `finished`. Erros, candidatos e avisos de atraso ou de cache produzem saída diferente de zero.

Para programar uma verificação diária às 03h43 no horário local, escolha apenas um nó com cron ativo. A programação começa desligada. O comando de ativação aceita as mesmas opções da auditoria manual.

```bash
/usr/libexec/sufficit-s3-admin audit-on mega-s4
/usr/libexec/sufficit-s3-admin audit-off mega-s4
```

O segundo comando desativa a programação. O último relatório local continua disponível. Os agendamentos e o relatório ficam em `/var/cache/sufficit-s3/<ID>/` e devem ser reconfigurados se o diretório for descartado. Verifique as falhas no cron e consulte o relatório no nó escolhido.

## Operação e remoção

A consulta de status tem limite de seis segundos. Cada processo conserva o último sucesso por até 60 segundos ou a falha por até 15 segundos. A verificação do início do job consulta diretamente o serviço.

Para desativar, retire o storage dos jobs, espere as tarefas terminarem e remova o cadastro do PVE antes do pacote. Por nó, execute `sufficit-s3-manage disable`, remova o pacote e recarregue os serviços indicados na instalação. Credenciais, bucket e cache permanecem disponíveis para recuperação.

## Testes locais

```bash
python3 -m venv .venv
.venv/bin/pip install -r tests/requirements.txt
make test PYTHON=.venv/bin/python
```

Instale também `age` se quiser testar a criptografia. Sem os binários, o teste correspondente é marcado como ignorado. O ensaio usa S3 local via Moto, dois caches independentes, arquivos sintéticos e funções reais de interpretação de nomes e retenção do PVE obtidas por revisão e hash. O restante da API do host e os locks distribuídos são simulados. Não requer credenciais reais. Precisa de Python 3.11+, Perl, Node.js, acesso às fontes públicas fixadas e dpkg-deb. O teste não inicia VMs nem substitui a homologação em PVE.
