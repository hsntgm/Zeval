/* fit_tables.c - the numeric part of tuner/fit_tables.py, which compiles and calls it.
 *
 *   fit_tables TABLE DIR N L2 STEPS THREADS       writes DIR/w.f64 (the table values in cp, mg and eg of feature 0, 1, ...), prints the losses
 *   fit_tables TABLE DIR N score                  reads DIR/w.f64, writes DIR/s.f64 (mg and eg sum of every position, White's view)
 *   TABLE = kzone | pairs | both      (both: the features of pairs, then those of kzone)
 * DIR, one entry per position:  board.i8 (64 codes, a1 first: 0..5 = P N B R Q K of White, 6..11 of Black, -1 empty), ph.f32 (game phase 0..1),
 * stm.f32 (+1 White to move, -1 Black), base.f32 (evaluation without the table, cp, White's view), y.f32 (label: expected score of White),
 * part.i32 (0 training, 1 validation, 2 test).
 *
 * Model:  e = base + ph * mg + (1 - ph) * eg + stm * (t0 * ph + t1 * (1 - ph)),  p = sigmoid(k(ph) * e / 100);  mg, eg = sums of table values.
 *         k (a quadratic in ph, 3 numbers) and the tempo t are fitted too and dropped: they keep the scale and the tempo of the labels out of the table.
 * Loss:   mean Kullback-Leibler divergence of p from y over the training positions + L2 * sum of squares.  Adam on all positions, fixed steps. */
#include <math.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

enum { MAXT = 64, NS = 5,                           /* NS: 3 numbers of k, 2 of the tempo */
       DP = 2 * 6 * 6 * 120, DK = 12 * 2 * 6 * 64 }; /* the features of pairs and of kzone */
static long N;
static int8_t *B;
static float *PH, *ST, *V, *Y;
static int32_t *PART;
static uint16_t *F;                                 /* feature << 1 | 1 = counts for Black; D is below 32768 */
static size_t *O;                                   /* the features of position i: F[O[i]] .. F[O[i+1] - 1] */
static int D, T;
static double S[NS], *W;

/* king zones: 0..3 on files a, b;  4..7 on file d;  8..11 on file c;  + 0, 1, 2, 3 for rank 1, 2, 3 - 4, 5 - 8 (f: file 0..3 in the king's frame) */
static int zone(int f, int r) { return (f <= 1 ? 0 : f == 2 ? 8 : 4) + (r == 0 ? 0 : r == 1 ? 1 : r <= 3 ? 2 : 3); }

/* every piece, once for each king, in the frame of that king: ranks from its side, mirrored to files a - d;  [zone][own / enemy][type][square].
 * Two enemy-king features that are equal cancel (kings that face each other); some entries occur in no other way, so they are left out here */
static int feat_kzone(const int8_t *b, uint16_t *out) {
    int n = 0, k[2] = {0, 0}, ek[2] = {0, 0};
    for (int s = 0; s < 64; s++) { if (b[s] == 5) k[0] = s; if (b[s] == 11) k[1] = s; }
    for (int a = 0; a < 2; a++) {
        int kf = k[a] & 7, kr = a ? 7 - (k[a] >> 3) : k[a] >> 3, left = kf < 4, z = zone(left ? kf : 7 - kf, kr);
        for (int s = 0; s < 64; s++) {
            if (b[s] < 0) continue;
            int f = left ? s & 7 : 7 - (s & 7), r = a ? 7 - (s >> 3) : s >> 3;
            int id = (z * 2 + ((b[s] >= 6) != a)) * 384 + b[s] % 6 * 64 + r * 8 + f;
            if (s == k[!a]) { ek[a] = id; continue; }
            if (out) out[n] = (uint16_t)(id << 1 | a);
            n++;
        }
    }
    if (ek[0] != ek[1]) for (int a = 0; a < 2; a++) { if (out) out[n] = (uint16_t)(ek[a] << 1 | a); n++; }
    return n;
}

/* every ordered pair (owner, other) without pawn-pawn, king-king of one side and equal types of both sides (they cancel);
 * [same / other colour][type of the owner][type of the other][|file difference| * 15 + rank difference seen by the owner + 7] */
static int feat_pairs(const int8_t *b, uint16_t *out) {
    int n = 0, m = 0, q[64];
    for (int s = 0; s < 64; s++) if (b[s] >= 0) q[m++] = s;
    for (int i = 0; i < m; i++)
        for (int j = 0; j < m; j++) {
            int c = b[q[i]] / 6, d = b[q[j]] / 6, t = b[q[i]] % 6, u = b[q[j]] % 6;
            if (i == j || (!t && !u) || (c == d && t == 5 && u == 5) || (c != d && t == u)) continue;
            int df = abs((q[j] & 7) - (q[i] & 7)), dr = (q[j] >> 3) - (q[i] >> 3);
            if (out) out[n] = (uint16_t)(((((c != d) * 6 + t) * 6 + u) * 120 + df * 15 + (c ? -dr : dr) + 7) << 1 | c);
            n++;
        }
    return n;
}

static int feat_both(const int8_t *b, uint16_t *out) {
    int n = feat_pairs(b, out), m = feat_kzone(b, out ? out + n : 0);
    if (out) for (int i = n; i < n + m; i++) out[i] += DP << 1;
    return n + m;
}

typedef struct { int t, grad; double *g, gs[NS], loss[3]; } Job;

static double sigmoid(double z) { return 1 / (1 + exp(-z)); }

static void *pass(void *arg) {
    Job *j = arg; double gs[NS] = {0}, loss[3] = {0}, *restrict g = j->g; const double *restrict w = W; static const double sg[2] = {1, -1};
    for (long i = j->t; i < N; i += T) {
        double ph = PH[i], mg = 0, eg = 0, y = Y[i];
        for (size_t k = O[i]; k < O[i + 1]; k++) { const double *u = w + (F[k] & ~1), s = sg[F[k] & 1]; mg += s * u[0]; eg += s * u[1]; }
        double c[3] = {(1 - ph) * (1 - ph), 2 * ph * (1 - ph), ph * ph}, k = S[0] * c[0] + S[1] * c[1] + S[2] * c[2];
        double e = V[i] + ph * mg + (1 - ph) * eg + ST[i] * (S[3] * ph + S[4] * (1 - ph)), p = sigmoid(k * e * 0.01);
        double q = p < 1e-9 ? 1e-9 : p > 1 - 1e-9 ? 1 - 1e-9 : p;
        loss[PART[i]] += y * log(y / q) + (1 - y) * log((1 - y) / (1 - q));
        if (PART[i] || !j->grad) continue;
        double gz = p - y, ge = gz * k * .01;
        for (int n = 0; n < 3; n++) gs[n] += gz * e * .01 * c[n];
        gs[3] += ge * ST[i] * ph; gs[4] += ge * ST[i] * (1 - ph);
        double gm[2] = {ge * ph, -ge * ph}, ga[2] = {ge * (1 - ph), -ge * (1 - ph)};
        for (size_t n = O[i]; n < O[i + 1]; n++) { double *u = g + (F[n] & ~1); u[0] += gm[F[n] & 1]; u[1] += ga[F[n] & 1]; }
    }
    memcpy(j->gs, gs, sizeof gs); memcpy(j->loss, loss, sizeof loss);
    return 0;
}

static void run(Job *j, int grad) {
    pthread_t h[MAXT];
    for (int t = 0; t < T; t++) {
        memset(j[t].g, 0, 16L * D); memset(j[t].gs, 0, sizeof j[t].gs); memset(j[t].loss, 0, sizeof j[t].loss);
        j[t].t = t; j[t].grad = grad;
        if (pthread_create(h + t, 0, pass, j + t)) { fprintf(stderr, "fit_tables: cannot start a thread\n"); exit(2); }
    }
    for (int t = 0; t < T; t++) pthread_join(h[t], 0);
}

static void *load(const char *dir, const char *name, size_t size) {
    char p[4096]; snprintf(p, sizeof p, "%s/%s", dir, name);
    FILE *f = fopen(p, "rb"); void *m = malloc(size ? size : 1);
    if (!f || !m || fread(m, 1, size, f) != size) { fprintf(stderr, "fit_tables: cannot read %s\n", p); exit(2); }
    fclose(f); return m;
}

static void save(const char *dir, const char *name, const void *m, size_t size) {
    char p[4096]; snprintf(p, sizeof p, "%s/%s", dir, name);
    FILE *f = fopen(p, "wb");
    if (!f || fwrite(m, 1, size, f) != size || fclose(f)) { fprintf(stderr, "fit_tables: cannot write %s\n", p); exit(2); }
}

int main(int argc, char **argv) {
    if (argc < 5) { fprintf(stderr, "see tuner/fit_tables.py\n"); return 2; }
    int pairs = !strcmp(argv[1], "pairs"), both = !strcmp(argv[1], "both"), score = !strcmp(argv[4], "score"); const char *dir = argv[2];
    int (*feat)(const int8_t *, uint16_t *) = both ? feat_both : pairs ? feat_pairs : feat_kzone;
    N = atol(argv[3]); D = both ? DP + DK : pairs ? DP : DK;
    B = load(dir, "board.i8", 64 * N); O = malloc((N + 1) * sizeof *O); if (!O) { fprintf(stderr, "fit_tables: out of memory\n"); return 2; }
    O[0] = 0;
    for (long i = 0; i < N; i++) O[i + 1] = O[i] + feat(B + 64 * i, 0);
    F = malloc(O[N] * sizeof *F + 1); if (!F) { fprintf(stderr, "fit_tables: out of memory\n"); return 2; }
    for (long i = 0; i < N; i++) feat(B + 64 * i, F + O[i]);
    if (score) {
        W = load(dir, "w.f64", 16L * D); double *s = calloc(2 * N, sizeof *s);
        for (long i = 0; i < N; i++) for (size_t k = O[i]; k < O[i + 1]; k++) for (int h = 0; h < 2; h++) s[2 * i + h] += (F[k] & 1 ? -1 : 1) * W[2 * (F[k] >> 1) + h];
        save(dir, "s.f64", s, 16L * N); return 0;
    }
    if (argc < 7) return 2;
    double l2 = atof(argv[4]); int steps = atoi(argv[5]); T = atoi(argv[6]); if (T < 1) T = 1; if (T > MAXT) T = MAXT;
    PH = load(dir, "ph.f32", 4 * N); ST = load(dir, "stm.f32", 4 * N); V = load(dir, "base.f32", 4 * N); Y = load(dir, "y.f32", 4 * N); PART = load(dir, "part.i32", 4 * N);
    long n[3] = {0, 0, 0}; for (long i = 0; i < N; i++) { n[PART[i]]++; if (Y[i] > 0.999999f) Y[i] = 0.999999f; if (Y[i] < 1e-6f) Y[i] = 1e-6f; }
    if (!n[0]) { fprintf(stderr, "fit_tables: no training positions\n"); return 2; }
    W = calloc(2 * D, 8); double *m = calloc(2 * D, 8), *v = calloc(2 * D, 8), ms[NS] = {0}, vs[NS] = {0}; Job j[MAXT];
    for (int t = 0; t < T; t++) j[t].g = malloc(16L * D);
    S[0] = S[1] = S[2] = .35; S[3] = S[4] = 0;
    const double b1 = .9, b2 = .999;
    for (int e = 1; e <= steps + 1; e++) {
        run(j, e <= steps);
        if (e == 1 || e % 25 == 0 || e == steps + 1) {
            double l[3] = {0, 0, 0}; for (int t = 0; t < T; t++) for (int k = 0; k < 3; k++) l[k] += j[t].loss[k];
            printf("step %3d  train %.6f", e - 1, l[0] / n[0]); if (n[1]) printf("  validation %.6f", l[1] / n[1]); if (n[2]) printf("  test %.6f", l[2] / n[2]);
            printf("\n"); fflush(stdout);
        }
        if (e > steps) break;
        double c1 = 1 - pow(b1, e), c2 = 1 - pow(b2, e), lr = e < steps * .7 ? 1.0 : 0.3;          /* the step of a table value is about 1 cp */
        for (int k = 0; k < NS; k++) {
            double g = 0; for (int t = 0; t < T; t++) g += j[t].gs[k];
            g /= n[0]; ms[k] = b1 * ms[k] + (1 - b1) * g; vs[k] = b2 * vs[k] + (1 - b2) * g * g;
            S[k] -= (k < 3 ? .01 : .5) * lr * (ms[k] / c1) / (sqrt(vs[k] / c2) + 1e-12);
        }
        for (int k = 0; k < 2 * D; k++) {
            double g = 0; for (int t = 0; t < T; t++) g += j[t].g[k];
            g = g / n[0] + 2 * l2 * W[k]; m[k] = b1 * m[k] + (1 - b1) * g; v[k] = b2 * v[k] + (1 - b2) * g * g;
            W[k] -= lr * (m[k] / c1) / (sqrt(v[k] / c2) + 1e-12);
        }
    }
    save(dir, "w.f64", W, 16L * D);
    return 0;
}
