// SPDX-License-Identifier: MIT-0
(() => {
    'use strict';
    const type = 'sufficits3';
    const label = 'S3 Compatible';
    // O PVE já resolveu o idioma da sessão antes de carregar o plugin.
    // Seus catálogos não incluem os textos específicos deste storage.
    const language = (Proxmox.defaultLang || 'en').replace('_', '-');
    const portuguese = /^pt(?:-|$)/i.test(language);
    const t = (en, pt, ...args) => {
        const message = portuguese ? pt : gettext(en);
        return args.length ? Ext.String.format(message, ...args) : message;
    };
    const locale = /^[a-z]{2}(-[a-z]{2})?$/i.test(language) ? language : 'en';
    const timestamp = seconds => new Date(seconds * 1000).toLocaleString(locale);
    const speedFormat = new Intl.NumberFormat(locale, {
        minimumFractionDigits: 1, maximumFractionDigits: 1, useGrouping: false,
    });

    const register = () => {
        PVE.Utils.storageSchema[type] = {
            name: label, ipanel: 'SufficitS3InputPanel', faIcon: 'cloud', backups: true,
        };
        // O PVE 9.2 materializa o menu ao criar a grade. O 9.3 consulta o
        // schema ao abrir o assistente e não precisa de um segundo botão.
        for (const view of Ext.ComponentQuery.query('pveStorageView')) {
            const menu = view.query('button').find(b => b.text === gettext('Add'))?.menu;
            if (menu?.items && !menu.items.items.some(item => item.text === label)) {
                menu.add({text: label, iconCls: 'fa fa-fw fa-cloud',
                    handler: () => view.createStorageEditWindow(type)});
            }
        }
    };
    if (Ext.ClassManager.get('PVE.storage.SufficitS3InputPanel')) {
        register();
        return;
    }

    const accessName = 'ss3-access-key';
    const secretName = 'ss3-secret-key';
    const destination = ['ss3-endpoint', 'ss3-bucket', 'ss3-prefix', 'ss3-region', 'ss3-style'];
    const credentialURL = id => '/storage/' + encodeURIComponent(id) + '/sufficit-s3-credentials';

    function showChecks(tab, report) {
        const table = tab.down('#nodeChecks');
        if (!report?.nodes?.length) {
            table.setHtml('');
            return;
        }
        const stages = {
            node: t('Node access', 'Acesso ao nó'),
            list: t('Listing', 'Listagem'),
            read: t('Read', 'Leitura'),
            create: t('Start upload', 'Início do envio'),
            upload: t('Upload', 'Envio'),
            abort: t('Abort upload', 'Interrupção'),
        };
        const readings = {
            ok: t('Sample OK', 'Amostra OK'),
            empty: t('No backups', 'Sem backup'),
            'no-sample': t('No sample', 'Sem amostra'),
        };
        const cells = (tag, fields) => fields.map((value, i) =>
            '<' + tag + ' style="text-align:' + (i < 3 ? 'left' : 'right') +
            ';padding:5px 4px;border-bottom:1px solid #8885">' +
            Ext.htmlEncode(String(value)) + '</' + tag + '>').join('');
        const rows = report.nodes.map(r => {
            const outcome = r.state === 'verified' ? 'OK' : r.state === 'offline' ? t('Offline', 'Desconectado')
                : t('Failed · {0}', 'Falha · {0}', stages[r.stage] || t('Connection', 'Conexão'));
            const reading = readings[r.read] || '—';
            const speed = r.bytes_per_second ? speedFormat.format(r.bytes_per_second / 1048576) + ' MiB/s' : '—';
            const dump = r.dump === 'ok' ? 'OK' : r.dump === 'denied' ? t('Denied', 'Negada') : '—';
            const check = (key, step) => r[key] === 'ok' ? 'OK' :
                r.stage === step ? t('Failed', 'Falhou') : '—';
            const checks = [
                t('Index', 'Índice') + ' ' + check('catalog', 'list'),
                t('Start', 'Início') + ' ' + check('create', 'create'),
                t('Part', 'Parte') + ' ' + check('part', 'upload'),
                t('Abort', 'Interrupção') + ' ' + check('abort', 'abort'),
            ];
            return '<tr>' + cells('td', [r.node, outcome, reading, dump,
                r.latency_ms == null ? '—' : Number(r.latency_ms) + ' ms', speed]) + '</tr>' +
                '<tr><td colspan="6" style="padding:3px 4px 8px;opacity:.85">' +
                Ext.htmlEncode(checks.join(' · ')) + '</td></tr>';
        }).join('');
        const stamp = t('Last test · {0}', 'Último teste · {0}', timestamp(report.checked_at));
        table.setHtml('<div style="margin:2px 0 6px">' + Ext.htmlEncode(stamp) +
            '</div><table style="width:100%;border-collapse:collapse"><thead><tr>' +
            cells('th', [t('Node', 'Nó'), t('Result', 'Resultado'), t('Read', 'Leitura'),
                t('List dumps', 'Listar arquivos'), t('Latency', 'Latência'), t('Upload', 'Envio')]) +
            '</tr></thead><tbody>' + rows + '</tbody></table>' +
            Ext.htmlEncode(t('Listing dumps is only needed for orphan detection. Deletion and index writes are not tested.',
                'Listar arquivos é necessário apenas para buscar órfãos. Exclusão e gravação do índice não são testadas.')));
    }

    function loadCredentialInfo(tab, id) {
        const revision = tab.ss3Revision;
        const saved = tab.down('#savedKey');
        Proxmox.Utils.API2Request({
            url: credentialURL(id), method: 'GET', autoErrorAlert: false,
            success: ({result: {data}}) => {
                if (tab.destroyed || tab.destroying) return;
                const suffix = data.auth === 'google-oauth' ? ' · Google OAuth 2.0'
                    : /^[A-Za-z0-9_-]{4}$/.test(data.suffix || '') ? ' · ••••' + data.suffix : '';
                saved.setValue(data.state === 'configured' ? t('Configured', 'Cadastrada') + suffix
                    : data.state === 'missing' ? t('Not configured', 'Não cadastrada')
                    : t('Check the credentials and destination', 'Confira a credencial e o destino'));
                if (data.last_check && revision === tab.ss3Revision) {
                    showChecks(tab, data.last_check);
                    tab.down('#testResult').setValue(data.last_check.state === 'verified'
                        ? t(
                            'All tested nodes passed the last check.',
                            'Última verificação concluída em todos os nós testados.',
                        ) : t('Some nodes failed the last check.', 'Houve falhas no último teste.'));
                }
            },
            failure: () => {
                if (!tab.destroyed && !tab.destroying) {
                    saved.setValue(t('Could not check credentials', 'Não foi possível consultar'));
                }
            },
        });
    }

    function testConnection(tab, general) {
        const status = tab.down('#testResult');
        const button = tab.down('#testConnection');
        const params = tab.getValues();
        let id = general.storageId;
        if (general.isCreate) {
            const storage = general.down('[name=storage]');
            if (!storage.isValid() || !storage.getValue()) {
                status.setValue(t('Enter the storage ID on the first tab.', 'Preencha o ID na primeira aba.'));
                return;
            }
            id = storage.getValue();
            for (const name of destination) {
                const field = general.down('[name=' + name + ']');
                if (!field.isValid() || !field.getValue()) {
                    status.setValue(t('Complete the S3 destination on the first tab.', 'Complete o destino S3 na primeira aba.'));
                    return;
                }
                params[name] = field.getValue();
            }
        }
        if (!tab.down('#accessKey').isValid() || !tab.down('#secretKey').isValid()) {
            status.setValue(t('Check both credential fields.', 'Confira os dois campos de credenciais.'));
            return;
        }
        const selected = general.down('[name=nodes]').getValue();
        params.nodes = Array.isArray(selected) ? selected.join(',') : selected || '';
        const revision = ++tab.ss3Revision;
        button.setDisabled(true);
        showChecks(tab);
        status.setValue(t('Checking selected nodes…', 'Verificando os nós selecionados…'));
        const finish = (message, report) => {
            if (tab.destroyed || tab.destroying) return;
            button.setDisabled(false);
            if (revision === tab.ss3Revision) {
                status.setValue(message);
                showChecks(tab, report);
            }
        };
        Proxmox.Utils.API2Request({
            url: credentialURL(id), method: 'POST', params, autoErrorAlert: false,
            success: ({result: {data}}) => {
                const messages = {
                    verified: params[accessName]
                        ? t(
                            'Listing and upload succeeded. Save to use the new keys.',
                            'Listagem e envio validados. Salve para aplicar o novo par.',
                        )
                        : t(
                            'Listing and upload succeeded on all selected nodes.',
                            'Listagem e envio validados nos nós selecionados.',
                        ),
                    missing: t(
                        'Enter the access key ID and secret access key.',
                        'Informe o ID da chave de acesso e a chave secreta.',
                    ),
                    invalid: t(
                        'The saved credentials do not match the destination.',
                        'A credencial salva não corresponde ao destino.',
                    ),
                    rejected: t(
                        'S3 rejected a request. Check the permissions for the failed step below.',
                        'O S3 recusou uma operação. Confira as permissões indicadas abaixo.',
                    ),
                    unreachable: t(
                        'Connection failed. Check the node and endpoint.',
                        'Falha de conexão. Confira o nó e o endereço S3.',
                    ),
                    offline: t(
                        'A node is offline. Credentials cannot be changed.',
                        'Há um nó desconectado. A troca de credenciais está bloqueada.',
                    ),
                };
                finish(messages[data.state] || t('Test inconclusive.', 'Teste inconclusivo.'), data);
            },
            failure: () => finish(t(
                'Test failed. Check the storage ID, destination and permissions.',
                'Falha no teste. Confira o ID, o destino e suas permissões.',
            )),
        });
    }

    function credentials(general) {
        const resetTest = tab => {
            tab.ss3Revision++;
            showChecks(tab);
            tab.down('#testResult').setValue(t('Connection not tested yet.', 'Conexão ainda não testada.'));
        };
        const key = (itemId, name, label, other) => ({
            xtype: 'textfield', itemId, name, fieldLabel: label, labelWidth: 150,
            anchor: '100%', inputType: 'password', maxLength: 512,
            emptyText: general.isCreate ? t('Enter key', 'Informe a chave') : t('Keep current', 'Manter atual'),
            regex: /^[!-~]+$/, regexText: t('Enter the key without spaces.', 'Digite a chave sem espaços.'),
            validator(value) {
                const peer = this.up('inputpanel')?.down(other);
                return value || !peer?.getValue() ? true : t('Fill in both fields.', 'Preencha os dois campos.');
            },
            listeners: {
                afterrender(field) { field.inputEl.dom.autocomplete = 'new-password'; },
                change(field) {
                    const tab = field.up('inputpanel');
                    if (!tab || tab.destroying) return;
                    tab.down(other)?.validate();
                    resetTest(tab);
                },
            },
        });
        return {
            xtype: 'inputpanel', itemId: 'ss3Credentials', title: t('Credentials', 'Credenciais'),
            ss3Revision: 0,
            items: [
                {
                    xtype: 'displayfield', itemId: 'savedKey', fieldLabel: t('Cluster credentials', 'Credencial do cluster'),
                    labelWidth: 150, value: t('Checking…', 'Consultando…'), hidden: general.isCreate, submitValue: false,
                },
                {
                    xtype: 'component', margin: '2 0 12 0',
                    html: general.isCreate
                        ? t(
                            'Enter your S3 keys. Leave both fields empty if you already set the keys for this ID on the command line.',
                            'Informe as chaves S3. Se já foram cadastradas para este ID pelo terminal, deixe os campos vazios.',
                        )
                        : t(
                            'Enter both keys to change the credentials. Leave both fields empty to keep the current keys.',
                            'Para trocar a credencial, preencha os dois campos. Deixe ambos vazios para manter a atual.',
                        ),
                },
                key('accessKey', accessName, t('Access Key ID', 'ID da chave de acesso'), '#secretKey'),
                key('secretKey', secretName, t('Secret Access Key', 'Chave secreta'), '#accessKey'),
                {
                    xtype: 'button', itemId: 'testConnection', iconCls: 'fa fa-plug',
                    text: t('Test Connection', 'Testar conexão'), margin: '8 0 2 0',
                    handler: button => testConnection(button.up('inputpanel'), general),
                },
                {
                    xtype: 'displayfield', itemId: 'testResult', submitValue: false,
                    value: t('Connection not tested yet.', 'Conexão ainda não testada.'), ariaAttributes: {'aria-live': 'polite'},
                },
                {xtype: 'component', itemId: 'nodeChecks', maxHeight: 175, scrollable: 'y'},
                {
                    xtype: 'component', margin: '10 0 0 0', style: 'opacity: .85; line-height: 1.4',
                    html: t(
                        'Each node lists the catalog, reads a sample if available and uploads 5 MiB without publishing a file. Saving new keys runs the test again.',
                        'Cada nó lista o catálogo, lê uma amostra se disponível e envia 5 MiB sem publicar o arquivo. Salvar novas chaves repete o teste.',
                    ),
                },
            ],
            listeners: {
                afterrender(tab) {
                    tab.mon(general.down('[name=nodes]'), 'change', () => resetTest(tab));
                    if (!general.isCreate) {
                        loadCredentialInfo(tab, general.storageId);
                    } else {
                        for (const name of ['storage', ...destination]) {
                            tab.mon(general.down('[name=' + name + ']'), 'change', () => resetTest(tab));
                        }
                    }
                },
            },
            onGetValues(values) {
                if (!values[accessName] && !values[secretName]) return {};
                return {[accessName]: values[accessName], [secretName]: values[secretName]};
            },
        };
    }

    const prefixOnly = t('Backup prefix only', 'Somente o prefixo de backups');
    const preferencesTitle = t('S3 Preferences', 'Preferências S3');
    function preferences() {
        const number = (name, fieldLabel, emptyText) => ({
            xtype: 'numberfield', name, fieldLabel, emptyText,
            minValue: 0, maxValue: 9000000, allowDecimals: false, allowExponential: false,
            labelWidth: 195, anchor: '100%',
        });
        const hint = html => ({xtype: 'component', html, margin: '0 0 14 0',
            style: 'opacity: .82; line-height: 1.4'});
        return {
            xtype: 'inputpanel',
            itemId: 'ss3Preferences',
            items: [
                {
                    xtype: 'proxmoxKVComboBox', name: 'ss3-capacity-mode',
                    fieldLabel: t('Capacity in Proxmox', 'Capacidade no Proxmox'), labelWidth: 195, anchor: '100%',
                    comboItems: [['auto', t('Quota or estimated plan', 'Cota ou plano estimado')], ['prefix', prefixOnly]],
                    value: 'auto', allowBlank: false,
                },
                hint(t(
                    'Both modes use the backup index. Prefix only hides the plan estimate.',
                    'Os dois modos usam o índice de backups. A opção de prefixo oculta o plano estimado.',
                )),
                number('ss3-plan-gb', t('Estimated plan size (GB)', 'Plano estimado (GB)'),
                    t('3000 for 3 TB', '3000 para 3 TB')),
                hint(t(
                    'Without a quota, the estimate sets the reference for the usage indicators. It does not change free space.',
                    'Sem cota, a estimativa serve de referência para os indicadores de uso. Ela não altera o espaço livre.',
                )),
                number('ss3-quota-gb', t('Backup quota (GB)', 'Cota dos backups (GB)'),
                    t('Space allocated to this prefix', 'Parcela reservada ao prefixo')),
                hint(t(
                    'The quota determines the space shown as available for this prefix. It does not block writes.',
                    'A cota calcula o espaço disponível para este prefixo. Ela não bloqueia gravações.',
                )),
                {xtype: 'component', html: '<b>' + t('Local cache per node', 'Cache local por nó') + '</b>', margin: '0 0 8 0'},
                number('ss3-cache-max-gb', t('Cache limit (GB)', 'Limite do cache (GB)'),
                    t('Unlimited', 'Sem limite')),
                {...number('ss3-cache-reserve-gb', t('Free space reserve (GB)', 'Margem livre (GB)'),
                    t('No reserve', 'Sem margem')), value: 2},
                hint(t(
                    'Before a backup starts, the plugin checks free space against the size of the included disks and current reservations.',
                    'Antes de iniciar, o plugin compara o espaço livre com o tamanho dos discos incluídos e as reservas em andamento.',
                )),
                {...number('ss3-cache-ttl-hours', t('Restore cache lifetime (h)', 'Expirar restaurações (h)'),
                    t('Never expires', 'Sem expiração')),
                    value: 24, maxValue: 87600},
                hint(t(
                    'Hourly cleanup keeps files in use and failed backups. Set to zero to disable expiration.',
                    'A limpeza horária preserva cópias em uso e backups com falha. Zero desativa a expiração.',
                )),
                number('ss3-cache-warn-gb', t('Low cache space alert (GB)', 'Alerta de cache livre (GB)'),
                    t('No warning', 'Sem alerta')),
            ],
            onGetValues: values => {
                for (const key of ['ss3-plan-gb', 'ss3-quota-gb', 'ss3-cache-warn-gb',
                    'ss3-cache-max-gb', 'ss3-cache-reserve-gb', 'ss3-cache-ttl-hours']) {
                    if (!values[key]) values[key] = 0;
                }
                return values;
            },
        };
    }

    function transfers(isCreate) {
        const number = (name, fieldLabel, value, minValue, maxValue) => ({
            xtype: 'numberfield', name, fieldLabel, value, minValue, maxValue,
            allowDecimals: false, allowExponential: false, allowBlank: false,
            labelWidth: 230, anchor: '100%',
        });
        const hint = html => ({xtype: 'component', html, margin: '0 0 14 0',
            style: 'opacity: .82; line-height: 1.4'});
        return {
            xtype: 'inputpanel', itemId: 'ss3Network', title: t('Network and alerts', 'Rede e alertas'),
            items: [
                number('ss3-upload-mbps', t('Upload limit (Mbps)', 'Limite de envio (Mb/s)'), 0, 0, 1000000),
                hint(t('All backup uploads to this storage share the limit on each node. Zero means unlimited.',
                    'Os envios para este armazenamento dividem a banda em cada nó. Zero deixa a banda livre.')),
                number('ss3-upload-workers', t('Concurrent parts per file', 'Partes simultâneas por arquivo'), 3, 1, 8),
                hint(t('Slow links may use fewer parts at once. The local file stays on disk until publication.',
                    'Em conexões lentas, o plugin pode usar menos partes simultâneas. O arquivo local fica no disco até a publicação.')),
                {xtype: 'proxmoxtextfield', name: 'ss3-age-recipient', labelWidth: 230, anchor: '100%',
                    fieldLabel: t('Public age key', 'Chave pública age'), emptyText: t('Encryption disabled', 'Criptografia desativada'),
                    deleteEmpty: !isCreate, trimValue: true, regex: /^age1[ac-hj-np-z02-9]{58}$/,
                    regexText: t('Enter a public age X25519 key.', 'Informe a chave pública age X25519.')},
                hint(t('Optional. Install age and provision the private identity first. Keep an offline copy. Only new backups are affected.',
                    'Opcional. Instale age e configure a identidade privada antes de ativar. Guarde uma cópia fora do cluster. Vale para novos backups.')),
                number('ss3-max-age-hours', t('Backup age warning (h)', 'Horas sem backup para alertar'), 0, 0, 87600),
                hint(t('During audits, check the latest backup of each VM and container in the catalog. Zero disables this check.',
                    'A auditoria verifica o último backup de cada VM e contêiner do catálogo. Zero desativa o aviso.')),
                {xtype: 'checkbox', name: 'ss3-notify', inputValue: 1, uncheckedValue: 0,
                    boxLabel: t('Send warnings through Proxmox notifications', 'Enviar alertas pelas notificações do Proxmox')},
                hint(t('Use the sufficit-s3 notification type. Scheduling is optional and local to the selected node.',
                    'Use o tipo de notificação sufficit-s3. O agendamento é opcional e vale apenas para o nó escolhido.')),
            ],
        };
    }

    function openPreferences(view) {
        const storage = view.pveSelNode.data.storage;
        const win = Ext.create('Proxmox.window.Edit', {
            title: preferencesTitle + ' · ' + Ext.htmlEncode(storage),
            url: '/api2/extjs/storage/' + encodeURIComponent(storage),
            method: 'PUT',
            width: 610,
            items: [preferences()],
            listeners: {destroy: () => {
                if (!view.destroyed && view.ss3Fields) view.ss3Fields.next = 0;
            }},
        });
        win.show();
        win.load();
    }

    // Atalhos de preenchimento no cadastro. Não fazem parte de storage.cfg.
    function providerField(panel) {
        const presets = {
            custom: [t('Custom S3', 'S3 personalizado'), '', '', 'https://s3.example.org'],
            mega: ['MEGA S4', 'https://s3.g.megas4.com', 'us-east-1'],
            google: ['Google Cloud Storage', 'https://storage.googleapis.com', 'southamerica-east1'],
            aws: ['Amazon S3', 'https://s3.us-east-1.amazonaws.com', 'us-east-1'],
            wasabi: ['Wasabi', 'https://s3.us-east-1.wasabisys.com', 'us-east-1'],
            r2: ['Cloudflare R2', '', 'auto', 'https://<account-id>.r2.cloudflarestorage.com'],
            minio: ['MinIO', '', 'us-east-1', 'https://minio.example.org:9000'],
        };
        return {
            xtype: 'proxmoxKVComboBox', itemId: 'ss3Provider', submitValue: false,
            fieldLabel: t('Provider', 'Provedor'), value: 'custom', editable: false,
            comboItems: Object.entries(presets).map(([id, values]) => [id, values[0]]),
            listeners: {
                select(field) {
                    const [, url, region, hint] = presets[field.getValue()];
                    const endpoint = panel.down('[name=ss3-endpoint]');
                    endpoint.setEmptyText(hint || url);
                    endpoint.setValue(url);
                    panel.down('[name=ss3-region]').setValue(region);
                    panel.down('[name=ss3-style]').setValue('path');
                },
            },
        };
    }

    Ext.define('PVE.storage.SufficitS3InputPanel', {
        extend: 'PVE.panel.StorageBase',
        type,
        initComponent: function () {
            const fixed = (suffix, label, hint) => ({
                xtype: 'textfield',
                name: 'ss3-' + suffix,
                fieldLabel: label,
                emptyText: hint,
                allowBlank: false,
                readOnly: !this.isCreate,
                submitValue: this.isCreate,
            });
            this.column1 = [
                fixed('endpoint', t('Endpoint', 'Endereço S3'), 'https://s3.example.org'),
                fixed('bucket', t('Bucket', 'Bucket S3'), 'backups'),
                fixed('prefix', t('Prefix', 'Prefixo'), 'proxmox/cluster-a'),
            ];
            this.column2 = [
                ...(this.isCreate ? [providerField(this)] : []),
                fixed('region', t('Region', 'Região'), 'us-east-1'),
                {
                    ...fixed('style', t('S3 URL', 'URL do S3'), ''),
                    xtype: 'proxmoxKVComboBox',
                    comboItems: [
                        ['path', t('Path style', 'Bucket no caminho')],
                        ['virtual', t('Virtual-hosted style', 'Bucket no domínio')],
                    ],
                    value: 'path',
                },
            ];
            this.extraTabs = [credentials(this), {...preferences(), title: preferencesTitle}, transfers(this.isCreate)];
            this.columnB = [{
                xtype: 'displayfield',
                fieldLabel: gettext('Content'),
                value: gettext('Backup') + ' (vzdump) · ' + label,
            }];
            // Ext JS resolve callParent via Function.caller, indisponível em modo estrito.
            PVE.panel.StorageBase.prototype.initComponent.call(this);
        },
        onGetValues: function (values) {
            if (this.isCreate) {
                values.content = 'backup';
                values.shared = 1;
            }
            return PVE.panel.StorageBase.prototype.onGetValues.call(this, values);
        },
    });
    register();
    Ext.onReady(register);

    // O widget nativo usa ponto decimal fixo em todos os idiomas.
    const separator = speedFormat.formatToParts(1).find(part => part.type === 'decimal').value;
    const decimal = value => value.replace(/(\d)\.(?=\d)/g, '$1' + separator);
    const size = bytes => decimal(Proxmox.Utils.format_size(bytes, true));
    const ratio = (used, total) => total > 0 ? Math.min(1, used / total) : 0;
    const usageText = (used, total) => decimal(Proxmox.Utils.render_size_usage(used, total, true));
    const remote = (used, total) => total > 0 ? usageText(used, total)
        : t('Total capacity not reported by S3', 'Total não informado pelo S3');
    const capacityURL = (node, storage) => '/nodes/' + encodeURIComponent(node) +
        '/storage/' + encodeURIComponent(storage) + '/sufficit-s3-capacity';
    const estimatedPlan = d => d.source === 'catalog'
        && Number.isFinite(d.plan_bytes) && d.plan_bytes > 0 && !d.quota_bytes
        && Number.isFinite(d.backup_bytes) && d.backup_bytes >= 0 ? d.plan_bytes : 0;
    const percentage = pct => pct > 0 && pct < 0.0001 ? '&lt;' + decimal('0.0001%')
        : decimal(pct.toFixed(pct > 0 && pct < 0.01 ? 4 : 2) + '%');

    function bindTreeUsage() {
        const tree = PVE.tree?.ResourceTree?.prototype;
        const column = tree?.columns?.find?.(c => c.xtype === 'treecolumn' && c.dataIndex === 'text');
        const resources = PVE.data?.ResourceStore;
        if (!resources || typeof column?.renderer !== 'function' || typeof tree.getToolTip !== 'function') return;

        const plans = new Map();
        const bars = new Map();
        const eligible = d => d.type === 'storage' && d.plugintype === type && d.storage && d.node
            && d.status === 'available' && d.maxdisk === 0 && Number.isFinite(d.disk) && d.disk >= 0;
        const updateBar = (id, used, total) => {
            const last = bars.get(id);
            if (total ? last?.total === total && last.used === used : !last) return;
            if (total) bars.set(id, {used, total});
            else bars.delete(id);
            // O PVE 9.3 não redesenha a linha quando diskuse permanece em -1.
            for (const panel of Ext.ComponentQuery.query('pveResourceTree')) {
                const row = panel.getStore().getNodeById(id);
                if (row && panel.rendered && panel.getView().getNode(row)) panel.getView().refreshNode(row);
            }
        };
        resources.on('load', (store, records, success) => {
            if (!success) return;
            // Uma consulta por storage compartilhado. Cada nó conserva seu próprio
            // uso do catálogo, sem somar cópias nem contar o disco do cache.
            const groups = new Map();
            for (const {data} of records) {
                if (!eligible(data)) continue;
                if (!groups.has(data.storage)) groups.set(data.storage, []);
                groups.get(data.storage).push(data);
            }
            for (const id of bars.keys()) {
                if (!eligible(store.getById(id)?.data ?? {})) updateBar(id, 0, 0);
            }
            for (const id of plans.keys()) if (!groups.has(id)) plans.delete(id);
            for (const [storage, rows] of groups) {
                const entry = plans.get(storage) ?? {total: 0, next: 0};
                plans.set(storage, entry);
                entry.rows = rows;
                for (const row of rows) updateBar(row.id, row.disk, entry.total);
                if (entry.next > Date.now()) continue;
                entry.next = Infinity;
                const node = (rows.find(r => r.node === Proxmox.NodeName) ?? rows[0]).node;
                const apply = total => {
                    if (plans.get(storage) !== entry) return;
                    entry.next = Date.now() + 30000;
                    entry.total = total;
                    for (const row of entry.rows) updateBar(row.id, row.disk, total);
                };
                Proxmox.Utils.API2Request({
                    url: capacityURL(node, storage), method: 'GET', autoErrorAlert: false,
                    success: ({result}) => apply(estimatedPlan(result.data)),
                    failure: () => apply(0),
                });
            }
        });

        const render = column.renderer;
        column.renderer = function (value, meta, record, ...args) {
            const info = record.data;
            const bar = eligible(info) && bars.get(info.id);
            if (!bar) return render.call(this, value, meta, record, ...args);
            // O renderer nativo lê disk/maxdisk no 9.2 e diskuse no 9.3.
            // A estimativa e o limite visual de 100% valem só para esta cópia.
            const data = {...info, disk: Math.min(bar.used, bar.total), maxdisk: bar.total,
                diskuse: ratio(bar.used, bar.total)};
            return (info.renderedText = render.call(this, value, meta, {data}, ...args));
        };
        const getTip = tree.getToolTip;
        tree.getToolTip = function (info) {
            const bar = eligible(info) && bars.get(info.id);
            if (!bar) return getTip.call(this, info);
            const tip = getTip.call(this, portuguese ? {...info, status: 'Disponível'} : info);
            const usage = t('{0} of {1} (estimated) · {2}', '{0} de {1} (estimativa) · {2}',
                size(bar.used), size(bar.total), percentage(bar.used / bar.total * 100));
            return (info.tip = [tip, usage].filter(Boolean).join('<br>'));
        };
    }
    bindTreeUsage();

    // O RRD grava total zero quando o provedor não informa a capacidade.
    // Use um campo local do gráfico para preservar as séries e as lacunas originais.
    function bindUsageChart(view, summary) {
        const chart = summary?.down?.('proxmoxRRDChart');
        if (!chart || chart.fields?.[0] !== 'total' || chart.fields[1] !== 'used') return () => {};
        const store = chart.getStore();
        const [totalSeries, usedSeries] = chart.getSeries();
        const displayField = 'ss3DisplayTotal';
        const legend = chart.getLegendStore();
        const axis = chart.getAxes().find(a => a.getPosition() === 'left');
        const originalMax = axis?.getMaximum();
        let plan;
        let peak = 0;
        let peakTotal;
        let manual = false;
        let adjusting = false;
        const updateScale = () => {
            const zoomed = totalSeries.getHidden() && peak > 0;
            if (zoomed) {
                // Reserve espaço acima da linha e arredonde o limite em bytes.
                const step = 10 ** Math.floor(Math.log10(peak));
                axis?.setMaximum(Math.ceil(1.5 * peak / step) * step);
            } else {
                axis?.setMaximum(originalMax);
            }
            let title = zoomed
                ? t('Usage (zoomed) · peak {0}', 'Uso ampliado · pico de {0}', size(peak))
                : gettext('Usage');
            const estimate = peakTotal === 0 && plan > 0;
            const reference = estimate ? plan : peakTotal;
            if (zoomed && Number.isFinite(reference) && reference > 0) {
                const pct = peak / reference * 100;
                const share = percentage(pct);
                title += estimate
                    ? t(' · {0} of estimated {1}', ' · {0} de {1} estimados', share, size(reference))
                    : t(' · {0} of {1}', ' · {0} de {1}', share, size(reference));
            } else if (plan && !zoomed) {
                title = t('{0} · estimated plan {1}', '{0} · plano estimado de {1}', title, size(plan));
            }
            chart.setTitle(title);
            chart.onDataChanged();
        };
        // A legenda nativa permite voltar à escala completa. A escolha do
        // usuário vale enquanto este painel estiver aberto, inclusive após recargas.
        view.mon(legend, 'update', (source, item, operation, fields) => {
            if (adjusting || chart.destroyed || chart.destroying || !fields?.includes('disabled')) return;
            manual = true;
            updateScale();
        });
        const render = () => {
            if (chart.destroyed || chart.destroying) return;
            peak = 0;
            peakTotal = undefined;
            let capacity = 0;
            store.each(record => {
                const total = record.get('total');
                const used = record.get('used');
                const valid = Number.isFinite(used) && used >= 0;
                const shown = plan && total === 0 && valid ? plan : total;
                if (plan) record.set(displayField, shown, { silent: true, dirty: false });
                if (valid && used >= peak) {
                    peak = used;
                    peakTotal = total;
                }
                if (Number.isFinite(shown)) capacity = Math.max(capacity, shown);
            });
            const zoom = peak > 0 && peak < capacity * 0.1;
            if (!manual && !usedSeries.getHidden() && zoom !== totalSeries.getHidden()) {
                adjusting = true;
                try {
                    totalSeries.setHidden(zoom);
                } finally {
                    adjusting = false;
                }
            }
            updateScale();
        };
        view.mon(store, 'load', render);
        return bytes => {
            if (chart.destroyed || chart.destroying || plan === bytes) return;
            plan = bytes;
            const field = plan ? displayField : 'total';
            const title = plan ? t('Capacity (estimated)', 'Capacidade (estimativa)') : t('Total size', 'Total');
            const used = t('Used size', 'Uso');
            chart.fields = [field, 'used'];
            chart.fieldTitles = [title, used];
            totalSeries.setYField(field);
            totalSeries.setTitle(title);
            usedSeries.setTitle(used);
            render();
        };
    }

    function addDetails(view) {
        const usage = view.getComponent('usage');
        usage.title = t('Remote capacity', 'Capacidade remota');
        usage.renderer = (used, total) => {
            if (!usage.ss3Plan || total > 0) return remote(used, total);
            const text = usageText(used, usage.ss3Plan);
            return used > 0 && used / usage.ss3Plan < 0.0001
                ? text.replace(/^[^%]+%/, '&lt;' + decimal('0.01%')) : text;
        };
        usage.calculate = (used, total) => ratio(used, total || usage.ss3Plan);
        view.setHeight(view.getHeight() + 130);
        const summary = view.up('pveStorageSummary');
        if (summary && Ext.state.Manager.get('GuiCap')?.storage?.['Datastore.Allocate']) {
            const bar = summary.getDockedItems('toolbar[dock="top"]')[0];
            if (bar && !bar.getComponent('ss3Settings')) {
                bar.insert(0, {
                    itemId: 'ss3Settings', iconCls: 'fa fa-cog', text: preferencesTitle,
                    handler: () => openPreferences(view),
                });
            }
        }
        const row = (title, printBar = false) => view.add({xtype: 'pmxInfoWidget', title, printBar});
        const fields = {
            setPlan: bindUsageChart(view, summary),
            index: row(t('Backup index', 'Índice de backups')),
            backups: row(t('Backups in S3 prefix', 'Backups no prefixo S3')),
            disk: row(t('Local cache disk', 'Disco do cache local'), true),
            cache: row(t('S3 cache on this node', 'Cache S3 no nó')),
            available: row(t('Available for jobs', 'Disponível para tarefas')),
            next: 0,
        };
        fields.index.updateValue(t('Checking…', 'Consultando…'));
        fields.backups.updateValue(t('Checking…', 'Consultando…'));
        return fields;
    }

    function setCapacity(view, fields, source, plan) {
        const usage = view.getComponent('usage');
        usage.ss3Plan = plan;
        usage.title = source === 'quota' ? t('Configured prefix quota', 'Cota configurada do prefixo')
            : plan ? t('Backups / estimated plan', 'Backups / plano estimado')
            : t('Remote capacity', 'Capacidade remota');
        usage.setPrintBar(view.getRecordValue('total') > 0 || !!plan);
        usage.lastText = undefined;
        view.updateField(usage);
        fields.setPlan(plan);
    }

    function refresh(view) {
        const fields = view.ss3Fields ??= addDetails(view);
        const usage = view.getComponent('usage');
        usage.setPrintBar(view.getRecordValue('total') > 0 || !!usage.ss3Plan);
        if (fields.next > Date.now()) return;
        fields.next = Date.now() + 30000;
        const {node, storage} = view.pveSelNode.data;
        Proxmox.Utils.API2Request({
            url: capacityURL(node, storage),
            method: 'GET',
            autoErrorAlert: false,
            success: ({result}) => {
                if (view.destroyed || view.destroying) return;
                const d = result.data;
                const plan = estimatedPlan(d);
                setCapacity(view, fields, d.source, plan);
                fields.index.updateValue(d.indexed_at > 0
                    ? t('Updated on {0}', 'Atualizado em {0}', timestamp(d.indexed_at))
                    : t('Waiting for the backup index', 'Aguardando leitura do índice'));
                if (d.backup_bytes === undefined) {
                    fields.backups.updateValue('—');
                } else {
                    const used = size(d.backup_bytes);
                    const volume = d.quota_bytes
                        ? t('{0} of {1}', '{0} de {1}', used, size(d.quota_bytes)) : used;
                    const count = Number(d.backups);
                    fields.backups.updateValue(volume + ' · ' + count + ' ' + ngettext('backup', 'backups', count));
                }
                fields.disk.updateValue(usageText(d.cache_used, d.cache_total),
                    ratio(d.cache_used, d.cache_total));
                const warn = d.cache_free < d.cache_warn_bytes;
                fields.cache.setIconCls(warn ? 'fa fa-exclamation-triangle' : '');
                fields.cache.updateValue((warn ? t('Low space · ', 'Espaço baixo · ') : '') +
                    t('{0} in files · {1} free on disk', '{0} em arquivos · {1} livres no disco',
                        size(d.cache_files), size(d.cache_free)));
                fields.available.updateValue(d.cache_available == null ? '—' :
                    t('{0} free · {1} reserved · {2} safety margin',
                        '{0} livres · {1} reservados · margem de {2}',
                        size(d.cache_available), size(d.cache_reserved), size(d.cache_reserve_bytes)));
            },
            failure: () => {
                if (view.destroyed || view.destroying) return;
                setCapacity(view, fields, 'unknown', 0);
                fields.cache.setIconCls('');
                for (const field of [fields.index, fields.backups, fields.disk, fields.cache, fields.available]) {
                    field.updateValue(t('Unavailable', 'Indisponível'), 0);
                }
            },
        });
    }

    const duration = seconds => {
        const n = Math.max(0, Math.ceil(seconds));
        if (n < 60) return n + ' s';
        if (n < 3600) return Math.floor(n / 60) + ' min ' + (n % 60) + ' s';
        return Math.floor(n / 3600) + ' h ' + Math.floor(n % 3600 / 60) + ' min';
    };

    function transferPanel(node, storage) {
        const url = '/nodes/' + encodeURIComponent(node) + '/storage/' + encodeURIComponent(storage) + '/sufficit-s3-maintenance';
        const esc = v => Ext.htmlEncode(String(v));
        const stages = {
            check: t('Preparing', 'Preparando'),
            hash: t('Computing SHA-256', 'Calculando SHA-256'),
            encrypt: t('Encrypting', 'Criptografando'),
            decrypt: t('Decrypting', 'Descriptografando'),
            upload: t('Uploading', 'Enviando'),
            download: t('Downloading', 'Baixando'),
            verify: t('Verifying', 'Verificando'),
        };
        function projection(f) {
            if (!f?.limit) return t('No capacity estimate available', 'Sem estimativa de capacidade disponível');
            const label = f.estimated ? t('Estimated plan', 'Plano estimado') : t('Quota', 'Cota');
            let value = t('Waiting for at least three days of usage data', 'Aguardando pelo menos três dias de medições');
            if (f.days === 0) value = t('Limit reached', 'Limite atingido');
            else if (f.growing === false) value = t('No net growth in this period', 'Sem crescimento líquido no período');
            else if (f.days > 0) value = t('About {0} days left at {1}/day', 'Cerca de {0} dias restantes a {1}/dia',
                f.days.toLocaleString(locale), size(f.bytes_day));
            return [label + ' · ' + size(f.limit), value, t('Days measured · {0}', 'Dias medidos · {0}', f.samples)].join('  ·  ');
        }
        function live(d) {
            const pct = d.size ? Math.max(0, Math.min(100, Math.floor(d.done * 100 / d.size))) : 0;
            const details = [stages[d.stage] || ''];
            const network = ['upload','download'].includes(d.stage);
            if (network || d.stage === 'hash') details.push(pct + '%', size(d.done) + ' / ' + size(d.size));
            if (network && d.speed) details.push(size(d.speed) + '/s',
                t('Remaining {0}', 'Restam {0}', duration((d.size - d.done) / d.speed)));
            if (d.retries) details.push(t('Retries · {0}', 'Repetições · {0}', d.retries));
            return '<div style="margin:10px 0 16px;overflow-wrap:anywhere"><b>' + esc(d.name) + '</b><br>' +
                esc(details.join(' · ')) + (network || d.stage === 'hash' ?
                '<progress style="display:block;width:100%;height:12px;margin-top:4px" max="100" value="' +
                pct + '" aria-label="' + esc(stages[d.stage]) + '"></progress>' : '') + '</div>';
        }
        function history(rows) {
            if (!rows?.length) return esc(t('No transfers recorded on this node yet.', 'Nenhuma transferência registrada neste nó.'));
            const headers = [t('Started', 'Início'), t('File', 'Arquivo'), t('Result', 'Resultado'),
                t('Transferred', 'Transferido'), t('Average', 'Média'), t('Duration', 'Duração'), t('Retries', 'Repetições')];
            const cell = (value, i, tag) => '<' + tag + ' style="padding:8px 6px;border-bottom:1px solid #8884;' +
                (i === 1 ? 'width:36%;overflow-wrap:anywhere;' : '') + 'text-align:' +
                (i < 3 ? 'left' : 'right') + '">' + esc(value) + '</' + tag + '>';
            const records = rows.map(d => {
                const direction = d.direction === 'download' ? t('Download', 'Recebimento') :
                    d.retry ? t('Resumed upload', 'Reenvio') : t('Upload', 'Envio');
                let state = d.state === 'ok' ? 'OK' : d.state === 'failed' ? t('Failed', 'Falha') : t('Interrupted', 'Interrompida');
                if (d.error) state += ' · ' + ({local: t('Local validation or I/O', 'Validação ou disco'),
                    network: t('Network', 'Rede')}[d.error] || d.error);
                const values = [timestamp(d.started), d.name, state, size(d.transferred),
                    d.speed ? size(d.speed) + '/s' : '—', duration(d.seconds), d.retries];
                return '<tr>' + values.map((v, i) => i === 1 ?
                    '<td style="padding:8px 6px;overflow-wrap:anywhere;border-bottom:1px solid #8884"><b>' +
                    esc(direction + (d.encrypted ? ' · age' : '')) + '</b><br>' + esc(v) + '</td>' : cell(v, i, 'td')).join('') + '</tr>';
            });
            return '<table style="width:100%;border-collapse:collapse"><thead><tr>' +
                headers.map((v, i) => cell(v, i, 'th')).join('') + '</tr></thead><tbody>' + records.join('') + '</tbody></table>';
        }
        function update(p) {
            if (p.destroyed || p.reading) return;
            clearTimeout(p.timer);
            p.reading = true;
            function next(ms) {
                p.reading = false;
                p.timer = setTimeout(() => update(p), ms);
            }
            Proxmox.Utils.API2Request({
                url, method: 'GET', autoErrorAlert: false,
                success: r => {
                    if (p.destroyed) return;
                    const data = r.result.data;
                    const active = [...(data.uploads || []), ...(data.downloads || [])];
                    p.down('#transferNode').setText(esc([node, data.provider].filter(Boolean).join(' · ')));
                    p.down('#runs').setHtml(active.map(live).join('') ||
                        esc(t('No transfers in progress', 'Nenhuma transferência em andamento')));
                    p.down('#projection').setHtml(esc(projection(data.forecast)));
                    const key = JSON.stringify(data.history);
                    if (key !== p.renderedHistory) {
                        p.down('#history').setHtml(history(data.history));
                        p.renderedHistory = key;
                    }
                    next(active.length ? 2500 : 12000);
                },
                failure: () => {
                    if (p.destroyed) return;
                    p.down('#runs').setHtml(esc(t('Update failed', 'Falha ao atualizar')));
                    next(15000);
                },
            });
        }
        const heading = title => ({xtype: 'component', html: '<b>' + esc(title) + '</b>',
            margin: '12 0 8 0', style: 'border-bottom:1px solid #8885;padding-bottom:6px'});
        return {
            xtype: 'panel', itemId: 'ss3Transfers', title: t('Transfers', 'Transferências'),
            iconCls: 'fa fa-exchange', scrollable: true, bodyPadding: '4 16 16', layout: 'anchor',
            tbar: [{xtype:'button', text:gettext('Refresh'), iconCls:'fa fa-refresh',
                handler:b => update(b.up('#ss3Transfers'))}, '->', {xtype:'tbtext', itemId:'transferNode', text:esc(node)}],
            listeners: {afterrender: update, destroy: p => clearTimeout(p.timer)},
            items: [
                heading(t('In progress', 'Em andamento')), {xtype:'component', itemId:'runs'},
                heading(t('Capacity forecast', 'Previsão de capacidade')), {xtype:'component', itemId:'projection'},
                heading(t('Transfer history', 'Histórico de transferências')),
                {xtype:'component', html:esc(t('Last 100 transfers on this node. Confirm publication in Backups.',
                    'Últimas 100 transferências neste nó. Confira a publicação na aba Backups.'))},
                {xtype:'component', itemId:'history', margin:'8 0', anchor:'100%'},
            ],
        };
    }

    // O navegador do PVE destrói o painel ao trocar de aba. Um worker continua
    // no nó e o painel só lê o progresso enquanto estiver aberto.
    function maintenance(node, storage) {
        const base = '/nodes/' + encodeURIComponent(node) + '/storage/' + encodeURIComponent(storage);
        const url = base + '/sufficit-s3-maintenance';
        const esc = value => Ext.htmlEncode(String(value));
        const text = (panel, id, value) => panel.down('#' + id).setHtml(esc(value));
        const line = itemId => ({xtype: 'component', itemId, margin: '6 0', style: 'line-height:1.5;overflow-wrap:anywhere'});
        const section = title => ({xtype: 'component', html: '<b>' + esc(title) + '</b>',
            margin: '14 0 6 0', style: 'border-bottom:1px solid #8885;padding-bottom:5px'});
        const button = (label, icon, fn, options = {}) => ({
            xtype: 'button', text: label, iconCls: 'fa fa-' + icon, margin: '2 8 2 0',
            handler: b => fn(b.up('#ss3Maintenance')), ...options,
        });
        const reason = code => ({
            checksum: t('Checksum mismatch', 'SHA-256 divergente'),
            'low-cache': t('Low cache space', 'Pouco espaço no cache'),
            overdue: t('Overdue backup', 'Backup atrasado'),
            empty: t('Empty catalog', 'Catálogo vazio'),
            unindexed: t('Unindexed object', 'Objeto sem índice correspondente'),
        })[code] || code;
        const select = (id, placeholder) => ({
            xtype: 'combo', itemId: id, queryMode: 'local', displayField: 'label', valueField: 'key',
            forceSelection: true, editable: true, anyMatch: true, emptyText: placeholder, width: '100%',
            store: {fields: ['key', 'label', 'name', 'job', 'upload'], data: []},
        });
        function fill(panel, id, records) {
            const combo = panel.down('#' + id);
            const old = combo.getValue();
            combo.getStore().loadData(records);
            combo.setValue(records.some(r => r.key === old) ? old : null);
        }
        function render(panel, data) {
            const a = data.report || {};
            const opts = [];
            if (data.full) opts.push('SHA-256');
            if (data.orphans) opts.push(t('orphans', 'órfãos'));
            text(panel, 'schedule', data.scheduled
                ? t('Daily at 03:43 on {0}', 'Diariamente às 03h43 em {0}', node) + (opts.length ? ' · ' + opts.join(', ') : '')
                : t('Daily audit disabled on {0}', 'Auditoria diária desativada em {0}', node));
            panel.down('#disableDaily').setDisabled(!data.scheduled);
            if (!panel.settingsLoaded) {
                panel.down('#full').setValue(!!data.full);
                panel.down('#orphans').setValue(!!data.orphans);
                panel.settingsLoaded = true;
            }
            const counts = a.finished ? [
                timestamp(a.finished), a.ok ? 'OK' : t('Review required', 'Requer revisão'),
                t('{0} checked', '{0} conferidos', a.checked), t('{0} errors', '{0} erros', a.errors),
                a.full ? t('{0} verified by SHA-256', '{0} verificados por SHA-256', size(a.verified_bytes)) : t('Metadata', 'Metadados'),
                a.orphan_scan === 'finished' ? t('{0} candidates · {1} recent', '{0} candidatos · {1} recentes', a.candidates, a.recent)
                    : a.orphan_scan === 'incomplete' ? t('Incomplete scan', 'Busca incompleta') : t('Orphans not checked', 'Órfãos não verificados'),
            ].join(' · ') : a.started ? t('Audit without final result', 'Auditoria sem resultado final')
                : t('No local audit report', 'Nenhuma auditoria neste nó');
            text(panel, 'auditResult', counts);
            const details = a.details || [];
            panel.down('#issues').setHtml(details.map(d => esc(reason(d.code) + (d.name ? ' · ' + d.name : ''))).join('<br>'));
            const candidates = details.filter(d => d.code === 'unindexed' && a.finished && !a.errors && a.orphan_scan === 'finished');
            fill(panel, 'candidate', candidates.map(d => ({...d, key:d.upload + d.name, label:d.name + ' · ' + d.upload})));
            panel.down('#recover').setDisabled(!candidates.length);
            fill(panel, 'pending', data.pending.map(d => ({...d, key:d.job + d.name,
                label:d.name + ' · ' + size(d.size) + ' · ' + (d.uploaded ? t('Uploaded', 'Enviado')
                    : t('{0} parts', '{0} partes', d.parts)) + ' · ' + d.job.slice(0,8)})));
            panel.down('#retry').setDisabled(!data.pending.length);
            text(panel, 'pendingCount', t('{0} pending on {1}', '{0} pendentes em {1}', data.pending.length, node));
            const progress = data.downloads.map(d => {
                if (d.stage === 'decrypt') return esc(d.name + ' · ' + t('Decrypting', 'Descriptografando'));
                if (d.stage === 'verify') return esc(d.name + ' · ' + t('Checking SHA-256', 'Conferindo SHA-256'));
                const eta = d.speed > 0 ? t('About {0} s left', 'Cerca de {0} s restantes', Math.ceil((d.size - d.done) / d.speed)) : '—';
                return esc([d.name, Math.floor(d.done * 100 / d.size) + '%', size(d.done) + ' / ' + size(d.size),
                    size(d.speed) + '/s', eta].join(' · '));
            });
            panel.down('#progress').setHtml(progress.join('<br>'));
        }
        function refresh(panel) {
            if (panel.destroyed || panel.loadingStatus) return;
            panel.loadingStatus = true;
            Proxmox.Utils.API2Request({
                url, method: 'GET', autoErrorAlert: false,
                success: r => {
                    if (panel.destroyed) return;
                    panel.loadingStatus = false;
                    render(panel, r.result.data);
                    text(panel, 'statusError', '');
                    if (r.result.data.downloads.length || panel.running) poll(panel);
                },
                failure: () => {
                    if (panel.destroyed) return;
                    panel.loadingStatus = false;
                    text(panel, 'statusError', t('Could not refresh maintenance data', 'Falha ao atualizar a manutenção'));
                },
            });
        }
        function trackPreparation(panel, upid, finish) {
            if (panel.destroyed) return;
            Proxmox.Utils.API2Request({
                url: '/nodes/' + encodeURIComponent(node) + '/tasks/' + encodeURIComponent(upid) + '/status',
                method: 'GET', autoErrorAlert: false,
                success: r => {
                    if (panel.destroyed) return;
                    const task = r.result.data;
                    if (task.status === 'running') {
                        panel.taskTimer = setTimeout(() => trackPreparation(panel, upid, finish), 2500);
                        return;
                    }
                    text(panel, 'prepareResult', task.exitstatus === 'OK'
                        ? t('Backup verified in the local cache', 'Backup verificado no cache local')
                        : t('Preparation failed. Check the task log.', 'Falha ao preparar. Consulte o registro da tarefa.'));
                    finish();
                },
                failure: () => {
                    if (panel.destroyed) return;
                    text(panel, 'prepareResult', t('Check the task status on {0}.', 'Confira o estado da tarefa em {0}.', node));
                    finish();
                },
            });
        }
        function poll(panel) {
            clearTimeout(panel.timer);
            panel.timer = setTimeout(() => refresh(panel), 2500);
        }
        function run(panel, operation, args, message) {
            if (panel.running) return;
            Ext.Msg.confirm(t('Confirm operation', 'Confirmar operação'), esc(message), answer => {
                if (answer !== 'yes' || panel.destroyed || panel.running) return;
                panel.running = true;
                const finish = () => {
                    panel.running = false;
                    if (!panel.destroyed) {
                        panel.settingsLoaded = false;
                        refresh(panel);
                    }
                };
                Proxmox.Utils.API2Request({
                    url, method: 'POST', params: {operation, ...args},
                    failure: res => {
                        finish();
                        Ext.Msg.alert(gettext('Error'), esc(res.result?.message || res.statusText));
                    },
                    success: res => {
                        if (panel.destroyed) return;
                        poll(panel);
                        if (operation === 'prepare') {
                            text(panel, 'prepareResult', t('Preparing {0}…', 'Preparando {0}…', args.name));
                            trackPreparation(panel, res.result.data, finish);
                            return;
                        }
                        const task = Ext.create('Proxmox.window.TaskViewer', {upid: res.result.data,
                            listeners: {destroy: finish}});
                        task.show();
                    },
                });
            });
        }
        function audit(panel, op) {
            const full = panel.down('#full').getValue() ? 1 : 0;
            const orphans = panel.down('#orphans').getValue() ? 1 : 0;
            const prompt = op === 'audit' ? t('Audit {0} now?', 'Auditar {0} agora?', storage)
                : t('Schedule daily on {0} only? Use one node per storage.', 'Agendar diariamente em {0}? Use um único nó por armazenamento.', node);
            run(panel, op, {full, orphans}, prompt + (full ? t(' This reads every backup in full.', ' Essa opção lê todos os backups por inteiro.') : ''));
        }
        function selected(panel, id, op, prompt) {
            const item = panel.down('#' + id).getSelection()?.data;
            if (!item) return Ext.Msg.alert(label, t('Select a file first.', 'Selecione um arquivo.'));
            const args = {name:item.name};
            if (op === 'retry') args.job = item.job;
            if (op === 'recover') args.upload = item.upload;
            run(panel, op, args, prompt + ' ' + item.name);
        }
        function catalog(panel) {
            const control = panel.down('#loadCatalog');
            control.setDisabled(true);
            Proxmox.Utils.API2Request({
                url: base + '/content', method: 'GET', params: {content:'backup'}, timeout: 95000,
                success: r => {
                    if (panel.destroyed) return;
                    control.setDisabled(false);
                    const rows = r.result.data.map(d => ({name:d.volid.split(':backup/')[1], key:d.volid,
                        label:d.volid.split(':backup/')[1] + ' · ' + size(d.size)})).filter(d => d.name);
                    fill(panel, 'dumps', rows);
                    panel.down('#prepare').setDisabled(!rows.length);
                    if (!rows.length) Ext.Msg.alert(label, t('No backups found', 'Nenhum backup encontrado'));
                },
                failure: () => {
                    if (!panel.destroyed) control.setDisabled(false);
                    Ext.Msg.alert(label, t('Could not load backups', 'Falha ao carregar backups'));
                },
            });
        }
        return {
            xtype: 'panel', itemId:'ss3Maintenance', title: t('Maintenance', 'Manutenção'),
            iconCls: 'fa fa-wrench', scrollable: true, bodyPadding: '4 16 16 16',
            layout: 'anchor', listeners: {afterrender: refresh, destroy: p => {clearTimeout(p.timer); clearTimeout(p.taskTimer);}},
            tbar: [button(gettext('Refresh'), 'refresh', refresh), '->', {xtype:'tbtext', text:esc(storage + ' · ' + node)}],
            items: [
                line('statusError'),
                section(t('Backup audit', 'Auditoria de backups')),
                line('auditResult'), {...line('issues'), maxHeight: 105, scrollable:true},
                {xtype:'checkbox', itemId:'full', boxLabel:t('Verify full contents (SHA-256)', 'Verificar conteúdo integral (SHA-256)')},
                {xtype:'checkbox', itemId:'orphans', boxLabel:t('Find unindexed objects older than 24 hours', 'Procurar objetos sem índice com mais de 24 horas')},
                button(t('Audit now', 'Auditar agora'), 'check', p => audit(p, 'audit')),
                button(t('Set daily audit', 'Agendar auditoria diária'), 'clock-o', p => audit(p, 'audit-on')),
                button(t('Disable schedule', 'Desativar agenda'), 'ban', p => run(p, 'audit-off', {},
                    t('Disable the schedule on {0}?', 'Desativar a agenda em {0}?', node)), {itemId:'disableDaily', disabled:true}),
                line('schedule'),
                section(t('Prepare restore', 'Preparar restauração')),
                select('dumps', t('Load backups and select a file', 'Carregue os backups e selecione um arquivo')),
                button(t('Load backups', 'Carregar backups'), 'list', catalog, {itemId:'loadCatalog'}),
                button(t('Prepare in cache', 'Preparar no cache'), 'download', p => selected(p, 'dumps', 'prepare',
                    t('Download and verify in the cache on {0}?', 'Baixar e conferir no cache de {0}?', node)), {itemId:'prepare', disabled:true}),
                line('prepareResult'), line('progress'),
                section(t('Pending uploads', 'Envios pendentes')),
                line('pendingCount'), select('pending', t('Select a local upload', 'Selecione um envio local')),
                button(t('Retry upload', 'Retomar envio'), 'upload', p => selected(p, 'pending', 'retry',
                    t('Resume upload and keep the local copy?', 'Retomar o envio e preservar a cópia local?')), {itemId:'retry', disabled:true}),
                section(t('Recover a missing index', 'Recuperar índice ausente')),
                select('candidate', t('Select an audit candidate', 'Selecione um candidato da auditoria')),
                button(t('Recover index', 'Recuperar índice'), 'shield', p => selected(p, 'candidate', 'recover',
                    t('Read the full file and create a protected index without the old notes?', 'Ler o arquivo inteiro e criar um índice protegido, sem as notas antigas?')), {itemId:'recover', disabled:true}),
            ],
        };
    }

    const browser = PVE.storage.Browser?.prototype;
    if (browser?.insertNodes) {
        const original = browser.insertNodes;
        browser.insertNodes = function(items) {
            if (items.some(item => item.itemId === 'contentBackup' && item.pluginType === type) &&
                Ext.state.Manager.get('GuiCap')?.storage?.['Datastore.Allocate']) {
                const {node, storage} = this.pveSelNode.data;
                items.push(transferPanel(node, storage), maintenance(node, storage));
            }
            return original.call(this, items);
        };
    }

    const proto = PVE.storage.StatusView.prototype;
    const update = proto.updateValues;
    proto.updateValues = function (store, records, success) {
        if (success && this.getRecordValue('type') === type) refresh(this);
        return update.call(this, store, records, success);
    };
})();
