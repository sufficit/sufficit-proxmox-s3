# SPDX-License-Identifier: MIT-0
package PVE::Storage::Plugin;
use strict;
use warnings;
sub check_config {return {%{$_[2]}}}
sub cluster_lock_storage {
    my ($class, $id, $shared, $timeout, $cb) = @_;
    die 'shared lock required' unless $shared;
    return $cb->();
}
1;
