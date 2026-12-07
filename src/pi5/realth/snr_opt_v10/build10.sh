#!/bin/bash
# HOMARD V10: build the workers on the Pi as the ordinary user (run only BETWEEN rail jobs).
#   cpaveh10_sys  system OpenSSL 3.5.6 (headers from the libssl-dev package file, no installation) + system GnuTLS 3.8.9
#   cpaveh10_30   pinned OpenSSL 3.0.22 (static, built by build_ossl30.sh)
set -eu
cd "$HOME/homard-v10"
INC=$HOME/homard-v9/ssl/root/usr/include
ARCH=$(gcc -dumpmachine)
gcc -O2 -Wall -Wextra -pthread -DWITH_GNUTLS -I"$INC" -I"$INC/$ARCH" -o cpaveh10_sys cpaveh10.c /usr/lib/$ARCH/libcrypto.so.3 /usr/lib/$ARCH/libgnutls.so.30
gcc -O2 -Wall -Wextra -pthread -Ipfx/ossl30/include -o cpaveh10_30 cpaveh10.c pfx/ossl30/lib/libcrypto.a -ldl
sha256sum cpaveh10.c cpaveh10_sys cpaveh10_30
