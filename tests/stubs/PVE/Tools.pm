# SPDX-License-Identifier: MIT-0
package PVE::Tools;
use strict;
use warnings;
use IPC::Open3;
use Symbol qw(gensym);
sub run_command {
    my ($cmd, %opts) = @_;
    my $err = gensym;
    my $pid = open3(my $in, my $out, $err, @$cmd);
    print {$in} $opts{input};
    close $in;
    $opts{outfunc}->($_) while <$out>;
    $opts{errfunc}->($_) while <$err>;
    waitpid($pid, 0);
    die "RPC error" if $?;
}
1;
