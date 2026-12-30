#pragma once
#include "core.hpp"
#include <bit>

using W = uint64_t;

struct Grid {
    double ox = 0, oy = 0, px = 0.05;
    int w = 0, h = 0, ww = 0;
    size_t n = 0;
    void set(double x0, double y0, double x1, double y1, double p) {
        px = p;
        ox = x0;
        oy = y0;
        h = std::max(1, int(std::ceil((y1 - y0) / p)));
        ww = (std::max(1, int(std::ceil((x1 - x0) / p))) + 63) / 64;
        w = ww * 64;
        n = size_t(ww) * size_t(h);
    }
    int col(double x) const { return int(std::floor((x - ox) / px)); }
    int row(double y) const { return int(std::floor((y - oy) / px)); }
    int edgeCol(double x) const { return int(std::ceil(std::clamp((x - ox) / px - 0.5, -1e8, 1e8))); }
    int edgeRow(double y) const { return int(std::ceil(std::clamp((y - oy) / px - 0.5, -1e8, 1e8))); }
    double xc(int c) const { return ox + (c + 0.5) * px; }
    double yc(int r) const { return oy + (r + 0.5) * px; }
    double area() const { return px * px; }
};

inline Grid G;

inline int px(double mm) { return std::max(1, int(std::lround(mm / G.px))); }

struct Run { int y, a, e; };

inline W mask(int k, int a, int e) {
    W m = ~W(0);
    if (k == a >> 6) m &= ~W(0) << (a & 63);
    if (k == (e - 1) >> 6) m &= ~W(0) >> (63 - ((e - 1) & 63));
    return m;
}

struct Bits {
    std::vector<W> b;
    Bits() : b(G.n, 0) {}
    W *row(int y) { return b.data() + size_t(y) * size_t(G.ww); }
    const W *row(int y) const { return b.data() + size_t(y) * size_t(G.ww); }
    void clear() { std::fill(b.begin(), b.end(), W(0)); }
    bool get(int x, int y) const { return x >= 0 && y >= 0 && x < G.w && y < G.h && (row(y)[x >> 6] >> (x & 63) & 1); }
    bool at(double x, double y) const { return get(G.col(x), G.row(y)); }
    void span(int y, int a, int e) {
        if (y < 0 || y >= G.h) return;
        a = std::max(a, 0);
        e = std::min(e, G.w);
        if (a >= e) return;
        W *r = row(y);
        for (int k = a >> 6; k <= (e - 1) >> 6; k++) r[k] |= mask(k, a, e);
    }
    void wipe(int y, int a, int e) {
        W *r = row(y);
        for (int k = a >> 6; k <= (e - 1) >> 6; k++) r[k] &= ~mask(k, a, e);
    }
    size_t count() const { size_t c = 0; for (W v : b) c += size_t(std::popcount(v)); return c; }
    bool any() const { W o = 0; for (W v : b) o |= v; return o != 0; }
};

inline void andTo(Bits &a, const Bits &o) { for (size_t i = 0; i < G.n; i++) a.b[i] &= o.b[i]; }
inline void orTo(Bits &a, const Bits &o) { for (size_t i = 0; i < G.n; i++) a.b[i] |= o.b[i]; }
inline void subTo(Bits &a, const Bits &o) { for (size_t i = 0; i < G.n; i++) a.b[i] &= ~o.b[i]; }
inline void flip(Bits &a) { for (W &v : a.b) v = ~v; }
inline size_t countSub(const Bits &a, const Bits &o) { size_t c = 0; for (size_t i = 0; i < G.n; i++) c += size_t(std::popcount(a.b[i] & ~o.b[i])); return c; }

struct Morph {
    std::vector<W> tmp, acc;
    static void hpass(const W *o, W *p, int s) {
        int n = G.ww;
        for (int y = 0; y < G.h; y++, o += n, p += n) {
            if (n == 1) { p[0] = o[0] | (o[0] << s) | (o[0] >> s); continue; }
            p[0] = o[0] | (o[0] << s) | (o[0] >> s) | (o[1] << (64 - s));
            for (int i = 1; i < n - 1; i++) p[i] = o[i] | (o[i] << s) | (o[i - 1] >> (64 - s)) | (o[i] >> s) | (o[i + 1] << (64 - s));
            p[n - 1] = o[n - 1] | (o[n - 1] << s) | (o[n - 2] >> (64 - s)) | (o[n - 1] >> s);
        }
    }
    void hdil(Bits &a, int r) {
        for (int have = 0; have < r;) {
            int s = std::min({r - have, std::max(1, have), 63});
            tmp.resize(G.n);
            hpass(a.b.data(), tmp.data(), s);
            a.b.swap(tmp);
            have += s;
        }
    }
    void vdil(Bits &a, int r) {
        for (int have = 0; have < r;) {
            int s = std::min(r - have, std::max(1, have));
            size_t k = size_t(s) * size_t(G.ww);
            if (k >= G.n) return;
            tmp.assign(a.b.begin(), a.b.end());
            W *p = a.b.data();
            const W *o = tmp.data();
            for (size_t i = 0; i < G.n - k; i++) p[i + k] |= o[i];
            for (size_t i = 0; i < G.n - k; i++) p[i] |= o[i + k];
            have += s;
        }
    }
    static void diagonal(const W *q, W *p, int s, bool left) {
        int n = G.ww;
        if (left) {
            p[0] |= q[0] << s;
            for (int i = 1; i < n; i++) p[i] |= (q[i] << s) | (q[i - 1] >> (64 - s));
        } else {
            for (int i = 0; i < n - 1; i++) p[i] |= (q[i] >> s) | (q[i + 1] << (64 - s));
            p[n - 1] |= q[n - 1] >> s;
        }
    }
    void ddil(Bits &a, int r, bool anti) {
        for (int have = 0; have < r;) {
            int s = std::min({r - have, std::max(1, have), 63});
            tmp.assign(a.b.begin(), a.b.end());
            for (int y = 0; y < G.h; y++) {
                if (y >= s) diagonal(tmp.data() + size_t(y - s) * size_t(G.ww), a.row(y), s, !anti);
                if (y + s < G.h) diagonal(tmp.data() + size_t(y + s) * size_t(G.ww), a.row(y), s, anti);
            }
            have += s;
        }
    }
    void dilate(Bits &a, int r) {
        if (r <= 0) return;
        if (r <= 3) {
            acc.assign(G.n, 0);
            int last = 0;
            for (int dy = r; dy >= 0; dy--) {
                int dx = int(std::floor(std::sqrt(double(r * r - dy * dy)) + 0.35));
                if (dx > last) { hdil(a, dx - last); last = dx; }
                size_t k = size_t(dy) * size_t(G.ww);
                if (k >= G.n) continue;
                const W *o = a.b.data();
                W *p = acc.data();
                for (size_t i = 0; i < G.n - k; i++) p[i + k] |= o[i];
                if (dy) for (size_t i = 0; i < G.n - k; i++) p[i] |= o[i + k];
            }
            a.b.swap(acc);
            return;
        }
        int t = int(std::lround(r * 0.5858 / 2)), q = r - 2 * t;
        hdil(a, q);
        vdil(a, q);
        ddil(a, t, false);
        ddil(a, t, true);
    }
    void erode(Bits &a, int r) { if (r > 0) { flip(a); dilate(a, r); flip(a); } }
    void open(Bits &a, int r) { erode(a, r); if (a.any()) dilate(a, r); }
    void close(Bits &a, int r) { dilate(a, r); erode(a, r); }
};

struct Comp {
    std::vector<Run> runs;
    double area = 0, x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9;
    size_t px = 0;
};

struct Labels {
    std::vector<Run> runs;
    std::vector<int> up;
    int find(int i) { while (up[size_t(i)] != i) i = up[size_t(i)] = up[size_t(up[size_t(i)])]; return i; }
    void build(const Bits &a) {
        runs.clear();
        up.clear();
        size_t ps = 0, pe = 0;
        for (int y = 0; y < G.h; y++) {
            const W *p = a.row(y);
            size_t cs = runs.size();
            int open = -1;
            auto put = [&](int e) { runs.push_back({y, open, e}); up.push_back(int(up.size())); open = -1; };
            for (int i = 0; i < G.ww; i++) {
                W v = p[i];
                if (open < 0 ? !v : v == ~W(0)) continue;
                for (int at = 0; at < 64;) {
                    W u = (open < 0 ? v : ~v) >> at;
                    if (!u) break;
                    at += std::countr_zero(u);
                    if (open < 0) open = i * 64 + at;
                    else put(i * 64 + at);
                }
            }
            if (open >= 0) put(G.w);
            size_t ce = runs.size(), i = ps, j = cs;
            while (i < pe && j < ce) {
                if (runs[i].a <= runs[j].e && runs[j].a <= runs[i].e) {
                    int u = find(int(i)), v = find(int(j));
                    if (u != v) up[size_t(std::max(u, v))] = std::min(u, v);
                }
                if (runs[i].e < runs[j].e) ++i; else ++j;
            }
            ps = cs;
            pe = ce;
        }
    }
};

inline void components(const Bits &a, double least, std::vector<Comp> &out) {
    static thread_local Labels l;
    static thread_local std::vector<int> ids;
    out.clear();
    l.build(a);
    ids.assign(l.runs.size(), -1);
    for (size_t i = 0; i < l.runs.size(); i++) {
        size_t k = size_t(l.find(int(i)));
        if (ids[k] < 0) { ids[k] = int(out.size()); out.emplace_back(); }
        Comp &c = out[size_t(ids[k])];
        const Run &r = l.runs[i];
        c.px += size_t(r.e - r.a);
        c.x0 = std::min(c.x0, G.ox + r.a * G.px);
        c.x1 = std::max(c.x1, G.ox + r.e * G.px);
        c.y0 = std::min(c.y0, G.oy + r.y * G.px);
        c.y1 = std::max(c.y1, G.oy + (r.y + 1) * G.px);
        c.runs.push_back(r);
    }
    for (Comp &c : out) c.area = double(c.px) * G.area();
    out.erase(std::remove_if(out.begin(), out.end(), [&](const Comp &c) { return c.area < least; }), out.end());
}

inline size_t runCount(const Comp &c, const Bits &b) {
    size_t n = 0;
    for (const Run &r : c.runs) for (int k = r.a >> 6; k <= (r.e - 1) >> 6; k++) n += size_t(std::popcount(b.row(r.y)[k] & mask(k, r.a, r.e)));
    return n;
}

inline double share(const Comp &c, const Bits &b) { return c.px ? double(runCount(c, b)) / double(c.px) : 0; }

inline double thickness(const Comp &c) {
    int x0 = 1 << 30, x1 = 0, y0 = 1 << 30, y1 = 0;
    for (const Run &r : c.runs) { x0 = std::min(x0, r.a); x1 = std::max(x1, r.e); y0 = std::min(y0, r.y); y1 = std::max(y1, r.y + 1); }
    int w = x1 - x0 + 2, h = y1 - y0 + 2;
    if (double(w) * h > 3e7) return 99;
    static thread_local std::vector<float> d;
    d.assign(size_t(w) * size_t(h), 0);
    for (const Run &r : c.runs) for (int x = r.a; x < r.e; x++) d[size_t(r.y - y0 + 1) * size_t(w) + size_t(x - x0 + 1)] = 1e9f;
    const float A = 1, B = 1.4142135f;
    float best = 0;
    for (int y = 1; y < h - 1; y++) for (int x = 1; x < w - 1; x++) {
        float *v = &d[size_t(y) * size_t(w) + size_t(x)];
        if (*v == 0) continue;
        const float *u = v - w;
        *v = std::min({*v, v[-1] + A, u[0] + A, u[-1] + B, u[1] + B});
    }
    for (int y = h - 2; y > 0; y--) for (int x = w - 2; x > 0; x--) {
        float *v = &d[size_t(y) * size_t(w) + size_t(x)];
        if (*v == 0) continue;
        const float *u = v + w;
        *v = std::min({*v, v[1] + A, u[0] + A, u[-1] + B, u[1] + B});
        best = std::max(best, *v);
    }
    return std::max(0.0, (2.0 * double(best) - 1) * G.px);
}

inline void capsule(Bits &b, double x0, double y0, double x1, double y1, double r, bool cap = true) {
    double dx = x1 - x0, dy = y1 - y0, L = std::sqrt(dx * dx + dy * dy);
    double ux = L > 1e-12 ? dx / L : 1, uy = L > 1e-12 ? dy / L : 0;
    int ya = std::max(0, G.edgeRow(std::min(y0, y1) - r)), ye = std::min(G.h, G.edgeRow(std::max(y0, y1) + r) + 1);
    double r2 = r * r;
    bool flat = std::fabs(uy) <= 1e-9, steep = std::fabs(ux) <= 1e-9;
    double ix = steep ? 0 : 1 / ux, iy = flat ? 0 : 1 / uy, wide = flat ? 0 : r * std::fabs(iy), slope = ux * iy, back = uy * ix, reach = L * ix;
    double lift = std::min(0.0, reach), drop = std::max(0.0, reach);
    for (int k = ya; k < ye; k++) {
        double y = G.yc(k), lo = 1e18, hi = -1e18, d = y - y0, q = r2 - (y - y1) * (y - y1);
        if (q >= 0) { q = std::sqrt(q); lo = x1 - q; hi = x1 + q; }
        if (cap && (q = r2 - d * d) >= 0) { q = std::sqrt(q); lo = std::min(lo, x0 - q); hi = std::max(hi, x0 + q); }
        double ta = -1e18, tb = 1e18;
        if (!steep) { double c = -d * back; ta = c + lift; tb = c + drop; }
        else if (d * uy < 0 || d * uy > L) { ta = 1; tb = 0; }
        if (!flat) { double c = d * slope; ta = std::max(ta, c - wide); tb = std::min(tb, c + wide); }
        else if (std::fabs(d) > r) { ta = 1; tb = 0; }
        if (ta <= tb) { lo = std::min(lo, x0 + ta); hi = std::max(hi, x0 + tb); }
        if (lo <= hi) b.span(k, G.edgeCol(lo), G.edgeCol(hi));
    }
}
