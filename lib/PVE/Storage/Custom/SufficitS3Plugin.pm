# SPDX-License-Identifier: MIT-0
package PVE::Storage::Custom::SufficitS3Plugin;

use strict;
use warnings;
use utf8;
use feature 'state';
use base qw(PVE::Storage::Plugin);
use File::Path qw(make_path);
use JSON::PP qw(encode_json decode_json);
use PVE::Tools ();
use PVE::RESTHandler ();
use PVE::JSONSchema ();

our $ROOT = '/var/cache/sufficit-s3';
our $CLIENT = '/usr/libexec/sufficit-s3';
my %jobs;
my @key_fields = qw(ss3-access-key ss3-secret-key);
my @scope_fields = qw(ss3-endpoint ss3-region ss3-bucket ss3-prefix ss3-style);

sub type { return 'sufficits3' }
sub api {
    my $version = PVE::Storage::APIVER();
    die "S3 Compatible requires Proxmox VE 9\n" if $version < 11;
    return $version > 17 ? 17 : $version;
}

sub plugindata {
    return {
        content => [{backup => 1}, {backup => 1}],
        'sensitive-properties' => {map { $_ => 1 } @key_fields},
        'hidden-properties' => {shared => 1},
        'advanced-properties' => {},
        meta => {'display-name' => 'S3 Compatible'},
    };
}

sub properties {
    return {
        (map { $_ => {
            type => 'string', maxLength => 512,
            title => $_ eq 'ss3-access-key' ? 'Access Key ID' : 'Secret Access Key',
            description => $_ eq 'ss3-access-key' ? 'S3 Access Key ID' : 'S3 Secret Access Key',
            (PVE::Storage::APIVER() >= 17 ? (sensitive => 1) : ()),
        } } @key_fields),
        'ss3-endpoint' => {type => 'string', title => 'Endpoint HTTPS',
            description => 'URL do serviço S3 sem barra final.'},
        'ss3-bucket' => {type => 'string', title => 'Bucket', description => 'Bucket S3.'},
        'ss3-region' => {type => 'string', title => 'Region', description => 'Região SigV4.'},
        'ss3-prefix' => {type => 'string', title => 'Prefix', description => 'Prefixo exclusivo deste cluster.'},
        'ss3-style' => {type => 'string', title => 'Addressing', enum => ['path', 'virtual'],
            description => 'Endereçamento do bucket.', default => 'path'},
        'ss3-age-recipient' => {type => 'string', pattern => '^age1[ac-hj-np-z02-9]{58}$',
            title => 'age public key', description => 'Chave pública X25519 para criptografia local opcional.'},
        'ss3-notify' => {type => 'boolean', default => 0, title => 'Maintenance notifications',
            description => 'Enviar avisos pelo sistema de notificações do PVE.'},
        'ss3-max-age-hours' => {type => 'integer', minimum => 0, maximum => 87600, default => 0,
            title => 'Backup age warning (h)', description => 'Idade máxima por VM ou CT no catálogo. Zero desativa.'},
        'ss3-upload-mbps' => {type => 'integer', minimum => 0, maximum => 1000000, default => 0,
            title => 'Upload limit (Mbps)', description => 'Banda compartilhada pelos envios ao storage em cada nó.'},
        'ss3-upload-workers' => {type => 'integer', minimum => 1, maximum => 8, default => 3,
            title => 'Concurrent parts', description => 'Teto de partes simultâneas por arquivo.'},
        'ss3-quota-gb' => {type => 'integer', minimum => 0, maximum => 9000000,
            title => 'Remote quota (GB)', default => 0,
            description => 'Cota do prefixo em GB decimais. Zero significa desconhecida.'},
        'ss3-plan-gb' => {type => 'integer', minimum => 0, maximum => 9000000, default => 0,
            title => 'Estimated plan size (GB)',
            description => 'Estimativa do plano em GB, sem efeito no espaço disponível.'},
        'ss3-cache-warn-gb' => {type => 'integer', minimum => 0, maximum => 9000000, default => 0,
            title => 'Low cache space warning (GB)',
            description => 'Aviso visual quando o espaço livre do cache estiver abaixo deste valor.'},
        'ss3-cache-max-gb' => {type => 'integer', minimum => 0, maximum => 9000000, default => 0,
            title => 'Node cache budget (GB)', description => 'Limite para admissão de jobs e restaurações.'},
        'ss3-cache-reserve-gb' => {type => 'integer', minimum => 0, maximum => 9000000, default => 2,
            title => 'Free disk reserve (GB)', description => 'Espaço a preservar no disco do nó.'},
        'ss3-cache-ttl-hours' => {type => 'integer', minimum => 0, maximum => 87600, default => 24,
            title => 'Restore cache lifetime (h)', description => 'Expiração das cópias locais verificadas. Zero desativa.'},
        'ss3-capacity-mode' => {type => 'string', enum => ['auto', 'prefix'], default => 'auto',
            title => 'Capacity source',
            description => 'Na ausência de cota, usar o plano estimado na interface ou mostrar só o prefixo.'},
    };
}

sub options {
    return {
        (map { $_ => {fixed => 1} } qw(ss3-endpoint ss3-bucket ss3-region ss3-prefix)),
        (map { $_ => {fixed => 1, optional => 1} } qw(ss3-style shared)),
        (map { $_ => {optional => 1} } @key_fields, qw(content nodes disable prune-backups max-protected-backups
            ss3-age-recipient ss3-notify ss3-max-age-hours ss3-upload-mbps ss3-upload-workers ss3-quota-gb ss3-plan-gb ss3-cache-warn-gb ss3-capacity-mode
            ss3-cache-max-gb ss3-cache-reserve-gb ss3-cache-ttl-hours)),
    };
}

sub _id {
    my ($id) = @_;
    die "Invalid storage ID\n" unless $id =~ /\A([A-Za-z][A-Za-z0-9_.-]{0,63})\z/;
    return $1;
}

sub check_config {
    my ($class, $id, $args, $create, $skip) = @_;
    _id($id);
    # Só aceitar o par que a API separou antes de montar o storage.cfg.
    die "S3 credentials must be passed as sensitive properties\n"
        if grep { exists $args->{$_} } @key_fields;
    my $cfg = $class->SUPER::check_config($id, $args, $create, $skip);
    $cfg->{shared} = 1 if $create;
    return $cfg;
}

sub _rpc {
    my ($cfg, $id, $action, %args) = @_;
    my $req = {
        %args, id => _id($id), action => $action, style => $cfg->{'ss3-style'} // 'path',
        max_age_hours => int($cfg->{'ss3-max-age-hours'} // 0),
        age_recipient => $cfg->{'ss3-age-recipient'} // '',
        upload_mbps => int($cfg->{'ss3-upload-mbps'} // 0),
        upload_workers => int($cfg->{'ss3-upload-workers'} // 3),
        quota_gb => int($cfg->{'ss3-quota-gb'} // 0),
        plan_gb => int($cfg->{'ss3-plan-gb'} // 0),
        cache_warn_gb => int($cfg->{'ss3-cache-warn-gb'} // 0),
        cache_max_gb => int($cfg->{'ss3-cache-max-gb'} // 0),
        cache_reserve_gb => int($cfg->{'ss3-cache-reserve-gb'} // 2),
        cache_ttl_hours => int($cfg->{'ss3-cache-ttl-hours'} // 24),
        capacity_mode => $cfg->{'ss3-capacity-mode'} // 'auto',
        (map { $_ => $cfg->{"ss3-$_"} } qw(endpoint region bucket prefix)),
    };
    # O cliente limita a inatividade de upload. Um teto fixo de 24 h
    # interromperia arquivos grandes quando a banda está limitada.
    my $timeout = $action eq 'upload' ? 0
        : $action =~ /^(restore|audit|audit-daily|recover-check)$/ ? 86400
        : $action eq 'cache-clean' ? 240
        : $action =~ /^credential-/ ? 28
        : $action =~ /^(status|probe|capacity)$/ ? 6 : $action eq 'list' ? 90 : 35;
    my ($out, $err) = ('', '');
    eval {
        PVE::Tools::run_command([$CLIENT, 'rpc'], input => encode_json($req),
            timeout => $timeout, outfunc => sub { $out .= $_[0] },
            errfunc => sub { $err .= "$_[0]\n" if defined $_[0] });
    };
    die "Falha ao verificar credenciais. Confira o destino e o armazenamento privado.\n"
        if $@ && $action =~ /^credential-/;
    die "S3 Compatible ($action): $err$@" if $@;
    return decode_json($out)->{result};
}

sub _pair {
    my ($params) = @_;
    return () unless grep { exists $params->{$_} } @key_fields;
    my ($access, $secret) = @$params{@key_fields};
    die "Informe as duas chaves S3 sem espaços.\n"
        if grep { !defined($_) || $_ !~ /\A[!-~]{1,512}\z/ } ($access, $secret);
    return (access => $access, secret => $secret);
}

# O PVE executa estes hooks sob o lock da configuração do cluster. Testar o
# par candidato antes da substituição atômica e nunca devolvê-lo na resposta.
sub _save_credentials {
    my ($id, $cfg, $action, $params) = @_;
    my %pair = _pair($params);
    return undef if $action eq 'credential-replace' && !%pair;
    my $report = _rpc($cfg, $id, $action, %pair, nodes => $cfg->{nodes});
    my $state = $report->{state};
    die "Informe as chaves S3 na aba Credenciais.\n" if $state eq 'missing';
    die "Já existem chaves para este ID. Deixe os dois campos vazios para reutilizá-las.\n"
        if $state eq 'exists';
    die "A credencial salva difere do destino deste storage.\n" if $state eq 'invalid';
    if ($state ne 'verified') {
        my @failed = map { $_->{node} } grep { $_->{state} ne 'verified' } @{$report->{nodes} // []};
        die "Credencial preservada. Confira o diagnóstico em " . join(', ', @failed) . ".\n";
    }
    return undef;
}

sub on_add_hook {
    my ($class, $id, $cfg, %sensitive) = @_;
    _rpc($cfg, $id, 'age-check') if $cfg->{'ss3-age-recipient'};
    return _save_credentials($id, $cfg, 'credential-add', \%sensitive);
}

sub on_update_hook_full {
    my ($class, $id, $cfg, $update, $delete, $sensitive) = @_;
    die "Cannot remove S3 credentials with a storage update.\n"
        if grep { $_ eq 'ss3-access-key' || $_ eq 'ss3-secret-key' } @{$delete // []};
    my $effective = {%$cfg, %$update};
    $effective->{nodes} = {} if grep { $_ eq 'nodes' } @{$delete // []};
    _rpc($effective, $id, 'age-check') if $update->{'ss3-age-recipient'};
    return _save_credentials($id, $effective, 'credential-replace', $sensitive);
}

sub _credential_config {
    my ($id) = @_;
    my $cfg = PVE::Storage::config()->{ids}->{$id};
    die "Expected storage type S3 Compatible\n" if $cfg && $cfg->{type} ne type();
    return $cfg;
}

my $credential_path = '{storage}/sufficit-s3-credentials';
my $credential_permissions = {check => ['perm', '/storage', ['Datastore.Allocate']]};
sub _diagnostic_schema {
    return {
        type => 'object', properties => {
            state => {type => 'string', enum => [qw(verified missing invalid rejected unreachable offline)]},
            checked_at => {type => 'integer', optional => 1},
            nodes => {type => 'array', optional => 1, items => {
                type => 'object', properties => {
                    (map { $_ => {type => 'string'} } qw(node state stage read)),
                    (map { $_ => {type => 'string', optional => 1, enum => ['ok']} } qw(catalog create part abort)),
                    dump => {type => 'string', optional => 1, enum => [qw(ok denied unknown)]},
                    (map { $_ => {type => 'integer', optional => 1} } qw(latency_ms bytes_per_second)),
                },
            }},
        },
    };
}
PVE::RESTHandler::register_method('PVE::API2::Storage::Config', {
    name => 'sufficit_s3_credential_info', path => $credential_path,
    method => 'GET', protected => 1, permissions => $credential_permissions,
    description => 'Check local credential configuration without returning S3 keys.',
    parameters => {
        additionalProperties => 0,
        properties => { storage => PVE::JSONSchema::get_standard_option('pve-storage-id') },
    },
    returns => {
        type => 'object', properties => {
            state => {type => 'string', enum => [qw(configured missing invalid)]},
            auth => {type => 'string', optional => 1, enum => ['google-oauth']},
            suffix => {type => 'string', optional => 1, maxLength => 4},
            last_check => {%{_diagnostic_schema()}, optional => 1},
        },
    },
    code => sub {
        my ($param) = @_;
        my $id = _id($param->{storage});
        my $cfg = _credential_config($id) or die "Storage not found\n";
        return _rpc($cfg, $id, 'credential-info');
    },
});

PVE::RESTHandler::register_method('PVE::API2::Storage::Config', {
    name => 'sufficit_s3_credential_test', path => $credential_path,
    method => 'POST', protected => 1, permissions => $credential_permissions,
    description => 'Check each selected node with an S3 sample read and an aborted multipart upload.',
    parameters => {
        additionalProperties => 0,
        properties => {
            storage => PVE::JSONSchema::get_standard_option('pve-storage-id'),
            nodes => {type => 'string', optional => 1, maxLength => 4096},
            (map { $_ => { %{properties()->{$_}}, optional => 1 } } @key_fields, @scope_fields),
        },
    },
    returns => _diagnostic_schema(),
    code => sub {
        my ($param) = @_;
        my $id = _id($param->{storage});
        my $cfg = _credential_config($id);
        if ($cfg) {
            # Uma chave salva jamais pode ser redirecionada pelo navegador.
            die "Storage ID already exists. Use its saved destination.\n"
                if grep { exists $param->{$_} } @scope_fields;
        } else {
            die "Complete the S3 destination before testing.\n"
                if grep { !length($param->{$_} // '') } @scope_fields;
            $cfg = {map { $_ => $param->{$_} } @scope_fields};
        }
        my $nodes = $cfg->{nodes};
        if (defined $param->{nodes}) {
            my @selection = split /,/, $param->{nodes};
            die "Nome de nó inválido\n" if grep { !/\A[A-Za-z0-9][A-Za-z0-9.-]{0,62}\z/ } @selection;
            $nodes = {map { $_ => 1 } @selection};
        }
        return _rpc($cfg, $id, 'credential-test', _pair($param), nodes => $nodes);
    },
});

sub _archive {
    my ($vol) = @_;
    die "Invalid backup path\n" unless $vol =~ m{\Abackup/(vzdump-(?:qemu|lxc)-[0-9_-]+\.(?:vma|tar)(?:\.(?:gz|zst|lzo|bz2))?)\z};
    my $name = $1;
    my $info = PVE::Storage::archive_info($name);
    die "Invalid backup name\n" unless $info->{is_std_name}
        && (($info->{type} eq 'qemu') == ($info->{format} eq 'vma'));
    return ($name, $info);
}

sub parse_volname {
    my ($class, $vol) = @_;
    my ($name, $info) = _archive($vol);
    return ('backup', $name, $info->{vmid}, undef, undef, undef, 'raw');
}

sub path {
    my ($class, $cfg, $vol, $id) = @_;
    my ($name, $info) = _archive($vol);
    my $path = "$ROOT/" . _id($id) . "/restore/$name";
    return wantarray ? ($path, $info->{vmid}, 'backup') : $path;
}

sub activate_volume {
    my ($class, $id, $cfg, $vol) = @_;
    my ($name) = _archive($vol);
    _rpc($cfg, $id, 'restore', name => $name);
    return 1;
}

sub activate_storage {
    my ($class, $id, $cfg) = @_;
    make_path("$ROOT/jobs", "$ROOT/" . _id($id) . '/restore', {mode => 0700});
    return 1;
}

sub deactivate_storage { return 1 }
sub deactivate_volume { return 1 }
sub volume_has_feature { return undef }
sub alloc_image { die "S3 Compatible only supports backups\n" }

sub status {
    my ($class, $id, $cfg) = @_;
    # pvestatd consulta repetidamente o storage no mesmo processo.
    state $cache = {};
    my $key = join("\0", $ROOT, $id, _job_key($cfg), $cfg->{'ss3-quota-gb'} // 0);
    my $entry = $cache->{$key};
    if (!$entry || $entry->{until} <= time) {
        my $result = eval { _rpc($cfg, $id, 'status') };
        $entry = $cache->{$key} = {disk => $result, until => time + ($result ? 60 : 15)};
    }
    my $disk = $entry->{disk};
    return (0, 0, 0, 0) unless $disk;
    my ($total, $used, $free) = @$disk;
    return ($total, $free, $used, 1);
}

# O status nativo aceita apenas uma tripla de capacidade. A tela consulta os
# detalhes do nó pelo mesmo proxy e com as mesmas permissões de leitura do PVE.
PVE::RESTHandler::register_method('PVE::API2::Storage::Status', {
    name => 'sufficit_s3_capacity',
    path => '{storage}/sufficit-s3-capacity',
    method => 'GET',
    description => 'Remote storage and local cache measurements for S3 Compatible.',
    protected => 1,
    proxyto => 'node',
    permissions => {check => ['perm', '/storage/{storage}',
        ['Datastore.Audit', 'Datastore.AllocateSpace'], any => 1]},
    parameters => {
        additionalProperties => 0,
        properties => {
            node => PVE::JSONSchema::get_standard_option('pve-node'),
            storage => PVE::JSONSchema::get_standard_option('pve-storage-id'),
        },
    },
    returns => {
        type => 'object',
        properties => {
            source => {type => 'string', enum => [qw(unknown quota catalog)]},
            (map { $_ => {type => 'integer', minimum => 0, optional => 1} }
                qw(total used avail backup_bytes backups indexed_at
                   plan_bytes quota_bytes cache_warn_bytes cache_total cache_free cache_used cache_files
                   cache_reserved cache_available cache_max_bytes cache_reserve_bytes cache_ttl_hours)),
        },
    },
    code => sub {
        my ($param) = @_;
        my $id = _id($param->{storage});
        my $cfg = PVE::Storage::storage_check_enabled(PVE::Storage::config(), $id, $param->{node});
        die "Expected storage type S3 Compatible\n" unless $cfg->{type} eq type();
        return _rpc($cfg, $id, 'capacity');
    },
});

# Compartilhar as operações entre a CLI, o cron e os workers do painel.
sub _notify {
    my ($cfg, $id, $event) = @_;
    return unless $cfg->{'ss3-notify'};
    eval {
        require PVE::Notify;
        require PVE::INotify;
        my $node = PVE::INotify::nodename();
        PVE::Notify::warning('sufficit-s3', {node => $node, storage => $id, event => $event},
            {type => 'sufficit-s3', hostname => $node, storage => $id});
    };
    warn "S3 Compatible: notification failed ($id)\n" if $@;
}

sub _maintenance {
    my ($cfg, $id, $op, %args) = @_;
    my $do = sub {
        if ($op eq 'retry') {
            my $meta = _rpc($cfg, $id, 'upload', %args, retry => 1);
            __PACKAGE__->cluster_lock_storage($id, 1, 15, sub {
                _rpc($cfg, $id, 'commit', name => $args{name}, meta => $meta);
            });
            _rpc($cfg, $id, 'ack', %args, meta => $meta);
            return {confirmed => "$id:backup/$args{name}", local => 'preserved'};
        }
        if ($op eq 'recover') {
            my $checked = _rpc($cfg, $id, 'recover-check', %args);
            __PACKAGE__->cluster_lock_storage($id, 1, 15, sub {
                _rpc($cfg, $id, 'recover', name => $args{name}, checked => $checked);
            });
            return {recovered => "$id:backup/$args{name}", protected => 1};
        }
        return _rpc($cfg, $id, $op, %args);
    };
    my $result = eval { $do->() };
    my $error = $@;
    if ($error || (ref($result) eq 'HASH' && exists($result->{ok}) && !$result->{ok})) {
        my $event = "Falha na operação $op";
        if (!$error) {
            $event = sprintf('Auditoria com %d erros, %d candidatos sem índice e %d avisos de atraso.',
                map { int($result->{$_} // 0) } qw(errors candidates overdue));
            $event .= ' Pouco espaço no cache local.' if $result->{low_cache};
        }
        _notify($cfg, $id, $event);
    }
    die $error if $error;
    return $result;
}

my $maintenance_path = '{storage}/sufficit-s3-maintenance';
my $maintenance_parameters = {
    node => PVE::JSONSchema::get_standard_option('pve-node'),
    storage => PVE::JSONSchema::get_standard_option('pve-storage-id'),
};
sub _maintenance_config {
    my ($param) = @_;
    my $id = _id($param->{storage});
    my $cfg = PVE::Storage::storage_check_enabled(PVE::Storage::config(), $id, $param->{node});
    die "Expected storage type S3 Compatible\n" unless $cfg->{type} eq type();
    return ($cfg, $id);
}

PVE::RESTHandler::register_method('PVE::API2::Storage::Status', {
    name => 'sufficit_s3_maintenance_status', path => $maintenance_path, proxyto => 'node',
    method => 'GET', protected => 1, permissions => $credential_permissions,
    description => 'Local audit, downloads and recoverable S3 transfers.',
    parameters => {additionalProperties => 0, properties => {%$maintenance_parameters}},
    returns => {type => 'object', additionalProperties => 1, properties => {}},
    code => sub {
        my ($param) = @_;
        my ($cfg, $id) = _maintenance_config($param);
        return _rpc($cfg, $id, 'dashboard');
    },
});

PVE::RESTHandler::register_method('PVE::API2::Storage::Status', {
    name => 'sufficit_s3_maintenance_run', path => $maintenance_path, proxyto => 'node',
    method => 'POST', protected => 1, permissions => $credential_permissions,
    description => 'Start an S3 maintenance task on this node.',
    parameters => {additionalProperties => 0, properties => {
        %$maintenance_parameters,
        operation => {type => 'string', enum => [qw(audit audit-on audit-off prepare retry recover)]},
        name => {type => 'string', optional => 1, maxLength => 180},
        job => {type => 'string', optional => 1, maxLength => 36},
        upload => {type => 'string', optional => 1, maxLength => 32},
        full => {type => 'boolean', optional => 1},
        orphans => {type => 'boolean', optional => 1},
    }},
    returns => {type => 'string'},
    code => sub {
        my ($param) = @_;
        my ($cfg, $id) = _maintenance_config($param);
        my $op = $param->{operation};
        my %args;
        if ($op eq 'audit' || $op eq 'audit-on') {
            %args = (full => $param->{full} ? 1 : 0, orphans => $param->{orphans} ? 1 : 0);
        } elsif ($op eq 'prepare' || $op eq 'retry' || $op eq 'recover') {
            ($args{name}) = _archive('backup/' . ($param->{name} // ''));
            if ($op eq 'retry') {
                die "Invalid job\n" unless ($param->{job} // '') =~ /\A([a-f0-9-]{36})\z/;
                $args{job} = $1;
            } elsif ($op eq 'recover') {
                die "Invalid upload\n" unless ($param->{upload} // '') =~ /\A([a-f0-9]{32})\z/;
                $args{upload} = $1;
            }
        } elsif ($op ne 'audit-off') {
            die "Invalid maintenance action\n";
        }
        require PVE::RPCEnvironment;
        my $rpcenv = PVE::RPCEnvironment::get();
        return $rpcenv->fork_worker('s3maint', $id, $rpcenv->get_user(), sub {
            print "S3 Compatible - $id - $op\n";
            my $report = _maintenance($cfg, $id, $op eq 'prepare' ? 'restore' : $op, %args);
            if ($op eq 'audit') {
                print "checked=$report->{checked} errors=$report->{errors} candidates=$report->{candidates}\n";
                die "Check S3 maintenance report\n" unless $report->{ok};
            }
            print "OK\n";
        });
    },
});

sub volume_size_info {
    my ($class, $cfg, $id, $vol) = @_;
    my ($name) = _archive($vol);
    my $size = _rpc($cfg, $id, 'info', name => $name)->{size};
    return wantarray ? ($size, 'raw', $size, undef) : $size;
}

sub _catalog {
    my ($id, $cfg, $vmid, $fresh) = @_;
    my $entries = _rpc($cfg, $id, 'list', vmid => $vmid, fresh => $fresh // 0);
    my @list;
    for my $entry (@$entries) {
        my ($name, $info) = _archive("backup/$entry->{name}");
        next if defined($vmid) && $info->{vmid} != $vmid;
        push @list, {
            volid => "$id:backup/$name", content => 'backup',
            format => join('.', grep { defined } ($info->{format}, $info->{compression})),
            subtype => $info->{type}, vmid => int($info->{vmid}), ctime => $info->{ctime},
            size => $entry->{size}, protected => $entry->{protected} ? 1 : 0,
            notes => $entry->{notes}, upload => $entry->{upload},
        };
    }
    return \@list;
}

sub list_volumes {
    my ($class, $id, $cfg, $vmid, $types) = @_;
    return [] unless grep { $_ eq 'backup' } @$types;
    my $items = _catalog($id, $cfg, $vmid);
    delete $_->{upload} for @$items;
    return $items;
}

# O vzdump obtém o diretório antes de job-start. Apenas o hook pode criá-lo.
# Uma execução sem hook não pode terminar com um dump apenas local.
sub _job_key {
    my ($cfg) = @_;
    return join("\0", map { $cfg->{$_} } qw(ss3-endpoint ss3-bucket ss3-prefix));
}

sub get_subdir {
    my ($class, $cfg, $type) = @_;
    die "Backup only\n" unless $type eq 'backup';
    open my $fh, '<', '/proc/sys/kernel/random/uuid' or die "uuid: $!";
    my $uuid = <$fh>;
    die "Invalid UUID\n" unless $uuid =~ /^([a-f0-9-]{36})$/;
    my $dir = "$ROOT/jobs/$1";
    $jobs{_job_key($cfg)} = $dir;
    return $dir;
}

sub _read {
    my ($file) = @_;
    open my $fh, '<', $file or die "open $file: $!";
    local $/;
    return decode_json(scalar <$fh>);
}

sub _save {
    my ($file, $data) = @_;
    open my $fh, '>', "$file.tmp" or die "open $file.tmp: $!";
    chmod 0600, $fh or die "chmod $file.tmp: $!";
    print {$fh} encode_json($data) or die "write $file: $!";
    close $fh or die "close $file: $!";
    rename "$file.tmp", $file or die "rename $file: $!";
}

sub _pending {
    my ($cfg, $id, $name) = @_;
    my $dir = $jobs{_job_key($cfg)};
    return unless $dir && -f "$dir/.active";
    my $state = _read("$dir/.active");
    die "Job changed storage\n" if $state->{id} ne $id;
    return if defined($name) && $state->{name} ne $name;
    return ($dir, $state);
}

sub get_volume_attribute {
    my ($class, $cfg, $id, $vol, $attr) = @_;
    return unless $attr eq 'notes' || $attr eq 'protected';
    my ($name) = _archive($vol);
    my (undef, $state) = _pending($cfg, $id, $name);
    my $meta = $state // _rpc($cfg, $id, 'info', name => $name);
    return $attr eq 'protected' ? ($meta->{$attr} ? 1 : 0) : $meta->{$attr};
}

sub update_volume_attribute {
    my ($class, $cfg, $id, $vol, $attr, $value) = @_;
    die "Unsupported attribute\n" unless $attr eq 'notes' || $attr eq 'protected';
    my ($name) = _archive($vol);
    $value = $attr eq 'protected' ? ($value ? JSON::PP::true : JSON::PP::false) : ($value // '');
    my ($dir, $state) = _pending($cfg, $id, $name);
    if ($dir) {
        $state->{$attr} = $value;
        _save("$dir/.active", $state);
    } else {
        $class->cluster_lock_storage($id, 1, 15, sub {
            _rpc($cfg, $id, 'update', name => $name, attribute => $attr, value => $value);
        });
    }
}

sub _publish {
    my ($class, $cfg, $id, $dir, $state) = @_;
    my ($name) = _archive("backup/$state->{name}");
    die "Invalid job directory\n" unless $dir =~ m{\A\Q$ROOT\E/jobs/([0-9a-f-]{36})\z};
    my $uuid = $1;
    return if $state->{confirmed};
    # A transferência longa fica fora do lock distribuído.
    my $meta = _rpc($cfg, $id, 'upload', name => $name, job => $uuid,
        notes => $state->{notes} // '', protected => $state->{protected} // 0);
    $class->cluster_lock_storage($id, 1, 15, sub {
        _rpc($cfg, $id, 'commit', name => $name, meta => $meta);
    });
    $state->{confirmed} = 1;
    _save("$dir/.active", $state);
}

sub prune_backups {
    my ($class, $cfg, $id, $keep, $vmid, $type, $dryrun, $log) = @_;
    my ($dir, $state) = _pending($cfg, $id);
    my $jobdir = $jobs{_job_key($cfg)};
    die "Missing active job state, cannot prune\n"
        if !$dryrun && $jobdir && -f "$jobdir/.job" && !$dir;
    if (!$dryrun && $dir) {
        my (undef, $info) = _archive("backup/$state->{name}");
        die "Unexpected backup group\n" if $info->{vmid} != $vmid || $info->{type} ne $type;
        $class->_publish($cfg, $id, $dir, $state);
    }
    my (@entries, %groups, %uploads);
    for my $item (@{_catalog($id, $cfg, $vmid, 1)}) {
        next if defined($type) && $type ne $item->{subtype};
        my $entry = {map { $_ => $item->{$_} } qw(volid ctime vmid)};
        $entry->{type} = $item->{subtype};
        $entry->{mark} = 'protected' if $item->{protected};
        $uploads{$entry->{volid}} = $item->{upload};
        push @entries, $entry;
        push @{$groups{"$entry->{type}/$entry->{vmid}"}}, $entry;
    }
    PVE::Storage::prune_mark_backup_group($_, $keep) for values %groups;
    return \@entries if $dryrun;
    if ($state) {
        my ($current) = grep { $_->{volid} eq "$id:backup/$state->{name}" } @entries;
        die "Cannot confirm current backup in retention set\n"
            if !$current || $current->{mark} eq 'remove';
    }
    for my $entry (@entries) {
        next unless $entry->{mark} eq 'remove';
        my $volid = $entry->{volid};
        my (undef, $vol) = split /:/, $volid, 2;
        my ($name) = _archive($vol);
        $log->('info', "S3 Compatible: removing $volid") if $log;
        $class->cluster_lock_storage($id, 1, 15, sub {
            _rpc($cfg, $id, 'delete', name => $name, upload => $uploads{$volid});
        });
    }
    return \@entries;
}

# vdisk_free já detém o lock de storage.
sub free_image {
    my ($class, $id, $cfg, $vol) = @_;
    my ($name) = _archive($vol);
    _rpc($cfg, $id, 'delete', name => $name);
    return;
}

sub _backup_estimate {
    my ($cfg, $info) = @_;
    return 0 unless ($cfg->{'ss3-cache-reserve-gb'} // 2) || $cfg->{'ss3-cache-max-gb'}
        || $cfg->{'ss3-age-recipient'};
    my $class;
    if ($info->{type} eq 'qemu') {
        require PVE::QemuConfig;
        $class = 'PVE::QemuConfig';
    } else {
        require PVE::LXC::Config;
        $class = 'PVE::LXC::Config';
    }
    my ($vmid) = $info->{vmid} =~ /\A([0-9]+)\z/;
    die "ID de guest inválido\n" unless $vmid;
    my $volumes = $class->get_backup_volumes($class->load_config($vmid));
    my $bytes = 0;
    for my $disk (@$volumes) {
        next unless $disk->{included};
        my $size = $disk->{volume_config}->{size};
        die "Tamanho do volume $disk->{key} desconhecido. Confira o guest $vmid.\n"
            unless $size && $size =~ /^\d+$/;
        $bytes += $size;
    }
    # O tamanho comprimido só é conhecido depois da gravação do dump.
    return $bytes + int($bytes / 100) + 64 * 1024 * 1024;
}

sub hook {
    my ($class, $cfg, $id, $phase, $env) = @_;
    return if $phase eq 'job-init';
    my $raw = $env->{DUMPDIR} // '';
    die "Invalid S3 DUMPDIR\n" unless $raw =~ m{\A(\Q$ROOT\E/jobs/[0-9a-f-]{36})\z};
    my $dir = $1;
    if ($phase eq 'job-start') {
        _rpc($cfg, $id, 'probe');
        mkdir $dir, 0700 or die "mkdir $dir: $!";
        _save("$dir/.job", {id => $id});
    } elsif ($phase eq 'backup-start' || $phase eq 'backup-end') {
        my $target = $env->{TARGET} // '';
        die "Invalid S3 TARGET\n" unless $target =~ m{\A\Q$dir\E/([^/]+)\z};
        my ($name, $info) = _archive("backup/$1");
        if ($phase eq 'backup-start') {
            die "Previous backup still active\n" if -e "$dir/.active";
            my ($job) = $dir =~ m{/([0-9a-f-]{36})\z};
            _rpc($cfg, $id, 'cache-admit', job => $job, estimate => _backup_estimate($cfg, $info));
            _save("$dir/.active", {name => $name, id => $id});
        } else {
            my $state = _read("$dir/.active");
            die "S3 job mismatch\n" unless $state->{name} eq $name && $state->{id} eq $id;
            $class->_publish($cfg, $id, $dir, $state);
            print "S3 Compatible: confirmed $id:backup/$name\n";
            unlink "$dir/$name" or warn "Cannot clean confirmed dump: $!";
            unlink "$dir/$name.age" if -f "$dir/$name.age";
            unlink "$dir/$name.upload.json" if !-e "$dir/$name";
            unlink "$dir/.active" or die "Cannot close S3 job: $!";
            unlink "$dir/.reserve";
        }
    } elsif ($phase eq 'backup-abort' && -f "$dir/.active") {
        unlink "$dir/.reserve";
        my $state = _read("$dir/.active");
        my ($name) = _archive("backup/$state->{name}");
        rename "$dir/.active", "$dir/$name.failed.json" or die "Cannot preserve failed job: $!";
        warn "S3 Compatible: inspect $dir/$name\n";
    } elsif ($phase eq 'job-end' || $phase eq 'job-abort') {
        delete $jobs{_job_key($cfg)};
        unlink "$dir/.reserve";
        unlink "$dir/.job";
        rmdir $dir; # preserva logs e dumps que falharam
    }
}

1;
