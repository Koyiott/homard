"""AES-128 key schedule and the secret bytes V that sit 64 B from the attacker's bytes in OpenSSL GCM contexts."""
SBOX = bytes.fromhex(
    "637c777bf26b6fc53001672bfed7ab76ca82c97dfa5947f0add4a2af9ca472c0b7fd9326363ff7cc34a5e5f171d8311504c7"
    "23c31896059a071280e2eb27b27509832c1a1b6e5aa0523bd6b329e32f8453d100ed20fcb15b6acbbe394a4c58cfd0efaafb"
    "434d338545f9027f503c9fa851a3408f929d38f5bcb6da2110fff3d2cd0c13ec5f974417c4a77e3d645d197360814fdc222a"
    "908846eeb814de5e0bdbe0323a0a4906245cc2d3ac629195e479e7c8376d8dd54ea96c56f4ea657aae08ba78252e1ca6b4c6"
    "e8dd741f4bbd8b8a703eb5664803f60e613557b986c11d9ee1f8981169d98e949b1e87e9ce5528df8ca1890dbfe6426841992d"
    "0fb054bb16")


def expand128(key: bytes) -> bytes:
    w = bytearray(key) + bytearray(160)
    rc = 1
    for i in range(4, 44):
        t = bytearray(w[4 * (i - 1):4 * i])
        if i % 4 == 0:
            t = bytearray([SBOX[t[1]] ^ rc, SBOX[t[2]], SBOX[t[3]], SBOX[t[0]]])
            rc = ((rc << 1) ^ (0x1B if rc & 0x80 else 0)) & 0xFF
        for j in range(4):
            w[4 * i + j] = w[4 * (i - 4) + j] ^ t[j]
    return bytes(w)


def partner(cand: str, key: bytes) -> bytes:
    """V for OpenSSL GCM: 3.5.x pairs AAD/CT with rk0[8..15] rk1[0..6] | rk1[8..15] rk2[0..6]; 3.0.x with rk0[0..14] | rk1[0..14]."""
    w = expand128(key)
    if cand == "gcm35":
        return w[8:23] + w[24:39]
    if cand == "gcm30":
        return w[0:15] + w[16:31]
    raise ValueError(cand)
