// SPDX-License-Identifier: MIT-0
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('ui/sufficit-s3.js', 'utf8');

function exercise(defaultLang, pt) {
    const storageSchema = {};
    let panel;
    let ready;
    const menu = {items: {items: []}, add(item) {this.items.items.push(item)}};
    let opened;
    const view = {
        query: () => [{text: pt ? 'Adicionar' : 'Add', menu}],
        createStorageEditWindow: type => {opened = type},
    };
    class StatusView {
        getRecordValue(key) { return key === 'type' ? this.type : 0; }
        updateValues() { this.updated = true; }
        getHeight() { return 230; }
        setHeight(h) { this.height = h; }
        up() { return this.summary; }
        mon(store, event, handler) {
            assert.ok(['load', 'update'].includes(event));
            store[event] = handler;
        }
        add(options) { return {...options, setIconCls(icon){this.icon = icon}, updateValue(text) {this.text = text}}; }
        getComponent() {return this.usage}
        updateField(field) {field.text = field.renderer(0, 0)}
    }
    let data = {source: 'catalog', indexed_at: 1780000000, plan_bytes: 3000000000000,
        backup_bytes: 12, backups: 2, cache_total: 200, cache_used: 30, cache_free: 170, cache_files: 9};
    let canAllocate = false;
    const resources = {
        on(event, fn) {assert.equal(event, 'load'); this.load = fn},
        getById(id) {return this.rows.find(r => r.data.id === id)},
    };
    const column = {xtype: 'treecolumn', dataIndex: 'text',
        renderer(value, meta, {data}) {return [data.disk / data.maxdisk, data.diskuse]}};
    class ResourceTree {
        getToolTip(info) {return info.status}
    }
    ResourceTree.prototype.columns = [column];
    const redraws = [];
    const tree = {rendered: true, getStore: () => ({getNodeById: id => resources.getById(id)}),
        getView: () => ({getNode: row => row, refreshNode: row => redraws.push(row.data.id)})};
    const context = {
        PVE: { Utils: { storageSchema }, storage: {StatusView},
            data: {ResourceStore: resources}, tree: {ResourceTree},
            panel: {StorageBase: {prototype: {initComponent() {}, onGetValues(v) {return v}}}} },
        Proxmox: {defaultLang, Utils: {
            format_size: v => String(v),
            render_size_usage: (v, max) => v + '/' + max,
            API2Request(opts) {
                assert.equal(opts.url, '/nodes/alpha/storage/mega-s4/sufficit-s3-capacity');
                opts.success({result: {data}});
            },
        }},
        Ext: {
            String: {format: (message, ...values) => message.replace(/\{(\d+)\}/g, (_, n) => values[n])},
            htmlEncode: value => value.replaceAll('<', '&lt;'),
            ClassManager: {get: () => panel},
            ComponentQuery: {query: name => name === 'pveResourceTree' ? [tree] : [view]},
            state: {Manager: {get: () => ({storage: {'Datastore.Allocate': canAllocate}})}},
            onReady(fn) { ready = fn },
            define(name, spec) { assert.equal(name, 'PVE.storage.SufficitS3InputPanel'); panel = spec; } },
        gettext: v => pt && v === 'Add' ? 'Adicionar' : v,
        ngettext: (one, many, count) => count === 1 ? one : many,
    };
    vm.runInNewContext(source, context);
    vm.runInNewContext(source, context);
    ready();
    const requests = [];
    const api = context.Proxmox.Utils.API2Request;
    context.Proxmox.Utils.API2Request = opts => requests.push(opts);
    const row = {data: {type: 'storage', status: 'available', plugintype: 'sufficits3', node: 'alpha',
        id: 'storage/alpha/mega-s4', storage: 'mega-s4', disk: 76843754, diskuse: -1, maxdisk: 0}};
    const second = {data: {...row.data, id: 'storage/beta/mega-s4', node: 'beta', disk: 1.5e12}};
    const local = {data: {...row.data, id: 'local', storage: 'local', plugintype: 'dir'}};
    const reload = (...rows) => {
        resources.rows = rows;
        resources.load(resources, rows, true);
    };
    const draw = r => column.renderer(null, {}, r);
    const tip = () => ResourceTree.prototype.getToolTip(row.data);
    const answer = patch => requests.shift().success({result: {data: {...data, ...patch}}});
    reload(local, row, second);
    reload(row, second);
    assert.equal(requests.length, 1);
    assert.equal(requests[0].url, '/nodes/alpha/storage/mega-s4/sufficit-s3-capacity');
    assert.equal(tip(), 'available');
    answer({backup_bytes: row.data.disk});
    assert.deepEqual(redraws, [row.data.id, second.data.id]);
    assert.deepEqual(draw(row), [76843754 / 3e12, 76843754 / 3e12]);
    assert.deepEqual(draw(second), [0.5, 0.5]);
    assert.deepEqual(draw(local), [Infinity, -1]);
    assert.equal(row.data.maxdisk, 0);
    assert.equal(row.data.diskuse, -1);
    assert.match(tip(), pt ? /Disponível.*76843754 de 3000000000000 .*estimativa.*0,0026%/
        : /available.*76843754 of 3000000000000 .*estimated.*0[.,]0026%/);
    assert.equal(row.data.status, 'available');
    for (const [disk, fraction] of [[0, 0], [1, 1 / 3e12], [3.6e12, 1]]) {
        row.data.disk = disk;
        reload(row);
        assert.deepEqual(draw(row), [fraction, fraction]);
        assert.match(tip(), disk === 0 ? /0[.,]00%/ : disk === 1 ? /&lt;0[.,]0001%/ : /120[.,]00%/);
    }
    assert.equal(requests.length, 0);
    const native = {data: {...row.data, disk: 5, maxdisk: 20, diskuse: 0.25}};
    reload(native);
    assert.deepEqual(draw(native), [0.25, 0.25]);
    reload({data: {...row.data, status: 'unknown'}}, local);
    assert.equal(requests.length, 0);
    for (const patch of [{plan_bytes: undefined}, {quota_bytes: 10}, {source: 'quota'},
        {source: 'unknown'}, {plan_bytes: 0}, {backup_bytes: undefined}, null]) {
        reload(row);
        if (patch) answer(patch);
        else requests.shift().failure();
        assert.equal(tip(), 'available');
        reload();
    }
    reload(row);
    reload();
    answer({});
    assert.equal(tip(), 'available');
    context.Proxmox.Utils.API2Request = api;
    assert.equal(menu.items.items.length, 1);
    assert.equal(menu.items.items[0].text, 'S3 Compatible');
    assert.equal(storageSchema.sufficits3.name, 'S3 Compatible');
    menu.items.items[0].handler();
    assert.equal(opened, 'sufficits3');
    assert.equal(storageSchema.sufficits3.backups, true);
    for (const isCreate of [true, false]) {
        const form = {isCreate, callParent: args => args?.[0]};
        panel.initComponent.call(form);
        assert.equal(form.columnB[0].value, 'Backup (vzdump) · S3 Compatible');
        const controls = [...form.column1, ...form.column2];
        const targetFields = controls.filter(field => field.name);
        assert.equal(targetFields.length, 5);
        assert.ok(targetFields.every(field => field.submitValue === isCreate));
        const provider = controls.find(field => field.itemId === 'ss3Provider');
        assert.equal(!!provider, isCreate);
        if (provider) {
            assert.equal(provider.submitValue, false);
            assert.equal(provider.fieldLabel, pt ? 'Provedor' : 'Provider');
            const selected = {};
            form.down = selector => ({
                setValue(v) {selected[selector] = v},
                setEmptyText(v) {selected.hint = v},
            });
            for (const [id, endpoint, region] of [
                ['mega', 'https://s3.g.megas4.com', 'us-east-1'],
                ['google', 'https://storage.googleapis.com', 'southamerica-east1'],
                ['aws', 'https://s3.us-east-1.amazonaws.com', 'us-east-1'],
                ['wasabi', 'https://s3.us-east-1.wasabisys.com', 'us-east-1'],
                ['minio', '', 'us-east-1'], ['r2', '', 'auto'], ['custom', '', ''],
            ]) {
                provider.listeners.select({getValue: () => id});
                assert.equal(selected['[name=ss3-endpoint]'], endpoint);
                assert.equal(selected['[name=ss3-region]'], region);
                assert.equal(selected['[name=ss3-style]'], 'path');
                assert.equal(Object.keys(selected).length, 4);
            }
        }
        const values = panel.onGetValues.call(form, {});
        const [credentials, pref, network] = form.extraTabs;
        assert.equal(network.title, pt ? 'Rede e alertas' : 'Network and alerts');
        const field = name => network.items.find(item => item.name === 'ss3-' + name);
        assert.equal(field('age-recipient').deleteEmpty, !isCreate);
        assert.equal(field('age-recipient').regex.test('AGE-SECRET-KEY-1'), false);
        assert.equal(field('upload-mbps').value, 0);
        assert.equal(field('upload-workers').minValue, 1);
        assert.equal(field('upload-workers').value, 3);
        assert.equal(field('upload-workers').maxValue, 8);
        assert.equal(field('max-age-hours').value, 0);
        assert.equal(field('notify').uncheckedValue, 0);
        assert.equal(credentials.title, pt ? 'Credenciais' : 'Credentials');
        assert.equal(form.column1[2].fieldLabel, pt ? 'Prefixo' : 'Prefix');
        assert.equal(targetFields.find(field => field.name === 'ss3-region').fieldLabel, pt ? 'Região' : 'Region');
        const fields = credentials.items.filter(item => item.name);
        assert.equal(fields.length, 2);
        assert.equal(fields[0].fieldLabel, pt ? 'ID da chave de acesso' : 'Access Key ID');
        assert.equal(fields[1].fieldLabel, pt ? 'Chave secreta' : 'Secret Access Key');
        assert.ok(fields.every(field => field.inputType === 'password' && !field.value));
        assert.equal(credentials.items.find(item => item.itemId === 'savedKey').hidden, isCreate);
        assert.deepEqual(Object.keys(credentials.onGetValues({'ss3-access-key':'', 'ss3-secret-key':''})), []);
        const pair = {'ss3-access-key':'test', 'ss3-secret-key':'dummy'};
        assert.deepEqual({...credentials.onGetValues({...pair, extra: 'ignored'})}, pair);
        assert.equal(credentials.items.find(item => item.itemId === 'testConnection').text, pt ? 'Testar conexão' : 'Test Connection');
        assert.equal(pref.title, pt ? 'Preferências S3' : 'S3 Preferences');
        assert.equal(pref.items.filter(item => item.name).length, 7);
        assert.equal(pref.items.find(item => item.name === 'ss3-plan-gb').fieldLabel,
            pt ? 'Plano estimado (GB)' : 'Estimated plan size (GB)');
        if (!isCreate) {
            // Um teste com falha nunca deve reenviar as chaves salvas na interface.
            let html, message;
            const tab = {
                ss3Revision: 0, getValues: () => ({}),
                down: () => ({
                    setDisabled() {}, isValid: () => true,
                    setHtml: v => { html = v; }, setValue: v => { message = v; },
                }),
            };
            form.storageId = 'mega-s4';
            form.down = () => ({getValue: () => ['alpha']});
            const request = context.Proxmox.Utils.API2Request;
            context.Proxmox.Utils.API2Request = opts => {
                assert.equal(opts.method, 'POST');
                assert.deepEqual({...opts.params}, {nodes: 'alpha'});
                opts.success({result: {data: {
                    state: 'rejected', checked_at: 1700000000,
                    nodes: [{node: '<alpha>', state: 'rejected', stage: 'abort',
                        read: 'empty', dump: 'denied', latency_ms: 82, bytes_per_second: 1572864}],
                }}});
            };
            credentials.items.find(item => item.itemId === 'testConnection').handler({up: () => tab});
            context.Proxmox.Utils.API2Request = request;
            assert.match(message, pt ? /recusou/ : /rejected/);
            assert.match(html, pt ? /Negada/ : /Denied/);
            assert.match(html, pt ? /Último teste/ : /Last test/);
            assert.match(html, pt ? /Falha · Interrupção/ : /Failed · Abort upload/);
            assert.match(html, pt ? /Sem backup/ : /No backups/);
            assert.match(html, pt || defaultLang === 'de' ? /1,5 MiB/ : /1\.5 MiB/);
            assert.match(html, /&lt;alpha/);
        }
        if (isCreate) assert.deepEqual(values, {content: 'backup', shared: 1});
        else assert.deepEqual(values, {});
        assert.deepEqual(pref.onGetValues({}), {'ss3-quota-gb': 0, 'ss3-plan-gb': 0, 'ss3-cache-warn-gb': 0,
            'ss3-cache-max-gb': 0, 'ss3-cache-reserve-gb': 0, 'ss3-cache-ttl-hours': 0});
        assert.equal(pref.onGetValues({'ss3-quota-gb': 8000})['ss3-quota-gb'], 8000);
    }
    const status = new StatusView();
    status.updateValues(null, [], true);
    assert.ok(status.updated && !status.ss3Fields);
    status.type = 'sufficits3';
    status.usage = {setPrintBar(on) {this.bar = on}};
    status.pveSelNode = {data: {node:'alpha', storage:'mega-s4'}};
    let button;
    const bar = {getComponent: () => button, insert: (index, value) => { button = value; }};
    const samples = [{total: 0, used: 12}, {total: 0, used: 0}, {total: 55, used: 4},
        {total: 0, used: null}, {time: 3}];
    const store = {each: fn => samples.forEach(d => fn({get: k => d[k], set: (k, v) => {d[k] = v}}))};
    const legend = {};
    const axis = {
        getPosition: () => 'left', max: NaN,
        getMaximum() {return this.max}, setMaximum(value) {this.max = value},
    };
    const series = [0, 1].map(() => ({
        setYField(k) {this.key = k}, setTitle(s) {this.title = s},
        setFill() {assert.fail('O gráfico deve manter o preenchimento nativo do PVE')},
        setStyle() {assert.fail('O gráfico deve manter o estilo nativo do PVE')},
        hidden: false, getHidden() {return this.hidden},
        setHidden(value) {this.hidden = value; legend.update(legend, this, 'edit', ['disabled'])},
    }));
    const chart = {fields: ['total', 'used'], getStore: () => store, getSeries: () => series,
        getLegendStore: () => legend, getAxes: () => [axis],
        setTitle(s) {this.title = s}, onDataChanged() {}};
    status.summary = {getDockedItems: () => [bar], down: () => chart};
    status.updateValues(null, [], true);
    assert.ok(!button);
    assert.equal(status.usage.title, pt ? 'Backups / plano estimado' : 'Backups / estimated plan');
    assert.equal(status.usage.bar, true);
    assert.equal(status.usage.calculate(1500000000000, 0), 0.5);
    assert.equal(status.usage.calculate(15, 30), 0.5);
    assert.equal(status.usage.calculate(4000000000000, 0), 1);
    assert.match(chart.title, pt ? /estimado/ : /estimated/);
    assert.match(chart.title, pt ? /Uso ampliado · pico de 12/ : /zoomed.*peak 12/);
    assert.match(chart.title, pt ? /&lt;0,0001%/ : /&lt;0[.,]0001%/);
    assert.equal(axis.max, 20);
    assert.equal(series[0].hidden, true);
    const plotted = () => samples.map(d => d[series[0].key]);
    assert.deepEqual(plotted(), [3e12, 3e12, 55, 0, undefined]);
    assert.equal(samples[0].total, 0);
    samples.push({total: 0, used: 19});
    store.load();
    assert.equal(plotted().at(-1), 3e12);
    assert.match(chart.title, /19/);
    const original = samples.splice(0);
    const window = (...rows) => {
        samples.splice(0, samples.length, ...rows);
        store.load();
        return series[0].hidden;
    };
    assert.equal(window(), false);
    assert.ok(Number.isNaN(axis.max));
    assert.equal(window({used: 0, total: 0}, {used: null, total: 0}), false);
    assert.equal(window({used: 3e11, total: 0}, {used: 1, total: 0}), false);
    assert.equal(window({used: 3.2e12, total: 0}), false);
    assert.equal(window({used: 76843754, total: 0}), true);
    assert.match(chart.title, pt ? /76843754 · 0,0026% de 3000000000000 estimados/ : /76843754 · 0[.,]0026% of estimated 3000000000000/);
    assert.equal(axis.max, 120000000);
    assert.equal(window({used: 76843754, total: 1e11}, {used: 1, total: 0}), true);
    assert.match(chart.title, /0[.,]08%/);
    assert.doesNotMatch(chart.title, /estimad|estimated/);
    assert.equal(window({used: 0, total: 0}), false);
    assert.ok(Number.isNaN(axis.max));
    assert.equal(window(...original), true);
    const change = patch => {
        data = {...data, ...patch};
        status.ss3Fields.next = 0;
        status.updateValues(null, [], true);
    };
    change({plan_bytes: 4e12});
    assert.equal(plotted()[0], 4e12);
    for (const source of ['quota','unknown']) {
        change({source});
        assert.equal(series[0].key, 'total');
        assert.equal(status.usage.bar, false);
        assert.equal(window({total: 2000, used: 12}), true);
        assert.equal(axis.max, 20);
        assert.match(chart.title, /0[.,]60%/);
        assert.equal(window({total: 2000, used: 1900}), false);
        assert.ok(Number.isNaN(axis.max));
        assert.equal(window({total: 0, used: 12}), false);
    }
    change({source: 'catalog', plan_bytes: 0});
    assert.match(status.usage.text, pt ? /não informado/ : /not reported/);
    change({plan_bytes: 3e12});
    assert.equal(status.ss3Fields.disk.title, pt ? 'Disco do cache local' : 'Local cache disk');
    assert.equal(status.ss3Fields.index.title, pt ? 'Índice de backups' : 'Backup index');
    assert.match(status.ss3Fields.index.text, pt ? /Atualizado em/ : /Updated on/);
    assert.match(status.ss3Fields.disk.text, /30\/200/);
    assert.match(status.ss3Fields.backups.text, /12 .* 2 backup/);
    assert.match(status.ss3Fields.cache.text, pt ? /9 .*170 livres/ : /9 .*170 free/);
    change({plan_bytes: undefined, indexed_at: undefined, backup_bytes: undefined, source: 'unknown'});
    assert.equal(series[0].key, 'total');
    assert.equal(status.usage.bar, false);
    canAllocate = true;
    const manager = new StatusView();
    Object.assign(manager, {type:status.type, summary:status.summary, pveSelNode:status.pveSelNode, usage:status.usage});
    data = {...data, cache_warn_bytes: 180};
    manager.updateValues(null, [], true);
    assert.equal(series[0].key, 'total');
    assert.equal(button.text, pt ? 'Preferências S3' : 'S3 Preferences');
    assert.match(manager.ss3Fields.cache.text, pt ? /Espaço baixo/ : /Low space/);
    assert.match(manager.ss3Fields.index.text, pt ? /Aguardando leitura/ : /Waiting for/);
    assert.equal(manager.ss3Fields.backups.text, '—');
    data = {...data, source: 'quota', indexed_at: 1780000000, backup_bytes: 12, quota_bytes: 20, backups: 1,
        cache_available: 160, cache_reserved: 4, cache_reserve_bytes: 6};
    manager.ss3Fields.next = 0;
    manager.updateValues(null, [], true);
    assert.match(manager.ss3Fields.index.text, pt ? /Atualizado em/ : /Updated on/);
    assert.equal(manager.ss3Fields.backups.text, pt ? '12 de 20 · 1 backup' : '12 of 20 · 1 backup');
    assert.match(manager.ss3Fields.available.text, pt ? /margem de 6/ : /6 safety margin/);
    assert.equal(window({total: 2000, used: 12}), true);
    series[0].setHidden(false);
    assert.ok(Number.isNaN(axis.max));
    assert.equal(window({total: 2000, used: 20}), false);
    assert.doesNotMatch(chart.title, /ampliado|zoomed/);
    series[0].setHidden(true);
    assert.equal(axis.max, 30);
    assert.equal(window({total: 2000, used: 1500}), true);
    assert.ok(axis.max > 1500);
    assert.match(chart.title, /75[.,]00%/);
    assert.match(chart.title, /1500/);
    series[0].setHidden(false);
    series[1].setHidden(true);
    assert.equal(window({total: 2000, used: 12}), false);
}

for (const language of [undefined, 'en', 'pt_BR', 'pt-BR', 'pt', 'de']) {
    exercise(language, ['pt_BR', 'pt-BR', 'pt'].includes(language));
}
console.log('OK: árvore de recursos, menu, resumo, abas e diagnóstico no idioma da sessão do PVE');
