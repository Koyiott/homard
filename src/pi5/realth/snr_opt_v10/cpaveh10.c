/* cpaveh10.c — HOMARD V10: harness-side SNR optimisation of the unmodified library vehicles.
 *
 * Unprivileged (uid 1000), experimenter-owned memory only, PUBLISHED synthetic keys only (both keys are
 * derived from --seed and printed by `info`; nothing here is secret).  The library code is never changed:
 * every knob below is a choice of the calling harness.
 *
 *   VEHICLES (ring of contexts, public input G at rest exactly 64 B from key-derived bytes V, same lanes)
 *     gcm    OpenSSL EVP aes-128-gcm decrypt: DecryptInit(iv=i) + AAD G[0..14] + CT G[15..29] + SET_TAG + Final
 *            api=1: no SET_TAG/Final;  api=2: DecryptInit + AAD only (G stays in Xi: geometry control)
 *     cmac   OpenSSL EVP_MAC CMAC(AES-128-CBC): init(reset) + update(G,15) + final;  api=1: no final (k2 never read)
 *     ccm    OpenSSL EVP aes-128-ccm encrypt, plaintext solved so that TAG[8..15] = G
 *     gt256  GnuTLS aes-256-gcm: set_iv(G,12) + decrypt2(16) + tag;  api=1: set_iv + tag;  api=2: set_iv only
 *   Ring S is keyed with K_S, ring P with K_P (public-data control; designs are V_P-neutral).
 *
 *   HARNESS KNOBS (`vcfg key=value ...`)
 *     thr   1..3  victim threads; thread t walks contexts [t*m, (t+1)*m) of the ring (never a shared context)
 *     mixp  1     threads 1.. walk the OTHER ring (unrelated key: interference instead of coherent addition)
 *     ord   0 ascending | 1 descending | 2 fixed random permutation
 *     api   see above
 *     pf    software prefetch of the context that is pfd ops ahead, issued by the harness on its own heap:
 *           0 none | 1 pair lines only (G line then V line, ascending) | 2 every line of the context EXCEPT
 *           the pair | 3 every line, ascending | 4 pair first, then the rest
 *     pfd   look-ahead in ops (default 8);  pfb  burst: the next pfb contexts are prefetched together every
 *           pfb ops (alternating G,V,G,V... stream);  pft 0 PRFM | 1 one-byte load
 *   `galt <lo> <hi>` + `alt <half_us> <pat>`: the victim alternates between two public inputs on its own
 *     clock (level of half-period k = bit k%4 of pat), so one run carries both members of a pair.
 *   --aoff K: OpenSSL allocations come from a caller-supplied allocator (CRYPTO_set_mem_functions); two more
 *     rings SA / PA (same keys as S / P) are built with it returning addresses = K mod 64, so every context of
 *     those rings has the same byte-lane layout.  `ring S|P|SA|PA` selects.
 *   `design a b`: only bytes [a,b) of G differ between the two members (segment-specific excitation).
 *
 *   HELPER (--hcpu): none | spin | stream | flush (DC CIVAC on the located G/V lines: ORACLE) | steal, as V9.
 * Protocol, PMU counters and reply format follow cpaveh9.c.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <linux/perf_event.h>
#include <openssl/core_names.h>
#include <openssl/crypto.h>
#include <openssl/evp.h>
#include <openssl/opensslv.h>
#include <pthread.h>
#include <sched.h>
#include <setjmp.h>
#include <signal.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

#if OPENSSL_VERSION_NUMBER >= 0x30500000L
#define LAYOUT "3.5"
#define IS35 1
#elif OPENSSL_VERSION_NUMBER >= 0x30000000L
#define LAYOUT "3.0"
#define IS35 0
#else
#error "OpenSSL >= 3.0 required"
#endif

#ifdef WITH_GNUTLS
typedef struct { void *data; unsigned size; } gnutls_datum_t;
typedef void *gnutls_cipher_hd_t;
int gnutls_cipher_init(gnutls_cipher_hd_t *, int, const gnutls_datum_t *, const gnutls_datum_t *);
int gnutls_cipher_decrypt2(gnutls_cipher_hd_t, const void *, size_t, void *, size_t);
int gnutls_cipher_tag(gnutls_cipher_hd_t, void *, size_t);
void gnutls_cipher_set_iv(gnutls_cipher_hd_t, void *, size_t);
const char *gnutls_check_version(const char *);
#define GNUTLS_CIPHER_AES_256_GCM 11
#endif

#define PAGE 16384u
#define KLMAX 32
#define NEV 6
#define MAXL 4
#define NVMAX 3
#define CHUNK 32
enum { RS, RP, R_SA, R_PA };
static const char *RN[] = {"S", "P", "SA", "PA"};
enum { V_GCM, V_CMAC, V_CCM, V_GT256 };
enum { HM_NONE, HM_SPIN, HM_STREAM, HM_FLUSH, HM_STEAL };
enum { PF_NONE, PF_PAIR, PF_REST, PF_ALL, PF_PAIRREST };
static const char *HMN[] = {"none", "spin", "stream", "flush", "steal"};

typedef struct {
    uint8_t key[KLMAX], V[64];
    void **h;                                 /* library handles */
    uint8_t (*ccmP[2])[16];                   /* ccm: solved plaintext per context, per alternation level */
    uint8_t *(*gl)[MAXL], *(*vl)[MAXL];       /* per context: cache lines that hold G / V at rest */
    uint8_t **va;                             /* per context: address of the first partner byte */
    uintptr_t *pl;                            /* per context: lowest pair line | number of pair lines */
    uintptr_t *xt;                            /* per context: first line of its memory | number of lines */
    size_t located, regular, straddle;
    long stride_med;
    double xlines;
    int sign;
} ring_t;
typedef struct {
    int mode;
    size_t size;
    unsigned stride, off, lines;
    int wr, fopa, fopb, sw, quiet, dsb, threads;
    unsigned fsel;
    long lag;
    unsigned period_us;
    double duty;
    unsigned spin;
} hcfg_t;
typedef struct { int thr, mixp, ord, api, pf, pfd, pfb, pft; } vcfg_t;
typedef struct { uint8_t out[128], tag[64]; } __attribute__((aligned(256))) scratch_t;

static const char *veh = "gcm";
static int vehid = V_GCM, kl = 16;
static size_t Mmax = 8192, hbuf_bytes = 64u << 20;
static int vlen, span, ccpu = 0, aoff = -1;
static int vcpus[NVMAX] = {2, 3, 1}, nv = 3;
static int hcpus[3] = {3, -1, -1}, nh = 1, hcpu = 3;
static unsigned evcode[NEV] = {0x37, 0x29, 0x17, 0x18, 0x19, 0x03};
static const char *evname[NEV] = {"ll_cache_miss_rd", "l3d_cache_allocate", "l2d_cache_refill", "l2d_cache_wb", "bus_access", "l1d_cache_refill"};

static ring_t R[4];
static int nr = 2, al_align;
static uint8_t *hbuf;
static uint8_t Gset[2][64];
static int cur = RS, victim_on = 1;
static size_t Mact = 16;
static hcfg_t H = {.mode = HM_NONE, .size = 8u << 20, .stride = 64, .lines = 1, .fsel = 3, .duty = 1.0, .quiet = 1, .dsb = 1};
static vcfg_t VC = {.thr = 1, .pfd = 8, .pfb = 1};
static struct { uint64_t half_ns; unsigned pat; } ALT;
static uint32_t *PERM[NVMAX];
static size_t perm_m;
static scratch_t SC[NVMAX + 1];
static atomic_int vrun, hrun, hactive, quit, publish, hgen, hdone, vgen, vdone;
static atomic_size_t vpos;
static struct { atomic_ulong v; char pad[56]; } __attribute__((aligned(64))) vlive[NVMAX];
static atomic_ulong hiters_live;
static unsigned long vops[NVMAX], hiters;
static uint64_t vel_ns[NVMAX], hel_ns, sink, t_start;
static int dc_ok = 1, zva_ok = 1;
static char errbuf[256];

static uint64_t rs = 88172645463325252ull;
static uint64_t rnd(void) { rs ^= rs << 13; rs ^= rs >> 7; rs ^= rs << 17; return rs; }
static int popc(uint8_t x) { return __builtin_popcount(x); }
static int hd(const uint8_t *a, const uint8_t *b, int n) { int d = 0; for (int i = 0; i < n; i++) d += popc(a[i] ^ b[i]); return d; }
static int hw(const uint8_t *a, int n) { int d = 0; for (int i = 0; i < n; i++) d += popc(a[i]); return d; }
static int fail(const char *w) { snprintf(errbuf, sizeof errbuf, "%s: %s", w, strerror(errno)); return -1; }
static uint64_t now(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC_RAW, &t); return (uint64_t)t.tv_sec * 1000000000ull + (uint64_t)t.tv_nsec; }
static int pin(int c) { if (c < 0) return 0; cpu_set_t s; CPU_ZERO(&s); CPU_SET(c, &s); return sched_setaffinity(0, sizeof s, &s); }
static void hex(const uint8_t *b, int n) { for (int i = 0; i < n; i++) printf("%02x", b[i]); }
static int unhex(const char *s, uint8_t *b, int n)
{
    if (strlen(s) < (size_t)(2 * n)) return -1;
    for (int i = 0; i < n; i++) { unsigned v; if (sscanf(s + 2 * i, "%2x", &v) != 1) return -1; b[i] = (uint8_t)v; }
    return s[2 * n] == 0 || s[2 * n] == '\n' || s[2 * n] == ' ' ? 0 : -1;
}

/* ---- caller-supplied allocator (OpenSSL public API): every block starts at aoff mod 64 */
static void *al_malloc(size_t n, const char *f, int l)
{
    (void)f; (void)l;
    if (!n) return NULL;
    uint8_t *raw = malloc(n + (al_align ? 144 : 16));
    if (!raw) return NULL;
    uintptr_t u = al_align ? (((uintptr_t)raw + 16 + 63) & ~63ul) + (uintptr_t)aoff : (uintptr_t)raw + 16;
    ((void **)u)[-1] = raw;
    ((size_t *)u)[-2] = n;
    return (void *)u;
}
static void al_free(void *p, const char *f, int l) { (void)f; (void)l; if (p) free(((void **)p)[-1]); }
static void *al_realloc(void *p, size_t n, const char *f, int l)
{
    if (!p) return al_malloc(n, f, l);
    if (!n) { al_free(p, f, l); return NULL; }
    void *q = al_malloc(n, f, l);
    if (!q) return NULL;
    size_t o = ((size_t *)p)[-2];
    memcpy(q, p, o < n ? o : n);
    al_free(p, f, l);
    return q;
}

/* ---- EL0 cache maintenance (helper oracle only) */
static inline void dc_civac(void *p) { __asm__ volatile("dc civac, %0" : : "r"(p) : "memory"); }
static inline void dc_cvac(void *p) { __asm__ volatile("dc cvac, %0" : : "r"(p) : "memory"); }
static inline void dc_zva(void *p) { __asm__ volatile("dc zva, %0" : : "r"(p) : "memory"); }
static inline void dsb_ish(void) { __asm__ volatile("dsb ish" : : : "memory"); }
static sigjmp_buf sj;
static void on_sigill(int s) { (void)s; siglongjmp(sj, 1); }
static void dc_selftest(void)
{
    uint8_t *p = aligned_alloc(PAGE, PAGE);
    memset(p, 0x11, PAGE);
    struct sigaction sa = {.sa_handler = on_sigill}, old;
    sigaction(SIGILL, &sa, &old);
    if (sigsetjmp(sj, 1) == 0) { dc_cvac(p); dc_civac(p); dsb_ish(); } else dc_ok = 0;
    if (sigsetjmp(sj, 1) == 0) {
        uint64_t dczid;
        __asm__ volatile("mrs %0, dczid_el0" : "=r"(dczid));
        if ((dczid & 0x1f) != 4) zva_ok = 0;
        else { dc_zva(p + 64); if (p[64] || p[127] || p[128] != 0x11) zva_ok = 0; }
    } else zva_ok = 0;
    sigaction(SIGILL, &old, NULL);
    free(p);
}

/* ---- per-thread PMU (own threads, user mode only) */
typedef struct { int fd[NEV + 1]; int ok; } pmu_t;
typedef struct { uint64_t v[NEV + 1], ena, run; } pmuval_t;
static pmu_t PV[NVMAX], PH;
static int pmu_type = -1, pmu_want = 1;
static void pmu_open(pmu_t *p)
{
    p->ok = 0;
    for (int i = 0; i <= NEV; i++) p->fd[i] = -1;
    if (!pmu_want) return;
    if (pmu_type < 0) {
        FILE *f = fopen("/sys/bus/event_source/devices/armv8_cortex_a76/type", "r");
        if (!f || fscanf(f, "%d", &pmu_type) != 1) pmu_type = PERF_TYPE_RAW;
        if (f) fclose(f);
    }
    for (int i = 0; i <= NEV; i++) {
        struct perf_event_attr a;
        memset(&a, 0, sizeof a);
        a.size = sizeof a;
        if (i == 0) { a.type = PERF_TYPE_HARDWARE; a.config = PERF_COUNT_HW_CPU_CYCLES; }
        else { a.type = (uint32_t)pmu_type; a.config = evcode[i - 1]; }
        a.exclude_kernel = 1; a.exclude_hv = 1;
        a.read_format = PERF_FORMAT_GROUP | PERF_FORMAT_TOTAL_TIME_ENABLED | PERF_FORMAT_TOTAL_TIME_RUNNING;
        p->fd[i] = (int)syscall(SYS_perf_event_open, &a, 0, -1, i ? p->fd[0] : -1, 0);
        if (p->fd[i] < 0) return;
    }
    p->ok = 1;
}
static void pmu_read(pmu_t *p, pmuval_t *o)
{
    uint64_t b[3 + NEV + 1];
    memset(o, 0, sizeof *o);
    if (!p->ok || read(p->fd[0], b, sizeof b) != (ssize_t)sizeof b) return;
    o->ena = b[1]; o->run = b[2];
    for (int i = 0; i <= NEV; i++) o->v[i] = b[3 + i];
}
static void pmu_read_v(pmuval_t *o)              /* sum over the victim threads */
{
    memset(o, 0, sizeof *o);
    for (int t = 0; t < nv; t++) {
        pmuval_t x;
        pmu_read(&PV[t], &x);
        for (int i = 0; i <= NEV; i++) o->v[i] += x.v[i];
        o->ena += x.ena; o->run += x.run;
    }
}

/* ---- independent AES key expansion (partner bytes); AES ECB through the library only for derived values */
static const uint8_t sb[256] = {
0x63,0x7c,0x77,0x7b,0xf2,0x6b,0x6f,0xc5,0x30,0x01,0x67,0x2b,0xfe,0xd7,0xab,0x76,0xca,0x82,0xc9,0x7d,0xfa,0x59,0x47,0xf0,0xad,0xd4,0xa2,0xaf,0x9c,0xa4,0x72,0xc0,
0xb7,0xfd,0x93,0x26,0x36,0x3f,0xf7,0xcc,0x34,0xa5,0xe5,0xf1,0x71,0xd8,0x31,0x15,0x04,0xc7,0x23,0xc3,0x18,0x96,0x05,0x9a,0x07,0x12,0x80,0xe2,0xeb,0x27,0xb2,0x75,
0x09,0x83,0x2c,0x1a,0x1b,0x6e,0x5a,0xa0,0x52,0x3b,0xd6,0xb3,0x29,0xe3,0x2f,0x84,0x53,0xd1,0x00,0xed,0x20,0xfc,0xb1,0x5b,0x6a,0xcb,0xbe,0x39,0x4a,0x4c,0x58,0xcf,
0xd0,0xef,0xaa,0xfb,0x43,0x4d,0x33,0x85,0x45,0xf9,0x02,0x7f,0x50,0x3c,0x9f,0xa8,0x51,0xa3,0x40,0x8f,0x92,0x9d,0x38,0xf5,0xbc,0xb6,0xda,0x21,0x10,0xff,0xf3,0xd2,
0xcd,0x0c,0x13,0xec,0x5f,0x97,0x44,0x17,0xc4,0xa7,0x7e,0x3d,0x64,0x5d,0x19,0x73,0x60,0x81,0x4f,0xdc,0x22,0x2a,0x90,0x88,0x46,0xee,0xb8,0x14,0xde,0x5e,0x0b,0xdb,
0xe0,0x32,0x3a,0x0a,0x49,0x06,0x24,0x5c,0xc2,0xd3,0xac,0x62,0x91,0x95,0xe4,0x79,0xe7,0xc8,0x37,0x6d,0x8d,0xd5,0x4e,0xa9,0x6c,0x56,0xf4,0xea,0x65,0x7a,0xae,0x08,
0xba,0x78,0x25,0x2e,0x1c,0xa6,0xb4,0xc6,0xe8,0xdd,0x74,0x1f,0x4b,0xbd,0x8b,0x8a,0x70,0x3e,0xb5,0x66,0x48,0x03,0xf6,0x0e,0x61,0x35,0x57,0xb9,0x86,0xc1,0x1d,0x9e,
0xe1,0xf8,0x98,0x11,0x69,0xd9,0x8e,0x94,0x9b,0x1e,0x87,0xe9,0xce,0x55,0x28,0xdf,0x8c,0xa1,0x89,0x0d,0xbf,0xe6,0x42,0x68,0x41,0x99,0x2d,0x0f,0xb0,0x54,0xbb,0x16};
static void expand(const uint8_t *k, int n, uint8_t *w)
{
    int nk = n / 4, tot = 4 * (nk + 7);
    uint8_t rc = 1;
    memcpy(w, k, (size_t)n);
    for (int i = nk; i < tot; i++) {
        uint8_t t[4];
        memcpy(t, w + 4 * (i - 1), 4);
        if (i % nk == 0) {
            uint8_t u = t[0];
            t[0] = sb[t[1]] ^ rc; t[1] = sb[t[2]]; t[2] = sb[t[3]]; t[3] = sb[u];
            rc = (uint8_t)((rc << 1) ^ ((rc & 0x80) ? 0x1b : 0));
        } else if (nk > 6 && i % nk == 4) {
            for (int j = 0; j < 4; j++) t[j] = sb[t[j]];
        }
        for (int j = 0; j < 4; j++) w[4 * i + j] = w[4 * (i - nk) + j] ^ t[j];
    }
}
static EVP_CIPHER_CTX *ecbE, *ecbD;
static void ecb_key(const uint8_t *k)
{
    if (!ecbE) { ecbE = EVP_CIPHER_CTX_new(); ecbD = EVP_CIPHER_CTX_new(); }
    EVP_EncryptInit_ex(ecbE, EVP_aes_128_ecb(), NULL, k, NULL);
    EVP_DecryptInit_ex(ecbD, EVP_aes_128_ecb(), NULL, k, NULL);
    EVP_CIPHER_CTX_set_padding(ecbE, 0);
    EVP_CIPHER_CTX_set_padding(ecbD, 0);
}
static void aesE(const uint8_t *in, uint8_t *out) { int ol; EVP_EncryptUpdate(ecbE, out, &ol, in, 16); }
static void aesD(const uint8_t *in, uint8_t *out) { int ol; EVP_DecryptUpdate(ecbD, out, &ol, in, 16); }
static void dbl(const uint8_t *in, uint8_t *out)
{
    uint8_t c = in[0] >> 7;
    for (int i = 0; i < 15; i++) out[i] = (uint8_t)((in[i] << 1) | (in[i + 1] >> 7));
    out[15] = (uint8_t)((in[15] << 1) ^ (c ? 0x87 : 0));
}
static void partner(const uint8_t *k, uint8_t *v)
{
    uint8_t w[240];
    memset(v, 0, 64);
    if (vehid == V_GCM) {
        expand(k, 16, w);
        if (IS35) { memcpy(v, w + 8, 15); memcpy(v + 15, w + 24, 15); }
        else { memcpy(v, w, 15); memcpy(v + 15, w + 16, 15); }
    } else if (vehid == V_CMAC) {
        uint8_t z[16] = {0}, L[16], k1[16], k2[16];
        ecb_key(k); aesE(z, L); dbl(L, k1); dbl(k1, k2);
        memcpy(v, k2, 15);
    } else if (vehid == V_CCM) {
        expand(k, 16, w);
        memcpy(v, w, 8);
    } else {
        expand(k, 32, w);
        memcpy(v, w + 12 * 16 + 8, 12);            /* rk12[8..15] || rk13[0..3] <-> IV[0..11] */
    }
}

/* CCM (nonce 12 -> L = 3, tag 16, no AAD, PT 16): tag = E(E(B0) ^ P) ^ E(A0).  Solve P so tag[8..15] = g. */
static const int CCM_PT = 16;
static void ccm_nonce(size_t i, uint8_t *n) { memset(n, 0, 12); memcpy(n, &i, sizeof i); n[11] = 0x5a; }
static void ccm_solve(size_t i, const uint8_t *g8, uint8_t *P)
{
    uint8_t n[12], B0[16], A0[16], X1[16], S0[16], t[16], T2[16];
    ccm_nonce(i, n);
    B0[0] = (uint8_t)(((16 - 2) / 2) << 3 | (3 - 1)); memcpy(B0 + 1, n, 12); B0[13] = 0; B0[14] = 0; B0[15] = (uint8_t)CCM_PT;
    A0[0] = 3 - 1; memcpy(A0 + 1, n, 12); A0[13] = A0[14] = A0[15] = 0;
    aesE(B0, X1); aesE(A0, S0);
    for (int j = 0; j < 8; j++) t[j] = (uint8_t)(0xc3 ^ (17 * j));
    memcpy(t + 8, g8, 8);
    for (int j = 0; j < 16; j++) T2[j] = t[j] ^ S0[j];
    aesD(T2, P);
    for (int j = 0; j < 16; j++) P[j] ^= X1[j];
}

/* ---- victim: the unchanged library calls */
static const uint8_t fixtag[16];
static inline void ring_op(ring_t *r, size_t i, const uint8_t *g, int api, int lvl, scratch_t *sc)
{
    int ol;
    uint8_t iv[16];
    switch (vehid) {
    case V_GCM: {
        EVP_CIPHER_CTX *c = r->h[i];
        memset(iv, 0, 12); memcpy(iv, &i, sizeof i);
        EVP_DecryptInit_ex(c, NULL, NULL, NULL, iv);
        EVP_DecryptUpdate(c, NULL, &ol, g, 15);
        if (api == 2) break;
        EVP_DecryptUpdate(c, sc->out, &ol, g + 15, 15);
        if (api == 1) break;
        EVP_CIPHER_CTX_ctrl(c, EVP_CTRL_GCM_SET_TAG, 16, (void *)fixtag);
        EVP_DecryptFinal_ex(c, sc->out + 64, &ol);
        break;
    }
    case V_CMAC: {
        size_t ol2;
        EVP_MAC_CTX *c = r->h[i];
        EVP_MAC_init(c, NULL, 0, NULL);
        EVP_MAC_update(c, g, 15);
        if (api == 1) break;
        EVP_MAC_final(c, sc->tag, &ol2, 16);
        break;
    }
    case V_CCM: {
        EVP_CIPHER_CTX *c = r->h[i];
        ccm_nonce(i, iv);
        EVP_EncryptInit_ex(c, NULL, NULL, NULL, iv);
        EVP_EncryptUpdate(c, NULL, &ol, NULL, CCM_PT);
        EVP_EncryptUpdate(c, sc->out, &ol, r->ccmP[lvl][i], CCM_PT);
        EVP_EncryptFinal_ex(c, sc->out + 64, &ol);
        EVP_CIPHER_CTX_ctrl(c, EVP_CTRL_AEAD_GET_TAG, 16, sc->tag);
        break;
    }
#ifdef WITH_GNUTLS
    case V_GT256: {
        gnutls_cipher_hd_t c = r->h[i];
        gnutls_cipher_set_iv(c, (void *)g, 12);
        if (api == 2) break;
        if (api == 0) gnutls_cipher_decrypt2(c, sc->tag + 32, 16, sc->out, 16);
        gnutls_cipher_tag(c, sc->tag, 16);
        break;
    }
#endif
    default: break;
    }
}
static inline void pf_ctx(const vcfg_t *c, const ring_t *r, size_t j, uint64_t *acc)
{
    const uintptr_t pw = r->pl[j], xw = r->xt[j];
    const uintptr_t p0 = pw & ~63ul, x0 = xw & ~63ul;
    const unsigned pn = (unsigned)(pw & 63), xn = (unsigned)(xw & 63);
#define TOUCH(a) do { if (c->pft) *acc += *(volatile const uint8_t *)(a); else __builtin_prefetch((const void *)(a), 0, 3); } while (0)
    if (c->pf == PF_PAIR || c->pf == PF_PAIRREST)
        for (unsigned k = 0; k < pn; k++) TOUCH(p0 + 64 * k);
    if (c->pf == PF_REST || c->pf == PF_PAIRREST)
        for (unsigned k = 0; k < xn; k++) { uintptr_t L = x0 + 64 * k; if (L - p0 < 64ul * pn) continue; TOUCH(L); }
    if (c->pf == PF_ALL)
        for (unsigned k = 0; k < xn; k++) TOUCH(x0 + 64 * k);
#undef TOUCH
}
static void *vloop(void *arg)
{
    const int t = (int)(intptr_t)arg;
    pin(vcpus[t]);
    pmu_open(&PV[t]);
    scratch_t *sc = &SC[t];
    uint64_t acc = 0;
    int mygen = 0;
    while (!atomic_load(&quit)) {
        if (atomic_load(&vrun) != 1 || atomic_load(&vgen) == mygen) { usleep(500); continue; }
        mygen = atomic_load(&vgen);
        const vcfg_t c = VC;
        if (t >= c.thr) {
            while (atomic_load_explicit(&vrun, memory_order_relaxed) == 1) usleep(500);
            atomic_fetch_add(&vdone, 1);
            continue;
        }
        ring_t *r = &R[(c.mixp && t > 0) ? (cur ^ 1) : cur];
        const size_t m = Mact, s0 = (size_t)t * m;
        const uint32_t *perm = PERM[t];
        const int pub = t == 0 && atomic_load(&publish);
        const uint64_t half = ALT.half_ns, t0 = t_start;
        const unsigned pat = ALT.pat;
        const uint8_t *g = Gset[0];
        size_t k = 0;
        unsigned long n = 0;
        int lvl = 0;
#define IDX(kk) (c.ord == 0 ? s0 + (kk) : c.ord == 1 ? s0 + m - 1 - (kk) : s0 + perm[(kk)])
        const uint64_t a = now();
        while (atomic_load_explicit(&vrun, memory_order_relaxed) == 1) {
            for (int q = 0; q < CHUNK; q++) {
                if (c.pf && (c.pfb <= 1 || k % (size_t)c.pfb == 0))
                    for (int b = 0; b < c.pfb; b++) { size_t kk = k + (size_t)c.pfd + (size_t)b; while (kk >= m) kk -= m; pf_ctx(&c, r, IDX(kk), &acc); }
                const size_t i = IDX(k);
                ring_op(r, i, g, c.api, lvl, sc);
                if (pub) atomic_store_explicit(&vpos, i, memory_order_relaxed);
                if (++k >= m) k = 0;
            }
            n += CHUNK;
            atomic_store_explicit(&vlive[t].v, n, memory_order_relaxed);
            if (half) { lvl = (int)((pat >> (((now() - t0) / half) & 3)) & 1); g = Gset[lvl]; }
        }
#undef IDX
        vel_ns[t] = now() - a;
        vops[t] = n;
        sink ^= acc;
        atomic_fetch_add(&vdone, 1);
    }
    return NULL;
}

static int ring_new(ring_t *r, const uint8_t *key)
{
    memcpy(r->key, key, (size_t)kl);
    partner(key, r->V);
    r->gl = calloc(Mmax, sizeof *r->gl);
    r->vl = calloc(Mmax, sizeof *r->vl);
    r->va = calloc(Mmax, sizeof *r->va);
    r->pl = calloc(Mmax, sizeof *r->pl);
    r->xt = calloc(Mmax, sizeof *r->xt);
    r->h = calloc(Mmax + 1, sizeof *r->h);
    if (vehid == V_CCM) { r->ccmP[0] = calloc(Mmax, 16); r->ccmP[1] = calloc(Mmax, 16); }
    EVP_MAC *mac = NULL;
    if (vehid == V_CMAC && !(mac = EVP_MAC_fetch(NULL, "CMAC", NULL))) return fail("EVP_MAC_fetch");
    OSSL_PARAM p[2] = {OSSL_PARAM_construct_utf8_string(OSSL_MAC_PARAM_CIPHER, "AES-128-CBC", 0), OSSL_PARAM_construct_end()};
    for (size_t i = 0; i < Mmax; i++) {
        if (vehid == V_GCM) {
            EVP_CIPHER_CTX *c = EVP_CIPHER_CTX_new();
            if (!c || !EVP_DecryptInit_ex(c, EVP_aes_128_gcm(), NULL, key, NULL)) return fail("gcm init");
            r->h[i] = c;
        } else if (vehid == V_CCM) {
            EVP_CIPHER_CTX *c = EVP_CIPHER_CTX_new();
            if (!c || !EVP_EncryptInit_ex(c, EVP_aes_128_ccm(), NULL, NULL, NULL)
                || !EVP_CIPHER_CTX_ctrl(c, EVP_CTRL_AEAD_SET_IVLEN, 12, NULL)
                || !EVP_CIPHER_CTX_ctrl(c, EVP_CTRL_AEAD_SET_TAG, 16, NULL)
                || !EVP_EncryptInit_ex(c, NULL, NULL, key, NULL)) return fail("ccm init");
            r->h[i] = c;
        } else if (vehid == V_CMAC) {
            EVP_MAC_CTX *c = EVP_MAC_CTX_new(mac);
            if (!c || !EVP_MAC_init(c, key, 16, p)) return fail("cmac init");
            r->h[i] = c;
        } else {
#ifdef WITH_GNUTLS
            uint8_t iv0[12] = {0};
            gnutls_datum_t K = {(void *)key, 32}, I = {(void *)iv0, 12};
            gnutls_cipher_hd_t c;
            if (gnutls_cipher_init(&c, GNUTLS_CIPHER_AES_256_GCM, &K, &I)) { errno = EINVAL; return fail("gnutls_cipher_init"); }
            r->h[i] = c;
#else
            errno = ENOSYS; return fail("built without GnuTLS");
#endif
        }
    }
    r->h[Mmax] = NULL;
    return 0;
}
/* Locate, for every context, the lines that hold G and V at rest.  Each context is run once with a
 * marker input (index, ~index, fixed tail); the worker's own writable heap is then scanned for the
 * ring's partner bytes with a valid marker exactly 64 B before or after.  Own process only. */
static void marker(size_t i, uint8_t *g)
{
    uint32_t a = (uint32_t)i, b = ~(uint32_t)i;
    for (int k = 0; k < 64; k++) g[k] = (uint8_t)(0xa5 ^ (29 * k));
    memcpy(g, &a, 4); memcpy(g + 4, &b, 4);
}
static int cmp_long(const void *a, const void *b) { long x = *(const long *)a, y = *(const long *)b; return (x > y) - (x < y); }
static void ring_locate(ring_t *r)
{
    uint8_t g[64], ref[64];
    int seg = vlen > 15 ? 15 : vlen, plus = 0, minus = 0;
    if (vehid == V_CCM) ecb_key(r->key);
    for (size_t i = 0; i < Mmax; i++) {
        marker(i, g);
        if (vehid == V_CCM) ccm_solve(i, g, r->ccmP[0][i]);
        ring_op(r, i, g, 0, 0, &SC[NVMAX]);
    }
    marker(0, ref);
    FILE *m = fopen("/proc/self/maps", "r");
    char line[512];
    r->located = 0;
    while (m && fgets(line, sizeof line, m)) {
        unsigned long a, b; char perm[8];
        if (sscanf(line, "%lx-%lx %7s", &a, &b, perm) != 3 || perm[0] != 'r' || perm[1] != 'w') continue;
        if (strstr(line, ".so") || strstr(line, "[stack]") || strstr(line, "cpaveh")) continue;
        if ((uint8_t *)a <= hbuf && hbuf < (uint8_t *)b) continue;
        for (unsigned long p = a + 64; p + 128 <= b; p++) {
            if (*(uint8_t *)p != r->V[0] || memcmp((void *)p, r->V, (size_t)seg)) continue;
            for (int sgn = -1; sgn <= 1; sgn += 2) {
                uint8_t *q = (uint8_t *)p + 64 * sgn;
                uint32_t x, y;
                memcpy(&x, q, 4); memcpy(&y, q + 4, 4);
                if (x != ~y || x >= Mmax || (seg > 8 && memcmp(q + 8, ref + 8, (size_t)seg - 8)) || r->gl[x][0]) continue;
                uintptr_t g0 = (uintptr_t)q & ~63ul, g1 = ((uintptr_t)q + (uintptr_t)span - 1) & ~63ul;
                uintptr_t v0 = p & ~63ul, v1 = (p + (uintptr_t)span - 1) & ~63ul;
                r->gl[x][0] = (uint8_t *)g0; if (g1 != g0) r->gl[x][1] = (uint8_t *)g1;
                r->vl[x][0] = (uint8_t *)v0; if (v1 != v0) r->vl[x][1] = (uint8_t *)v1;
                r->va[x] = (uint8_t *)p;
                uintptr_t lo = g0 < v0 ? g0 : v0, hi = g1 > v1 ? g1 : v1;
                r->pl[x] = lo | (((hi - lo) >> 6) + 1);
                if (g1 != g0) r->straddle++;
                r->located++;
                if (sgn > 0) plus++; else minus++;
            }
        }
    }
    if (m) fclose(m);
    r->sign = plus && !minus ? 1 : minus && !plus ? -1 : 0;
    /* memory of context i: from its handle to the next context's handle (contexts are created back to
     * back); if that is not a plausible single-context range, 12 lines before / 5 after the pair */
    long *st = calloc(Mmax, sizeof *st);
    size_t ns = 0;
    double xs = 0;
    for (size_t i = 0; i < Mmax; i++) {
        uintptr_t a = (uintptr_t)r->h[i] & ~63ul, b = i + 1 < Mmax ? (uintptr_t)r->h[i + 1] : 0, v = (uintptr_t)r->va[i];
        if (i + 1 < Mmax && r->va[i] && r->va[i + 1]) st[ns++] = (long)((uintptr_t)r->va[i + 1] - v);
        unsigned n;
        if (v && b > a && b - a <= 3968 && v >= a && v < b) { n = (unsigned)((b - 1 - a) >> 6) + 1; r->regular++; }
        else { a = ((v ? v : a) & ~63ul) - 12 * 64; n = 18; }
        if (n > 62) n = 62;
        r->xt[i] = a | n;
        xs += n;
    }
    qsort(st, ns, sizeof *st, cmp_long);
    r->stride_med = ns ? st[ns / 2] : 0;
    r->xlines = xs / (double)Mmax;
    free(st);
}

/* ---- helper (V9) */
static inline void line_op(const hcfg_t *c, const ring_t *r, size_t i, uint64_t *acc)
{
    for (int k = 0; k < MAXL; k++) {
        uint8_t *g = r->gl[i][k], *v = r->vl[i][k];
        if (c->mode == HM_FLUSH) {
            if (g && (c->fsel & 1)) { if (c->fopa) dc_cvac(g); else dc_civac(g); }
            if (v && (c->fsel & 2)) { if (c->fopb) dc_cvac(v); else dc_civac(v); }
        } else {
            if (g && (c->fsel & 1)) *acc += *(volatile uint8_t *)(g + 63);
            if (v && (c->fsel & 2)) *acc += *(volatile uint8_t *)(v + 63);
        }
    }
}
static void *hloop(void *arg)
{
    const int hi = (int)(intptr_t)arg;
    pin(hcpus[hi]);
    if (hi == 0) pmu_open(&PH);
    uint8_t *const hb = hbuf + (size_t)hi * (hbuf_bytes / (size_t)nh);
    uint64_t acc = 0;
    int mygen = 0;
    while (!atomic_load(&quit)) {
        if (atomic_load(&hrun) != 1 || atomic_load(&hgen) == mygen) { usleep(1000); continue; }
        mygen = atomic_load(&hgen);
        const hcfg_t c = H;
        if (c.threads > 0 && hi >= c.threads) {
            while (atomic_load_explicit(&hrun, memory_order_relaxed) == 1) usleep(1000);
            atomic_fetch_add(&hdone, 1);
            continue;
        }
        const ring_t *r = &R[cur];
        const size_t m = Mact;
        unsigned offs[256];
        int no = 0;
        if (c.mode == HM_STREAM)
            for (unsigned o = c.off; o + 64 * c.lines <= PAGE && no + (int)c.lines <= 256; o += c.stride)
                for (unsigned l = 0; l < c.lines; l++) offs[no++] = o + 64 * l;
        const size_t npages = c.size / PAGE ? c.size / PAGE : 1;
        size_t pg = 0, j = 0;
        unsigned long iters = 0;
        const uint64_t per_ns = (uint64_t)c.period_us * 1000ull;
        const uint64_t on_ns = c.duty < 1.0 && per_ns ? (uint64_t)((double)per_ns * c.duty) : 0;
        const uint64_t t0 = now();
        while (atomic_load_explicit(&hrun, memory_order_relaxed) == 1) {
            int active = atomic_load_explicit(&hactive, memory_order_relaxed);
            if (active && on_ns) active = ((now() - t0) % per_ns) < on_ns;
            if (c.mode == HM_NONE) { usleep(1000); continue; }
            if (!active) { if (c.quiet) for (volatile int k = 0; k < 64; k++) { } else usleep(100); continue; }
            switch (c.mode) {
            case HM_SPIN:
                for (volatile int k = 0; k < 256; k++) { }
                iters++;
                break;
            case HM_STREAM: {
                uint8_t *p = hb + pg * PAGE;
                for (int i = 0; i < no; i++) {
                    uint8_t *q = p + offs[i];
                    if (c.wr == 2) dc_zva(q);
                    else { volatile uint8_t *vq = q; uint8_t x = *vq; acc += x; if (c.wr == 1) *vq = x; }
                }
                iters += (unsigned long)no;
                if (++pg >= npages) pg = 0;
                break;
            }
            case HM_FLUSH:
            case HM_STEAL: {
                int n = 0;
                if (c.lag > 0) {
                    size_t vp = atomic_load_explicit(&vpos, memory_order_relaxed);
                    size_t tgt = (vp + m - ((size_t)c.lag % m)) % m;
                    while (j != tgt && n < 64) { line_op(&c, r, j, &acc); j = j + 1 >= m ? 0 : j + 1; n++; }
                } else {
                    for (; n < 32; n++) { line_op(&c, r, j, &acc); j = j + 1 >= m ? 0 : j + 1; }
                }
                if (n && c.dsb && c.mode == HM_FLUSH) dsb_ish();
                iters += (unsigned long)n;
                break;
            }
            }
            for (volatile unsigned k = 0; k < c.spin; k++) { }
            if (hi == 0) atomic_store_explicit(&hiters_live, iters, memory_order_relaxed);
        }
        if (hi == 0) { hel_ns = now() - t0; hiters = iters; }
        sink ^= acc;
        atomic_fetch_add(&hdone, 1);
    }
    return NULL;
}

/* ---- known-key design, as in V8/V9 */
static void flip_random(uint8_t *g, int a0, int b0, int want_one, int count)
{
    int n = 8 * (b0 - a0);
    while (count > 0) {
        int b = 8 * a0 + (int)(rnd() % (uint64_t)n);
        int bit = (g[b / 8] >> (7 - b % 8)) & 1;
        if (bit == want_one) { g[b / 8] ^= (uint8_t)(0x80 >> (b % 8)); count--; }
    }
}
/* bytes [a0,b0) carry the design (G_lo near V_S, G_hi = ~G_lo there, V_P-neutral there); the other bytes are
 * random and IDENTICAL in both members, so they cancel in every contrast */
static void design(uint8_t *lo, uint8_t *hi, int a0, int b0)
{
    const uint8_t *Vs = R[RS].V, *Vp = R[RP].V;
    int n = 8 * (b0 - a0), r = n / 64 > 1 ? n / 64 : 1;
    for (int i = 0; i < vlen; i++) lo[i] = (uint8_t)rnd();
    memcpy(lo + a0, Vs + a0, (size_t)(b0 - a0));
    int c = hw(lo + a0, b0 - a0);
    if (c > n / 2) flip_random(lo, a0, b0, 1, c - n / 2);
    else if (c < n / 2) flip_random(lo, a0, b0, 0, n / 2 - c);
    flip_random(lo, a0, b0, 1, r);
    flip_random(lo, a0, b0, 0, r);
    for (int guard = 0; guard < 4 * n; guard++) {
        int dp = hd(lo + a0, Vp + a0, b0 - a0) - n / 2;
        if (dp >= -1 && dp <= 1) break;
        int a = -1, b = -1, want_p1 = dp > 0 ? 0 : 1, want_p0 = dp > 0 ? 1 : 0;
        for (int t = 0; t < 64 * n && (a < 0 || b < 0); t++) {
            int x = 8 * a0 + (int)(rnd() % (uint64_t)n);
            int gb = (lo[x / 8] >> (7 - x % 8)) & 1, pb = (Vp[x / 8] >> (7 - x % 8)) & 1;
            if (a < 0 && gb == 1 && pb == want_p1) a = x;
            else if (b < 0 && gb == 0 && pb == want_p0) b = x;
        }
        if (a < 0 || b < 0) break;
        lo[a / 8] ^= (uint8_t)(0x80 >> (a % 8));
        lo[b / 8] ^= (uint8_t)(0x80 >> (b % 8));
    }
    for (int i = 0; i < vlen; i++) hi[i] = (i >= a0 && i < b0) ? (uint8_t)~lo[i] : lo[i];
}

static void pj(const char *name, const pmuval_t *a, const pmuval_t *b)
{
    printf("\"%s\":{\"cycles\":%" PRIu64, name, b->v[0] - a->v[0]);
    for (int i = 0; i < NEV; i++) printf(",\"%s\":%" PRIu64, evname[i], b->v[i + 1] - a->v[i + 1]);
    printf(",\"ena\":%" PRIu64 ",\"run\":%" PRIu64 "}", b->ena - a->ena, b->run - a->run);
}
static const char *libver(void)
{
#ifdef WITH_GNUTLS
    if (vehid == V_GT256) { static char b[64]; snprintf(b, sizeof b, "GnuTLS %s", gnutls_check_version(NULL)); return b; }
#endif
    return OpenSSL_version(OPENSSL_VERSION);
}
static void info(void)
{
    int pvok = 1;
    for (int t = 0; t < nv; t++) pvok &= PV[t].ok;
    printf("{\"ok\":true,\"schema\":\"homard-v10-worker-1\",\"vehicle\":\"%s\",\"layout\":\"%s\",\"library\":\"%s\",\"mmax\":%zu,"
           "\"stride\":1024,\"offa\":0,\"glen\":%d,\"klen\":%d,\"vcpus\":[%d,%d,%d],\"hcpu\":%d,\"helpers\":%d,\"hbuf\":%zu,\"uid\":%u,\"euid\":%u,\"dc_ok\":%d,\"zva_ok\":%d,"
           "\"pmu_victim\":%d,\"pmu_helper\":%d,\"aoff\":%d,\"located_S\":%zu,\"located_P\":%zu,\"sign_S\":%d,\"sign_P\":%d,\"layout_S\":%d,\"layout_P\":%d,"
           "\"stride_med_S\":%ld,\"regular_S\":%zu,\"straddle_S\":%zu,\"ctx_lines_S\":%.2f,\"stride_med_P\":%ld,\"regular_P\":%zu,\"straddle_P\":%zu,\"events\":[",
           veh, LAYOUT, libver(), Mmax, vlen, kl, vcpus[0], vcpus[1], vcpus[2], hcpu, nh, hbuf_bytes, (unsigned)getuid(), (unsigned)geteuid(), dc_ok, zva_ok,
           pvok, PH.ok, aoff, R[RS].located, R[RP].located, R[RS].sign, R[RP].sign, R[RS].located == Mmax && (nr < 3 || R[R_SA].located == Mmax), R[RP].located == Mmax && (nr < 4 || R[R_PA].located == Mmax),
           R[RS].stride_med, R[RS].regular, R[RS].straddle, R[RS].xlines, R[RP].stride_med, R[RP].regular, R[RP].straddle);
    for (int i = 0; i < NEV; i++) printf("%s\"%s\"", i ? "," : "", evname[i]);
    printf("],\"rings\":%d", nr);
    for (int k = 2; k < nr; k++)
        printf(",\"located_%s\":%zu,\"sign_%s\":%d,\"stride_med_%s\":%ld,\"regular_%s\":%zu,\"straddle_%s\":%zu",
               RN[k], R[k].located, RN[k], R[k].sign, RN[k], R[k].stride_med, RN[k], R[k].regular, RN[k], R[k].straddle);
    printf(",\"K_S\":\""); hex(R[RS].key, kl); printf("\",\"K_P\":\""); hex(R[RP].key, kl);
    printf("\",\"V_S\":\""); hex(R[RS].V, vlen); printf("\",\"V_P\":\""); hex(R[RP].V, vlen); printf("\"}\n");
}
static int parse_helper(char *s, hcfg_t *h)
{
    hcfg_t c = {.mode = HM_NONE, .size = 8u << 20, .stride = 64, .off = 0, .lines = 1, .wr = 0, .fopa = 0, .fopb = 0, .sw = 0, .quiet = 1, .dsb = 1,
                .fsel = 3, .lag = 0, .period_us = 0, .duty = 1.0, .spin = 0};
    for (char *t = strtok(s, " "); t; t = strtok(NULL, " ")) {
        char *e = strchr(t, '=');
        if (!e) return -1;
        *e++ = 0;
        if (!strcmp(t, "mode")) { int k; for (k = 0; k < 5; k++) if (!strcmp(e, HMN[k])) break; if (k == 5) return -1; c.mode = k; }
        else if (!strcmp(t, "size")) c.size = strtoul(e, NULL, 0);
        else if (!strcmp(t, "stride")) c.stride = (unsigned)strtoul(e, NULL, 0);
        else if (!strcmp(t, "off")) c.off = (unsigned)strtoul(e, NULL, 0);
        else if (!strcmp(t, "lines")) c.lines = (unsigned)strtoul(e, NULL, 0);
        else if (!strcmp(t, "wr")) c.wr = atoi(e);
        else if (!strcmp(t, "fop")) c.fopa = c.fopb = atoi(e);
        else if (!strcmp(t, "fopa")) c.fopa = atoi(e);
        else if (!strcmp(t, "fopb")) c.fopb = atoi(e);
        else if (!strcmp(t, "fsel")) c.fsel = (unsigned)strtoul(e, NULL, 0);
        else if (!strcmp(t, "sw")) c.sw = atoi(e);
        else if (!strcmp(t, "lag")) c.lag = atol(e);
        else if (!strcmp(t, "period_us")) c.period_us = (unsigned)strtoul(e, NULL, 0);
        else if (!strcmp(t, "duty")) c.duty = atof(e);
        else if (!strcmp(t, "spin")) c.spin = (unsigned)strtoul(e, NULL, 0);
        else if (!strcmp(t, "quiet")) c.quiet = atoi(e);
        else if (!strcmp(t, "dsb")) c.dsb = atoi(e);
        else if (!strcmp(t, "threads")) c.threads = atoi(e);
        else return -1;
    }
    if (c.stride < 64 || c.stride % 64 || c.off % 64 || c.lines < 1 || c.lines > 4 || c.size > hbuf_bytes / (size_t)nh || c.size < PAGE) return -1;
    if (c.mode == HM_FLUSH && !dc_ok) return -1;
    if (c.mode == HM_STREAM && c.wr == 2 && !zva_ok) return -1;
    if (c.mode == HM_STEAL && c.sw) return -1;
    *h = c;
    return 0;
}
static int parse_vcfg(char *s, vcfg_t *v)
{
    vcfg_t c = {.thr = 1, .mixp = 0, .ord = 0, .api = 0, .pf = 0, .pfd = 8, .pfb = 1, .pft = 0};
    for (char *t = strtok(s, " "); t; t = strtok(NULL, " ")) {
        char *e = strchr(t, '=');
        if (!e) return -1;
        *e++ = 0;
        int x = atoi(e);
        if (!strcmp(t, "thr")) c.thr = x;
        else if (!strcmp(t, "mixp")) c.mixp = x;
        else if (!strcmp(t, "ord")) c.ord = x;
        else if (!strcmp(t, "api")) c.api = x;
        else if (!strcmp(t, "pf")) c.pf = x;
        else if (!strcmp(t, "pfd")) c.pfd = x;
        else if (!strcmp(t, "pfb")) c.pfb = x;
        else if (!strcmp(t, "pft")) c.pft = x;
        else return -1;
    }
    if (c.thr < 1 || c.thr > nv || c.ord < 0 || c.ord > 2 || c.api < 0 || c.api > 2 || c.pf < 0 || c.pf > 4
        || c.pfd < 0 || c.pfd > 4096 || c.pfb < 1 || c.pfb > 64 || (c.mixp && c.thr < 2)) return -1;
    if ((vehid == V_CCM && c.api) || (vehid == V_CMAC && c.api > 1)) return -1;
    *v = c;
    return 0;
}
/* work done on the control thread right before a block starts (never timed, never sampled) */
static void prepare(void)
{
    const size_t n = (size_t)VC.thr * Mact;
    const int nlev = ALT.half_ns ? 2 : 1;
    if (VC.ord == 2) {
        if (perm_m != Mact) {
            for (int t = 0; t < nv; t++) {
                free(PERM[t]);
                PERM[t] = malloc(Mact * sizeof(uint32_t));
                for (size_t i = 0; i < Mact; i++) PERM[t][i] = (uint32_t)i;
                for (size_t i = Mact - 1; i > 0; i--) { size_t j = (size_t)(rnd() % (i + 1)); uint32_t x = PERM[t][i]; PERM[t][i] = PERM[t][j]; PERM[t][j] = x; }
            }
            perm_m = Mact;
        }
    }
    if (vehid == V_CCM)
        for (int k = 0; k < nr; k++) {
            if (k != cur && !(VC.mixp && k == (cur ^ 1))) continue;
            ecb_key(R[k].key);
            for (int l = 0; l < nlev; l++) for (size_t i = 0; i < n; i++) ccm_solve(i, Gset[l], R[k].ccmP[l][i]);
        }
    if (vehid == V_GCM && VC.api == 2) {
        /* AAD-only ops never rewrite the CT half of the buffered block: put a fixed pattern there first */
        uint8_t z[64];
        memset(z, 0x5a, sizeof z);
        for (int k = 0; k < nr; k++) { if (k != cur && !(VC.mixp && k == (cur ^ 1))) continue; for (size_t i = 0; i < n; i++) ring_op(&R[k], i, z, 0, 0, &SC[NVMAX]); }
    }
}

int main(int argc, char **argv)
{
    uint64_t seed = 0;
    for (int i = 1; i < argc; i++) {
        const char *a = argv[i];
        if (!strcmp(a, "worker")) continue;
        if (i + 1 >= argc) { fprintf(stderr, "missing value for %s\n", a); return 2; }
        const char *n = argv[++i];
        if (!strcmp(a, "--vehicle")) veh = n;
        else if (!strcmp(a, "--mmax")) Mmax = strtoul(n, NULL, 0);
        else if (!strcmp(a, "--vcpus")) { nv = sscanf(n, "%d,%d,%d", &vcpus[0], &vcpus[1], &vcpus[2]); if (nv < 1) return 2; }
        else if (!strcmp(a, "--hcpu")) {
            nh = sscanf(n, "%d,%d,%d", &hcpus[0], &hcpus[1], &hcpus[2]);
            if (nh < 1) { fprintf(stderr, "--hcpu a[,b[,c]]\n"); return 2; }
            hcpu = hcpus[0];
        }
        else if (!strcmp(a, "--ccpu")) ccpu = atoi(n);
        else if (!strcmp(a, "--hbuf-mb")) hbuf_bytes = strtoul(n, NULL, 0) << 20;
        else if (!strcmp(a, "--pmu")) pmu_want = atoi(n);
        else if (!strcmp(a, "--aoff")) aoff = atoi(n);
        else if (!strcmp(a, "--seed")) seed = strtoull(n, NULL, 0);
        else { fprintf(stderr, "bad arg %s\n", a); return 2; }
    }
    if (getuid() == 0 || geteuid() == 0) { fprintf(stderr, "run as the ordinary user\n"); return 2; }
    if (!strcmp(veh, "gcm")) { vehid = V_GCM; vlen = 30; span = 31; }
    else if (!strcmp(veh, "cmac")) { vehid = V_CMAC; vlen = 15; span = 16; }
    else if (!strcmp(veh, "ccm")) { vehid = V_CCM; vlen = 8; span = 8; }
    else if (!strcmp(veh, "gt256")) { vehid = V_GT256; vlen = 12; span = 12; kl = 32; }
    else { fprintf(stderr, "--vehicle gcm|cmac|ccm|gt256\n"); return 2; }
    if (Mmax < 16 || !seed) { fprintf(stderr, "--mmax >= 16 and a non-zero --seed (keys are public synthetic data derived from it)\n"); return 2; }
    if (aoff >= 0 && (aoff % 16 || aoff > 48)) { fprintf(stderr, "--aoff 0|16|32|48\n"); return 2; }
    if (aoff >= 0 && !CRYPTO_set_mem_functions(al_malloc, al_realloc, al_free)) { fprintf(stderr, "CRYPTO_set_mem_functions refused\n"); return 2; }
    setvbuf(stdout, NULL, _IOLBF, 0);
    pin(vcpus[0]);
    rs = seed;
    dc_selftest();
    uint8_t ks[KLMAX], kp[KLMAX];
    for (int i = 0; i < kl; i++) ks[i] = (uint8_t)rnd();
    for (int i = 0; i < kl; i++) kp[i] = (uint8_t)rnd();
    hbuf = mmap(NULL, hbuf_bytes, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS | MAP_POPULATE, -1, 0);
    if (hbuf == MAP_FAILED) { printf("{\"ok\":false,\"error\":\"hbuf alloc\"}\n"); return 1; }
    memset(hbuf, 0, hbuf_bytes);
    nr = aoff >= 0 ? 4 : 2;
    for (int k = 0; k < nr; k++) {
        al_align = k >= 2;
        if (ring_new(&R[k], (k & 1) ? kp : ks)) { printf("{\"ok\":false,\"error\":\"%s\"}\n", errbuf); return 1; }
    }
    al_align = 0;
    for (int k = 0; k < nr; k++) ring_locate(&R[k]);
    {   /* initial public input: random balanced G, written to every context of both rings */
        int n = 8 * vlen, set = 0;
        memset(Gset, 0, sizeof Gset);
        while (set < n / 2) { int b = (int)(rnd() % (uint64_t)n); if (!(Gset[0][b / 8] & (0x80 >> (b % 8)))) { Gset[0][b / 8] |= (uint8_t)(0x80 >> (b % 8)); set++; } }
        for (int k = 0; k < nr; k++) {
            if (vehid == V_CCM) ecb_key(R[k].key);
            for (size_t i = 0; i < Mmax; i++) {
                if (vehid == V_CCM) ccm_solve(i, Gset[0], R[k].ccmP[0][i]);
                ring_op(&R[k], i, Gset[0], 0, 0, &SC[NVMAX]);
            }
        }
    }
    pin(ccpu);                                       /* control thread: off the victim cores */
    pthread_t tv[NVMAX], th[3];
    for (int i = 0; i < nv; i++) if (pthread_create(&tv[i], NULL, vloop, (void *)(intptr_t)i)) return 1;
    for (int i = 0; i < nh; i++) if (pthread_create(&th[i], NULL, hloop, (void *)(intptr_t)i)) return 1;
    usleep(30000);
    pmuval_t v0, h0, v1, h1;
    memset(&v0, 0, sizeof v0); memset(&h0, 0, sizeof h0);
    int running = 0, vact = 0;
    static char line[1024];
    while (fgets(line, sizeof line, stdin)) {
        line[strcspn(line, "\n")] = 0;
        if (!strcmp(line, "info")) info();
        else if (!strncmp(line, "ring ", 5) && !running) {
            int k;
            for (k = 0; k < nr; k++) if (!strcmp(line + 5, RN[k])) break;
            if (k == nr) { printf("{\"ok\":false,\"error\":\"ring\"}\n"); continue; }
            cur = k;
            printf("{\"ok\":true,\"ring\":\"%s\"}\n", RN[k]);
        } else if (!strncmp(line, "m ", 2) && !running) {
            size_t m = strtoul(line + 2, NULL, 0);
            if (m < 1 || m > Mmax) { printf("{\"ok\":false,\"error\":\"m\"}\n"); continue; }
            Mact = m;
            printf("{\"ok\":true,\"m\":%zu}\n", Mact);
        } else if (!strncmp(line, "victim ", 7) && !running) {
            victim_on = atoi(line + 7) != 0;
            printf("{\"ok\":true,\"victim\":%d}\n", victim_on);
        } else if (!strncmp(line, "g ", 2) && !running) {
            uint8_t g[64] = {0};
            if (unhex(line + 2, g, vlen)) { printf("{\"ok\":false,\"error\":\"g\"}\n"); continue; }
            memcpy(Gset[0], g, 64);
            ALT.half_ns = 0;
            printf("{\"ok\":true,\"hw\":%d,\"hd_S\":%d,\"hd_P\":%d}\n", hw(g, vlen), hd(g, R[RS].V, vlen), hd(g, R[RP].V, vlen));
        } else if (!strncmp(line, "galt ", 5) && !running) {
            /* galt <hex level0> <hex level1> <half_us> <pat 0..15> */
            uint8_t a[64] = {0}, b[64] = {0};
            unsigned long half = 0; unsigned pat = 6;
            const char *s2 = line + 5 + 2 * vlen;
            if (unhex(line + 5, a, vlen) || *s2 != ' ' || unhex(s2 + 1, b, vlen)
                || sscanf(s2 + 1 + 2 * vlen, "%lu %u", &half, &pat) != 2 || half < 1000 || pat > 15) { printf("{\"ok\":false,\"error\":\"galt\"}\n"); continue; }
            memcpy(Gset[0], a, 64); memcpy(Gset[1], b, 64);
            ALT.half_ns = half * 1000ull; ALT.pat = pat;
            printf("{\"ok\":true,\"hd_S0\":%d,\"hd_S1\":%d,\"hd_P0\":%d,\"hd_P1\":%d,\"half_us\":%lu,\"pat\":%u}\n",
                   hd(a, R[RS].V, vlen), hd(b, R[RS].V, vlen), hd(a, R[RP].V, vlen), hd(b, R[RP].V, vlen), half, pat);
        } else if (!strncmp(line, "helper ", 7) && !running) {
            if (parse_helper(line + 7, &H)) { printf("{\"ok\":false,\"error\":\"helper spec\"}\n"); continue; }
            printf("{\"ok\":true,\"mode\":\"%s\"}\n", HMN[H.mode]);
        } else if (!strncmp(line, "vcfg", 4) && !running) {
            if (parse_vcfg(line + 4, &VC)) { printf("{\"ok\":false,\"error\":\"vcfg spec\"}\n"); continue; }
            printf("{\"ok\":true,\"thr\":%d,\"mixp\":%d,\"ord\":%d,\"api\":%d,\"pf\":%d,\"pfd\":%d,\"pfb\":%d,\"pft\":%d}\n",
                   VC.thr, VC.mixp, VC.ord, VC.api, VC.pf, VC.pfd, VC.pfb, VC.pft);
        } else if (!strncmp(line, "design", 6)) {
            uint8_t lo[64], hi[64];
            int a0 = 0, b0 = vlen;
            if (line[6] && (sscanf(line + 6, "%d %d", &a0, &b0) != 2 || a0 < 0 || b0 > vlen || b0 - a0 < 4)) { printf("{\"ok\":false,\"error\":\"design a b\"}\n"); continue; }
            design(lo, hi, a0, b0);
            printf("{\"ok\":true,\"G_lo\":\""); hex(lo, vlen); printf("\",\"G_hi\":\""); hex(hi, vlen);
            printf("\",\"hd_S_lo\":%d,\"hd_S_hi\":%d,\"hd_P_lo\":%d,\"hd_P_hi\":%d,\"hw\":%d}\n",
                   hd(lo, R[RS].V, vlen), hd(hi, R[RS].V, vlen), hd(lo, R[RP].V, vlen), hd(hi, R[RP].V, vlen), hw(lo, vlen));
        } else if (!strcmp(line, "start") && !running) {
            if ((size_t)VC.thr * Mact > Mmax) { printf("{\"ok\":false,\"error\":\"thr*m > mmax\"}\n"); continue; }
            if (VC.thr > 1 && H.mode != HM_NONE) { printf("{\"ok\":false,\"error\":\"helper with thr > 1\"}\n"); continue; }
            if (victim_on) prepare();
            atomic_store(&publish, H.mode != HM_NONE && H.lag > 0);
            atomic_store(&vpos, 0);
            atomic_store(&hactive, 1);
            hiters = 0; hel_ns = 0;
            for (int t = 0; t < nv; t++) { vops[t] = 0; vel_ns[t] = 0; atomic_store(&vlive[t].v, 0); }
            atomic_store(&hiters_live, 0);
            pmu_read_v(&v0); pmu_read(&PH, &h0);
            atomic_store(&hdone, 0);
            atomic_store(&vdone, 0);
            atomic_fetch_add(&hgen, 1);
            atomic_fetch_add(&vgen, 1);
            t_start = now();
            if (H.mode != HM_NONE) atomic_store(&hrun, 1);
            vact = victim_on;
            if (victim_on) atomic_store(&vrun, 1);
            running = 1;
            printf("{\"ok\":true,\"t0_ns\":%" PRIu64 "}\n", t_start);
        } else if (!strcmp(line, "snap") && running) {
            unsigned long ops = 0;
            pmu_read_v(&v1); pmu_read(&PH, &h1);
            for (int t = 0; t < nv; t++) ops += atomic_load(&vlive[t].v);
            printf("{\"ok\":true,\"t_ns\":%" PRIu64 ",\"ops\":%lu,\"h_iters\":%lu,", now() - t_start, ops, atomic_load(&hiters_live));
            pj("vpmu", &v0, &v1); printf(","); pj("hpmu", &h0, &h1);
            printf("}\n");
        } else if (!strcmp(line, "hpause") && running) {
            atomic_store(&hactive, 0);
            printf("{\"ok\":true}\n");
        } else if (!strcmp(line, "hresume") && running) {
            atomic_store(&hactive, 1);
            printf("{\"ok\":true}\n");
        } else if (!strcmp(line, "stop") && running) {
            int hwas = atomic_load(&hrun) == 1;
            uint64_t t_stop = now() - t_start;
            if (vact) atomic_store(&vrun, 0);
            if (hwas) atomic_store(&hrun, 0);
            for (int k = 0; k < 50000 && ((vact && atomic_load(&vdone) != nv) || (hwas && atomic_load(&hdone) != nh)); k++) usleep(100);
            int stable = (!vact || atomic_load(&vdone) == nv) && (!hwas || atomic_load(&hdone) == nh);
            pmu_read_v(&v1); pmu_read(&PH, &h1);
            atomic_store(&vrun, 0); atomic_store(&hrun, 0);
            running = 0;
            unsigned long ops = 0; uint64_t el = 0;
            for (int t = 0; t < nv; t++) { ops += vops[t]; if (vel_ns[t] > el) el = vel_ns[t]; }
            printf("{\"ok\":true,\"t_ns\":%" PRIu64 ",\"ops\":%lu,\"elapsed_ns\":%" PRIu64 ",\"h_iters\":%lu,\"h_elapsed_ns\":%" PRIu64 ",\"stable\":%s,",
                   t_stop, vact ? ops : 0ul, vact ? el : 0, hwas ? hiters : 0ul, hwas ? hel_ns : 0, stable ? "true" : "false");
            pj("vpmu", &v0, &v1); printf(","); pj("hpmu", &h0, &h1);
            printf("}\n");
        } else if (!strcmp(line, "quit")) break;
        else printf("{\"ok\":false,\"error\":\"unknown or wrong state\"}\n");
    }
    atomic_store(&quit, 1); atomic_store(&vrun, 0); atomic_store(&hrun, 0);
    for (int i = 0; i < nv; i++) pthread_join(tv[i], NULL);
    for (int i = 0; i < nh; i++) pthread_join(th[i], NULL);
    return 0;
}
