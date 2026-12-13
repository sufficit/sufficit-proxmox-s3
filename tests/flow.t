# SPDX-License-Identifier: MIT-0
use strict;
use warnings;
use PVE::Storage;
use Digest::SHA;
use Test::More;
use File::Path qw(make_path);

$ENV{PATH} = '/usr/bin:/bin';
my ($lab) = $ARGV[0] =~ m{\A(/tmp/sufficit-s3-[a-z0-9_]+)\z};
die 'lab dir' unless $lab;
my $class = 'PVE::Storage::Custom::SufficitS3Plugin';
my $config = PVE::Storage::config();
my $cfg = $config->{ids}->{lab};
my $keep = {'keep-last' => 1};
my ($dir, $name, %env);
my $old = 'vzdump-qemu-101-2026_12_01-00_00_00.vma.zst';
my $big = 'vzdump-qemu-101-2026_12_03-00_00_00.vma.zst';
my $ct = 'vzdump-lxc-202-2026_12_02-00_00_00.tar.zst';

sub switch_node {
    my ($node) = @_;
    $PVE::Storage::Custom::SufficitS3Plugin::ROOT = "$lab/$node";
    $PVE::Storage::Custom::SufficitS3Plugin::CLIENT = "$lab/$node/rpc";
    $class->activate_storage('lab', $cfg);
}
sub hook {
    my ($phase) = @_;
    local %ENV = (%env, STOREID => 'lab', LAB_CONFIG => $ENV{LAB_CONFIG});
    system('/usr/bin/perl', '-Ilib', '-Itests/stubs', "-I$lab", "$lab/hook", $phase) == 0
        or die "hook $phase failed";
}
sub begin {
    ($name) = @_;
    $dir = PVE::Storage::get_backup_dir($config, 'lab');
    ok(!-e $dir, 'sem hook não há diretório de gravação');
    %env = (DUMPDIR => $dir, TARGET => "$dir/$name");
    hook('job-start');
    hook('backup-start');
}
sub write_dump {
    my ($blocks) = @_;
    open my $fh, '>', "$dir/$name" or die $!;
    print {$fh} ("a" x 1048576) for 1..$blocks;
    close $fh or die $!;
}
sub digest {
    open my $fh, '<', $_[0] or die $!;
    return Digest::SHA->new(256)->addfile($fh)->hexdigest;
}
sub finish {
    hook('backup-end');
    ok(!-e "$dir/$name", 'limpa somente após confirmação');
    hook('job-end');
}
sub prune { return PVE::Storage::prune_backups($config, 'lab', $keep, 101, 'qemu', $_[0], sub {}) }
sub listing { return $class->list_volumes('lab', $cfg, $_[0], ['backup']) }

switch_node('a');
is($class->type, 'sufficits3', 'tipo de storage');
is($class->plugindata->{meta}->{'display-name'}, 'S3 Compatible', 'nome público do tipo de storage');
is($class->check_config('lab', {}, 1, 1)->{shared}, 1, 'compartilhado');
is(($class->status('lab', $cfg))[3], 1, 'status conectado');
is_deeply([$class->status('lab', $cfg)], [0,0,0,1], 'sem cota não expõe o disco do nó');
is_deeply([$class->status('lab', {%$cfg, 'ss3-quota-gb' => 7})],
    [7000000000,7000000000,0,1], 'cota decimal independente do sistema de arquivos');
my $route = $PVE::RESTHandler::routes{sufficit_s3_capacity};
is($route->{permissions}->{check}->[1], '/storage/{storage}', 'permissão por storage');
is($route->{method}, 'GET', 'métricas apenas para consulta');
is($route->{proxyto}, 'node', 'consulta no nó escolhido');
is($route->{code}->({storage => 'lab', node => 'a'})->{source}, 'catalog', 'métricas do índice');
is_deeply($route->{returns}->{properties}->{source}->{enum}, [qw(unknown quota catalog)], 'fontes de capacidade');
ok(!exists($route->{returns}->{properties}->{account_state}), 'API sem estado da conta');
my $prefs = {%$cfg, 'ss3-plan-gb' => 3000, 'ss3-cache-warn-gb' => 10};
my $details = PVE::Storage::Custom::SufficitS3Plugin::_rpc($prefs, 'lab', 'capacity');
is($details->{plan_bytes}, 3_000_000_000_000, 'plano estimado em GB decimais');
is($details->{cache_warn_bytes}, 10_000_000_000, 'limiar de cache encaminhado ao cliente');
is_deeply([$class->status('lab', $prefs)], [0,0,0,1], 'estimativa não cria espaço livre');
is($class->properties()->{'ss3-capacity-mode'}->{default}, 'auto', 'modo padrão automático');
ok(!eval { $route->{code}->({storage => 'local', node => 'a'}); 1 }, 'recusa outro backend');
my $info = $PVE::RESTHandler::routes{sufficit_s3_credential_info};
my $test = $PVE::RESTHandler::routes{sufficit_s3_credential_test};
my %keys = ('ss3-access-key' => 'LABKEY1234', 'ss3-secret-key' => 'Fake+Secret/For=Test');
my %target = map { $_ => $cfg->{$_} } grep { /^ss3-/ } keys %$cfg;
is_deeply($class->plugindata->{'sensitive-properties'}, {map { $_ => 1 } keys %keys}, 'par sensível');
ok(!eval { $class->check_config('lab', { %keys }, 0, 1); 1 }, 'proíbe chaves no storage.cfg');
for my $method ($info, $test) {
    is_deeply($method->{permissions}->{check}, ['perm', '/storage', ['Datastore.Allocate']], 'administrador de storage');
    ok($method->{protected}, 'método protegido');
    ok(!eval { $method->{code}->({storage => 'local'}); 1 }, 'recusa outro backend');
}
is($test->{method}, 'POST', 'o teste recebe as chaves no corpo');
is($info->{method}, 'GET', 'consulta do estado');
is_deeply([keys %{$info->{parameters}->{properties}}], ['storage'], 'GET sem chaves');
is_deeply($info->{code}->({storage => 'lab'}), {state => 'configured'}, 'não revela ID curto');
ok(!eval { $test->{code}->({storage => 'lab', %target}); 1 }, 'não permite redirecionar a chave salva');
my $first = $test->{code}->({storage => 'lab'});
is($first->{state}, 'verified', 'teste da chave cadastrada');
is_deeply([map { $_->{node} } @{$first->{nodes}}], [qw(alpha beta)], 'nós habilitados');
is($first->{nodes}->[0]->{read}, 'empty', 'sem prometer leitura de um dump inexistente');
ok($first->{nodes}->[0]->{bytes_per_second} > 0, 'amostra de envio');
is($test->{code}->({storage => 'novo', %target, %keys})->{state}, 'verified', 'teste antes de criar');
ok(!-e "$lab/priv/novo.json", 'teste não salva');
ok(!defined($class->on_add_hook('novo', $cfg, %keys)), 'cadastro sem retorno do segredo');
is((stat("$lab/priv/novo.json"))[2] & 0777, 0600, 'arquivo privado');
ok(!eval { $class->on_add_hook('novo', $cfg, %keys); 1 }, 'criação não sobrescreve arquivo');
ok(!defined($class->on_add_hook('novo', $cfg)), 'preserva cadastro prévio por CLI');
{
    local $ENV{LAB_CONFIG} = JSON::PP::encode_json({ids => {novo => $cfg}});
    my $path = "$lab/priv/novo.json";
    my $before = digest($path);
    my $saved = sub { $info->{code}->({storage => 'novo'}) };
    is($saved->()->{suffix}, '1234', 'apenas sufixo mascarável');
    unlike(JSON::PP::encode_json($saved->()), qr/LABKEY|Fake/, 'diagnóstico sem credencial');
    is($saved->()->{last_check}->{state}, 'verified', 'último teste local');
    my $rotate = sub { $class->on_update_hook_full('novo', $cfg, {}, [], $_[0]) };
    $rotate->({});
    ok(!eval { $rotate->({'ss3-secret-key' => 'partial'}); 1 }, 'recusa troca parcial');
    ok(!eval { $class->on_update_hook_full('novo', $cfg, {}, ['ss3-secret-key'], {}); 1 }, 'sem exclusão por delete');
    my %bad = (%keys, 'ss3-access-key' => 'LABDENIED');
    is($test->{code}->({storage => 'novo', %bad})->{state}, 'rejected', 'falha sanitizada');
    my %ro = (%keys, 'ss3-access-key' => 'LABREADONLY');
    is($test->{code}->({storage => 'novo', %ro})->{nodes}->[0]->{stage}, 'upload', 'detecta recusa na gravação');
    ok(!eval { $rotate->(\%ro); 1 }, 'recusa troca com chave só de leitura');
    ok(!eval { $rotate->(\%bad); 1 }, 'recusa troca sem permissão de listar');
    unlike($@, qr/LABDENIED|Fake|DoNotEcho/, 'sem segredos ou mensagens do serviço');
    is(digest($path), $before, 'troca inválida preserva arquivo original');
    $rotate->({%keys, 'ss3-access-key' => 'LABOTHER5678'});
    is($saved->()->{suffix}, '5678', 'troca validada e confirmada');
    unlink $path or die $!;
    is_deeply($saved->(), {state => 'missing'}, 'chaves ausentes');
}
ok(!eval {$class->parse_volname('backup/../../passwd'); 1}, 'recusa travessia');
ok(!eval {$class->parse_volname('backup/vzdump-qemu-101-2026_12_01-00_00_00.tar.zst'); 1},
   'recusa tipo incompatível');
is_deeply($class->list_volumes('lab', $cfg, undef, ['iso']), [], 'somente backups');

begin($old);
write_dump(1);
$class->update_volume_attribute($cfg, 'lab', "backup/$old", 'protected', 1);
$class->update_volume_attribute($cfg, 'lab', "backup/$old", 'notes', "vm \x{e7}");
is(scalar @{listing()}, 0, 'não publica dump local ainda em gravação');
finish();
my $reading = $test->{code}->({storage => 'lab'});
is($reading->{nodes}->[0]->{dump}, 'ok', 'listagem para detectar órfãos');
is_deeply([@{$reading->{nodes}->[0]}{qw(catalog create part abort)}], [('ok') x 4], 'diagnóstico individual das operações');
my $dashboard = $PVE::RESTHandler::routes{sufficit_s3_maintenance_status};
my $action = $PVE::RESTHandler::routes{sufficit_s3_maintenance_run};
for my $method ($dashboard, $action) {
    is_deeply($method->{permissions}->{check}, ['perm', '/storage', ['Datastore.Allocate']], 'manutenção administrativa');
    ok($method->{protected}, 'rota protegida');
    is($method->{proxyto}, 'node', 'opera no nó selecionado');
}
my %src = (storage => 'lab', node => 'a');
my $run = sub { $action->{code}->({%src, operation => shift, @_}) };
my $status = sub { $dashboard->{code}->({%src}) };
is_deeply($status->()->{pending}, [], 'nenhum envio pendente');
ok(!eval { $run->('prepare', name => 'invalido'); 1 }, 'preparação valida o nome antes de iniciar');
is($run->('audit', orphans => 1), 'UPID:lab', 'auditoria em tarefa nativa');
is($status->()->{report}->{checked}, 1, 'relatório disponível no painel');
is($status->()->{report}->{orphan_scan}, 'finished', 'listagem adicional executada');
ok(!exists($status->()->{report}->{scope}), 'oculta detalhes de conexão');
is($run->('audit-on', full => 1), 'UPID:lab', 'programação local');
ok($status->()->{scheduled} && $status->()->{full}, 'auditoria com SHA programada');
$run->('audit-off');
ok(!$status->()->{scheduled}, 'agenda desativada');
is($run->('prepare', name => $old), 'UPID:lab', 'preparo em tarefa nativa');
ok(-f "$lab/a/lab/restore/$old", 'cópia preparada no cache');
is_deeply($status->()->{downloads}, [], 'sem download após a tarefa');
require PVE::Notify;
PVE::Storage::Custom::SufficitS3Plugin::_notify($cfg, 'lab', 'test');
is(scalar @PVE::Notify::events, 0, 'sem envio por padrão');
PVE::Storage::Custom::SufficitS3Plugin::_notify({%$cfg, 'ss3-notify'=>1}, 'lab', 'test');
is_deeply($PVE::Notify::events[0]->[2], {hostname=>'alpha',storage=>'lab',type=>'sufficit-s3'}, 'notificação com metadados do nó e storage');
is($reading->{nodes}->[0]->{read}, 'ok', 'GET parcial de backup existente');
begin($ct);
write_dump(1);
my $ct_hash = digest("$dir/$ct");
finish();
begin($big);
write_dump(34);
my $vm_hash = digest("$dir/$big");
my $result = prune(0);
is_deeply([sort map { $_->{mark} } @$result], ['keep','protected'], 'publica antes do prune');
finish();

switch_node('b');
my $byvm = listing(101);
is(scalar @$byvm, 2, 'filtra por VMID em outro nó');
is($byvm->[0]->{vmid}, 101, 'proprietário');
is($byvm->[0]->{format}, 'vma.zst', 'formato com compressão');
ok($byvm->[0]->{ctime} > 0, 'data');
is($byvm->[0]->{notes}, "vm \x{e7}", 'notas compartilhadas');
is($byvm->[0]->{protected}, 1, 'proteção compartilhada');
ok(!eval {$class->free_image('lab', $cfg, "backup/$old"); 1}, 'exclusão recusada');
for my $test ([$big, $vm_hash, 101], [$ct, $ct_hash, 202]) {
    my ($file, $hash, $id) = @$test;
    my $volid = "lab:backup/$file";
    my ($path, $owner, $kind) = PVE::Storage::path($config, $volid);
    is($owner, $id, "VMID $id no caminho de restauração");
    is($kind, 'backup', 'tipo backup');
    ok(!-e $path, 'cache vazio');
    my $actual = PVE::Storage::abs_filesystem_path($config, $volid);
    is($actual, "$lab/b/lab/restore/$file", 'PVE ativa no segundo nó');
    is(digest($actual), $hash, 'SHA-256 igual ao nó A');
}
$class->update_volume_attribute($cfg, 'lab', "backup/$old", 'protected', 0);
is_deeply([sort map { $_->{mark} } @{prune(1)}], ['keep','remove'], 'dry-run keep-last=1');
is(scalar @{listing()}, 3, 'dry-run não apagou nada');
switch_node('a');
begin('vzdump-qemu-101-2026_12_04-00_00_00.vma.zst');
write_dump(1);
rename "$lab/priv/lab.json", "$lab/priv/offline" or die $!;
ok(!eval {prune(0); 1}, 'sem credencial não executa prune');
hook('backup-abort');
hook('job-abort');
ok(-s "$dir/$name", 'falha conserva o dump');
rename "$lab/priv/offline", "$lab/priv/lab.json" or die $!;
is(scalar @{listing()}, 3, 'acervo intacto após falha');
begin('vzdump-qemu-101-2026_12_05-00_00_00.vma.zst');
write_dump(1);
eval {prune(0)};
like($@, qr/AccessDenied/, 'falha HTTP 403 na publicação do catálogo chega ao PVE');
hook('backup-abort');
hook('job-abort');
ok(-s "$dir/$name", 'dump local preservado mesmo após o envio dos dados');
is(scalar @{listing()}, 3, 'nenhum backup parcial visível e nenhuma remoção');
begin($old);
write_dump(1);
ok(!eval {hook('backup-end');1}, 'colisão não sobrescreve o arquivo remoto');
hook('backup-abort');
hook('job-abort');
prune(0);
is(scalar @{listing()}, 2, 'retém apenas VM mais recente e o CT');
is(listing(101)->[0]->{volid}, "lab:backup/$big", 'arquivo mais novo preservado');
done_testing();
