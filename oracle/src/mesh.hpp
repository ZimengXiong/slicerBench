#pragma once
#include "bits.hpp"
#include <array>

struct Tri { double v[3][3]; };
struct Line { double x0, y0, x1, y1; int in = 0; };

struct Relief {
    double cell = 0.5, ox = 0, oy = 0;
    int w = 0, h = 0;
    std::vector<float> z;
    void set(double x0, double y0, double x1, double y1) {
        ox = x0;
        oy = y0;
        cell = std::max(0.5, std::sqrt((x1 - x0) * (y1 - y0) / 4e6));
        w = int((x1 - x0) / cell) + 2;
        h = int((y1 - y0) / cell) + 2;
        z.assign(size_t(w) * size_t(h), -1e9f);
    }
    void mark(double x0, double y0, double x1, double y1, double top) {
        int a = std::max(0, int((x0 - ox) / cell)), b = std::min(w - 1, int((x1 - ox) / cell));
        int c = std::max(0, int((y0 - oy) / cell)), d = std::min(h - 1, int((y1 - oy) / cell));
        for (int j = c; j <= d; j++) for (int i = a; i <= b; i++) z[size_t(j) * size_t(w) + size_t(i)] = std::max(z[size_t(j) * size_t(w) + size_t(i)], float(top));
    }
    void add(const Tri &t, int depth = 0) {
        double x0 = std::min({t.v[0][0], t.v[1][0], t.v[2][0]}), x1 = std::max({t.v[0][0], t.v[1][0], t.v[2][0]});
        double y0 = std::min({t.v[0][1], t.v[1][1], t.v[2][1]}), y1 = std::max({t.v[0][1], t.v[1][1], t.v[2][1]});
        if (depth > 9 || (x1 - x0 <= cell * 1.5 && y1 - y0 <= cell * 1.5)) { mark(x0, y0, x1, y1, std::max({t.v[0][2], t.v[1][2], t.v[2][2]})); return; }
        double m[3][3];
        for (int i = 0; i < 3; i++) for (int k = 0; k < 3; k++) m[i][k] = (t.v[i][k] + t.v[(i + 1) % 3][k]) / 2;
        for (int i = 0; i < 4; i++) {
            Tri s;
            for (int k = 0; k < 3; k++) {
                s.v[0][k] = i < 3 ? t.v[i][k] : m[0][k];
                s.v[1][k] = i < 3 ? m[i][k] : m[1][k];
                s.v[2][k] = i < 3 ? m[(i + 2) % 3][k] : m[2][k];
            }
            add(s, depth + 1);
        }
    }
    bool above(double x, double y, double level, double reach) const {
        int a = std::max(0, int((x - reach - ox) / cell)), b = std::min(w - 1, int((x + reach - ox) / cell));
        int c = std::max(0, int((y - reach - oy) / cell)), d = std::min(h - 1, int((y + reach - oy) / cell));
        for (int j = c; j <= d; j++) for (int i = a; i <= b; i++) if (z[size_t(j) * size_t(w) + size_t(i)] > level) return true;
        return false;
    }
};

struct Mesh {
    std::vector<Tri> t;
    double lo[3] = {1e18, 1e18, 1e18}, hi[3] = {-1e18, -1e18, -1e18};
    double volume = 0, bin = 0.25;
    long open = 0;
    std::vector<int> start, item;
    Relief top, roof;

    void load(const std::string &path) {
        std::vector<char> b = slurp(path);
        uint32_t n = 0;
        if (b.size() >= 84) std::memcpy(&n, b.data() + 80, 4);
        bool ascii = b.size() > 5 && !std::memcmp(b.data(), "solid", 5);
        if (n > 0 && b.size() >= 84 + 50ull * n && (b.size() == 84 + 50ull * n || !ascii)) {
            t.resize(n);
            for (uint32_t i = 0; i < n; i++) {
                float v[9];
                std::memcpy(v, b.data() + 84 + 50ull * i + 12, 36);
                for (int j = 0; j < 9; j++) t[i].v[j / 3][j % 3] = double(v[j]);
            }
        } else {
            b.push_back(0);
            const char *p = b.data();
            Tri cur{};
            int k = 0;
            while ((p = std::strstr(p, "vertex"))) {
                p += 6;
                for (int j = 0; j < 3; j++) { char *e = nullptr; cur.v[k][j] = std::strtod(p, &e); p = e; }
                if (++k == 3) { t.push_back(cur); k = 0; }
            }
        }
        t.erase(std::remove_if(t.begin(), t.end(), [](const Tri &q) { for (auto &v : q.v) for (double x : v) if (!std::isfinite(x) || std::fabs(x) > 1e6) return true; return false; }), t.end());
        if (t.empty()) throw std::runtime_error("no triangles in " + path);
        double low = 1e18;
        for (const Tri &q : t) for (auto &v : q.v) low = std::min(low, v[2]);
        for (Tri &q : t) for (auto &v : q.v) {
            v[2] -= low;
            for (int k = 0; k < 3; k++) { lo[k] = std::min(lo[k], v[k]); hi[k] = std::max(hi[k], v[k]); }
        }
        for (const Tri &q : t) {
            const auto &a = q.v[0], &c = q.v[1], &d = q.v[2];
            volume += (a[0] * (c[1] * d[2] - c[2] * d[1]) - a[1] * (c[0] * d[2] - c[2] * d[0]) + a[2] * (c[0] * d[1] - c[1] * d[0])) / 6;
        }
        index();
    }

    void sink(double d) {
        for (Tri &q : t) for (auto &v : q.v) v[2] -= d;
        lo[2] -= d;
        hi[2] -= d;
        index();
        survey();
    }

    void index() {
        int n = std::max(1, int(std::ceil(hi[2] / bin)));
        if (n > 4000) { bin = hi[2] / 4000; n = 4001; }
        start.assign(size_t(n) + 1, 0);
        auto range = [&](const Tri &q) {
            double a = std::min({q.v[0][2], q.v[1][2], q.v[2][2]}), b = std::max({q.v[0][2], q.v[1][2], q.v[2][2]});
            return std::pair<int, int>{std::clamp(int(a / bin), 0, n - 1), a == b || b < 0 ? -1 : std::clamp(int(b / bin), 0, n - 1)};
        };
        for (const Tri &q : t) { auto [a, b] = range(q); for (int i = a; i <= b; i++) start[size_t(i) + 1]++; }
        for (size_t i = 0; i < size_t(n); i++) start[i + 1] += start[i];
        item.resize(size_t(start.back()));
        std::vector<int> at(start.begin(), start.end() - 1);
        for (size_t k = 0; k < t.size(); k++) { auto [a, b] = range(t[k]); for (int i = a; i <= b; i++) item[size_t(at[size_t(i)]++)] = int(k); }
    }

    void survey() {
        top.set(lo[0], lo[1], hi[0], hi[1]);
        roof.set(lo[0], lo[1], hi[0], hi[1]);
        double sign = volume < 0 ? -1 : 1;
        for (const Tri &q : t) {
            const auto &a = q.v[0], &c = q.v[1], &d = q.v[2];
            double ux = c[0] - a[0], uy = c[1] - a[1], uz = c[2] - a[2], vx = d[0] - a[0], vy = d[1] - a[1], vz = d[2] - a[2];
            double nx = uy * vz - uz * vy, ny = uz * vx - ux * vz, nz = ux * vy - uy * vx, n = std::sqrt(nx * nx + ny * ny + nz * nz);
            if (n < 1e-12) continue;
            top.add(q);
            if (sign * nz < -0.3 * n && std::max({a[2], c[2], d[2]}) > 0.3) roof.add(q);
        }
    }

    void checkEdges() {
        if (t.size() > 1500000) return;
        auto mix = [](uint64_t h) { h ^= h >> 30; h *= 0xbf58476d1ce4e5b9ull; h ^= h >> 27; h *= 0x94d049bb133111ebull; return h ^ (h >> 31); };
        auto corner = [&](const double *v) { uint64_t h = 1469598103934665603ull; for (int k = 0; k < 3; k++) h = mix(h ^ uint64_t(std::llround(v[k] * 1e4))) + 0x9e3779b97f4a7c15ull; return h; };
        std::array<std::vector<uint64_t>, 16> part;
        for (auto &p : part) p.reserve(t.size() / 4);
        for (const Tri &f : t) {
            uint64_t c[3] = {corner(f.v[0]), corner(f.v[1]), corner(f.v[2])};
            for (int i = 0; i < 3; i++) {
                uint64_t a = c[i], b = c[(i + 1) % 3];
                if (a == b) continue;
                uint64_t k = mix(std::min(a, b) * 3 + std::max(a, b));
                part[k >> 60].push_back((k << 1) | uint64_t(a < b));
            }
        }
        std::atomic<long> bad{0};
        struct None {};
        sweep<None>(4, 16, 1, [&](None &, int i) {
            std::vector<uint64_t> &p = part[size_t(i)];
            std::sort(p.begin(), p.end());
            for (size_t j = 0; j < p.size();) {
                long n = 0;
                size_t k = j;
                for (; k < p.size() && p[k] >> 1 == p[j] >> 1; k++) n += p[k] & 1 ? 1 : -1;
                if (n) bad++;
                j = k;
            }
        });
        open = bad;
    }

    template <class F> void each(double z, F &&f) const {
        if (z < 0 || z >= hi[2]) return;
        size_t s = std::min(size_t(z / bin), start.size() - 2);
        for (int i = start[s]; i < start[s + 1]; i++) {
            const Tri &T = t[size_t(item[size_t(i)])];
            bool u[3] = {T.v[0][2] > z, T.v[1][2] > z, T.v[2][2] > z};
            if (u[0] == u[1] && u[1] == u[2]) continue;
            double ux = 0, uy = 0, dx = 0, dy = 0;
            for (int k = 0; k < 3; k++) {
                int j = (k + 1) % 3;
                if (u[k] == u[j]) continue;
                const double *a = T.v[k], *b = T.v[j];
                bool rise = !u[k];
                if (b[2] < a[2] || (b[2] == a[2] && (b[0] < a[0] || (b[0] == a[0] && b[1] < a[1])))) std::swap(a, b);
                double q = (z - a[2]) / (b[2] - a[2]), X = a[0] + q * (b[0] - a[0]), Y = a[1] + q * (b[1] - a[1]);
                if (rise) { ux = X; uy = Y; } else { dx = X; dy = Y; }
            }
            f(dx, dy, ux, uy);
        }
    }

    void cut(double z, std::vector<Line> &out) const {
        out.clear();
        each(z, [&](double a, double b, double c, double d) { out.push_back({a, b, c, d}); });
    }
};

struct Slicer {
    struct Cross { double x; int row, s; };
    std::vector<Cross> cr, sorted;
    std::vector<int> count, pos;
    int section(const Mesh &m, double z, Bits &both, Bits &either, std::vector<Line> *lines) {
        both.clear();
        either.clear();
        cr.clear();
        if (lines) lines->clear();
        m.each(z, [&](double dx, double dy, double ux, double uy) {
            if (lines) lines->push_back({dx, dy, ux, uy});
            int s = uy > dy ? -1 : 1;
            double xl = s < 0 ? dx : ux, yl = s < 0 ? dy : uy, xh = s < 0 ? ux : dx, yh = s < 0 ? uy : dy;
            int a = std::max(G.edgeRow(yl), 0), b = std::min(G.edgeRow(yh), G.h);
            if (a >= b) return;
            double g = (xh - xl) / (yh - yl);
            for (int k = a; k < b; k++) cr.push_back({xl + (G.yc(k) - yl) * g, k, s});
        });
        count.assign(size_t(G.h) + 1, 0);
        for (const Cross &c : cr) count[size_t(c.row) + 1]++;
        for (size_t i = 0; i < size_t(G.h); i++) count[i + 1] += count[i];
        sorted.resize(cr.size());
        pos.assign(count.begin(), count.end());
        for (const Cross &c : cr) sorted[size_t(pos[size_t(c.row)]++)] = c;
        int leaky = 0;
        for (int y = 0; y < G.h; y++) {
            size_t a = size_t(count[size_t(y)]), b = size_t(count[size_t(y) + 1]);
            if (a == b) continue;
            std::sort(sorted.begin() + std::ptrdiff_t(a), sorted.begin() + std::ptrdiff_t(b), [](const Cross &p, const Cross &q) { return p.x < q.x || (p.x == q.x && p.s > q.s); });
            int w = 0;
            for (size_t i = a; i < b; i++) w += sorted[i].s;
            if (w) { leaky++; either.span(y, G.edgeCol(sorted[a].x) - 4, G.edgeCol(sorted[b - 1].x) + 4); continue; }
            for (size_t i = a; i + 1 < b; i++) {
                w += sorted[i].s;
                bool odd = (i - a) % 2 == 0;
                if (!w && !odd) continue;
                int p = G.edgeCol(sorted[i].x), q = G.edgeCol(sorted[i + 1].x);
                if (w && odd) both.span(y, p, q);
                either.span(y, p, q);
            }
        }
        return leaky;
    }
};

template <class T> struct Index {
    double cell = 0.5, ox = 0, oy = 0;
    int w = 0, h = 0;
    std::vector<int> start, item, fill;
    std::vector<std::pair<int, int>> pairs;
    const T *base = nullptr;
    void build(const std::vector<T> &v, double c = 0.5) {
        base = v.data();
        double x1 = -1e9, y1 = -1e9;
        ox = oy = 1e9;
        for (const T &s : v) { ox = std::min({ox, s.x0, s.x1}); x1 = std::max({x1, s.x0, s.x1}); oy = std::min({oy, s.y0, s.y1}); y1 = std::max({y1, s.y0, s.y1}); }
        if (v.empty()) { ox = oy = x1 = y1 = 0; }
        cell = std::max(c, std::sqrt((x1 - ox + 1) * (y1 - oy + 1) / 2e6));
        ox -= cell;
        oy -= cell;
        w = int((x1 - ox) / cell) + 2;
        h = int((y1 - oy) / cell) + 2;
        pairs.clear();
        for (size_t i = 0; i < v.size(); i++) {
            double dx = v[i].x1 - v[i].x0, dy = v[i].y1 - v[i].y0;
            int n = std::max(1, int(std::ceil(std::max(std::fabs(dx), std::fabs(dy)) / (cell * 0.34)))), last = -1;
            for (int k = 0; k <= n; k++) {
                int cx = int((v[i].x0 + dx * k / n - ox) / cell), cy = int((v[i].y0 + dy * k / n - oy) / cell), c2 = cy * w + cx;
                if (c2 != last) pairs.push_back({c2, int(i)});
                last = c2;
            }
        }
        start.assign(size_t(w) * size_t(h) + 1, 0);
        for (auto &p : pairs) start[size_t(p.first) + 1]++;
        for (size_t i = 0; i + 1 < start.size(); i++) start[i + 1] += start[i];
        item.resize(pairs.size());
        fill.assign(start.begin(), start.end());
        for (auto &p : pairs) item[size_t(fill[size_t(p.first)]++)] = p.second;
    }
    static double dist(const T &s, double x, double y) {
        double dx = s.x1 - s.x0, dy = s.y1 - s.y0, L = dx * dx + dy * dy;
        double t = L > 0 ? std::clamp(((x - s.x0) * dx + (y - s.y0) * dy) / L, 0.0, 1.0) : 0;
        return norm(x - s.x0 - t * dx, y - s.y0 - t * dy);
    }
    template <class F> void near(double x, double y, int ring, F &&f) const {
        int cx = int(std::floor((x - ox) / cell)), cy = int(std::floor((y - oy) / cell));
        for (int j = std::max(0, cy - ring); j <= std::min(h - 1, cy + ring); j++) for (int i = std::max(0, cx - ring); i <= std::min(w - 1, cx + ring); i++) {
            size_t c = size_t(j) * size_t(w) + size_t(i);
            for (int k = start[c]; k < start[c + 1]; k++) f(item[size_t(k)]);
        }
    }
    double nearest(double x, double y, double far, int *who = nullptr) const {
        double m = far;
        for (int r = 1;; r *= 2) {
            near(x, y, r, [&](int i) {
                const T &s = base[i];
                double d = dist(s, x, y);
                if constexpr (requires { s.w; }) d -= double(s.w) / 2;
                if (d < m) { m = d; if (who) *who = i; }
            });
            if (m < r * cell - 0.4 || r * cell > far + 0.4) return m;
        }
    }
};
