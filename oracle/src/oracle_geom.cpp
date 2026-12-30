#include "mesh.hpp"
#include "toolpath.hpp"
#include <chrono>
#include <mutex>
#include <numeric>

enum Kind { LAYER, ISLAND, SLIT, EDGE, STRAY, DOUBLE, OVER, UNDER, FLOAT, DUST, HANG, FREE, LOOSE, AIR, INSIDE, TOUCH, IDLE, PERCH, BARE, KINDS };

struct Defect {
    int kind = 0, layer = 0;
    double z = 0, h = 0, area = 0, thick = 0, size = 0, depth = 0, x0 = 0, y0 = 0, x1 = 0, y1 = 0, cx = 0, cy = 0, bead = 0;
    uint32_t line = 0;
};

struct Slab { double z, h; int layer; };

struct Hist {
    std::vector<double> b = std::vector<double>(4001, 0);
    void add(double v, double w) { b[size_t(std::clamp(int(std::lround(v * 400)) + 2000, 0, 4000))] += w; }
    void merge(const Hist &o) { for (size_t i = 0; i < b.size(); i++) b[i] += o.b[i]; }
    double total() const { return std::accumulate(b.begin(), b.end(), 0.0); }
    double at(double q) const {
        double s = total() * q, c = 0;
        if (s <= 0) return 0;
        for (size_t i = 0; i < b.size(); i++) if ((c += b[i]) >= s) return (double(i) - 2000) / 400;
        return 5;
    }
};

struct Sums {
    double iouTop = 0, iouBottom = 0, iouWorst = 1, iouWorstZ = 0, contour = 0, bare = 0, starved = 0, far = 0, farAt[3] = {0, 0, 0}, low = 0, high = 0, solidArea = 0, solidMass = 0, cantilever = 0, demanded = 0;
    double spans = 0, looseEnds = 0, needed = 0, held = 0;
    int heavy = 0, light = 0;
    Hist off, edge, beads, solid;
    std::vector<Defect> d;
    void merge(Sums &o) {
        iouTop += o.iouTop; iouBottom += o.iouBottom; contour += o.contour; bare += o.bare; starved += o.starved;
        low += o.low; high += o.high; solidArea += o.solidArea; solidMass += o.solidMass; cantilever += o.cantilever; demanded += o.demanded;
        spans += o.spans; looseEnds += o.looseEnds; needed += o.needed; held += o.held; heavy += o.heavy; light += o.light;
        if (o.iouWorst < iouWorst) { iouWorst = o.iouWorst; iouWorstZ = o.iouWorstZ; }
        if (o.far > far) { far = o.far; std::copy(o.farAt, o.farAt + 3, farAt); }
        off.merge(o.off); edge.merge(o.edge); beads.merge(o.beads); solid.merge(o.solid);
        d.insert(d.end(), o.d.begin(), o.d.end());
    }
};

struct Options {
    Shape shape;
    bool supports = false, bedOnly = false, json = false, timing = false;
    int threads = 0;
};

static Options opt;
static Mesh mesh;
static Toolpath tool;
static std::vector<Slab> slabs;
static Sums total;
static std::mutex gate;

struct Node { double area = 0, z = 0, h = 0; Defect d; bool carries = false, bed = false, model = false; std::vector<std::pair<int, int>> under; };
static std::vector<std::vector<Node>> nodes;

struct Sec {
    int id = -1;
    Bits mid, sure, may, fat;
    std::vector<Line> lines;
    double area = 0;
};

struct Lay {
    int id = -1;
    Bits raw, closed, filled;
};

struct Worker {
    Slicer cutter;
    Morph mo;
    std::vector<Sec> secs = std::vector<Sec>(4);
    std::vector<Lay> lays = std::vector<Lay>(3);
    Bits a, b, c, d, under, held, firm;
    std::vector<Comp> comps, islands;
    std::vector<Line> pieces;
    std::vector<float> fine, wide, tile, arch, mass;
    std::vector<int> stack, found;
    Labels labels;
    Index<Seg> beads;
    Sums sum;

    ~Worker() { std::lock_guard<std::mutex> hold(gate); total.merge(sum); }

    template <class T> static T &slot(std::vector<T> &ring, int s, bool &fresh) {
        T *o = &ring[0];
        for (T &r : ring) if (r.id == s) { fresh = false; return r; }
        for (T &r : ring) if (r.id < 0) { o = &r; break; } else if (std::abs(r.id - s) > std::abs(o->id - s)) o = &r;
        o->id = s;
        fresh = true;
        return *o;
    }

    void cutBand(double lo, double hi, Bits &mid, Bits &sure, Bits &may, std::vector<Line> *lines, Bits &p, Bits &q) {
        cutter.section(mesh, (lo + hi) / 2, mid, may, lines);
        sure = mid;
        double t = (hi - lo) * 0.02;
        for (double z : {lo + t, hi - t}) { cutter.section(mesh, z, p, q, nullptr); andTo(sure, p); orTo(may, q); }
    }

    Sec &sec(int s) {
        bool fresh;
        Sec &r = slot(secs, s, fresh);
        if (!fresh) return r;
        cutBand(slabs[size_t(s)].z - slabs[size_t(s)].h, slabs[size_t(s)].z, r.mid, r.sure, r.may, &r.lines, a, b);
        r.area = double(r.mid.count()) * G.area();
        r.fat = r.may;
        mo.dilate(r.fat, px(0.15));
        pieces.clear();
        double eps = 1.6 * G.px;
        for (const Line &q : r.lines) {
            double dx = q.x1 - q.x0, dy = q.y1 - q.y0, len = norm(dx, dy);
            if (len < 1e-6) continue;
            double nx = -dy / len * eps, ny = dx / len * eps;
            int n = std::max(1, int(std::ceil(len)));
            for (int i = 0; i < n; i++) {
                double t = (i + 0.5) / n, X = q.x0 + dx * t, Y = q.y0 + dy * t, u = double(i) / n, v = double(i + 1) / n;
                bool l = r.mid.at(X + nx, Y + ny), m = r.mid.at(X - nx, Y - ny);
                if (l != m) pieces.push_back({q.x0 + dx * u, q.y0 + dy * u, q.x0 + dx * v, q.y0 + dy * v, l ? 1 : -1});
            }
        }
        r.lines.swap(pieces);
        return r;
    }

    static void blot(const std::vector<Seg> &s, Bits &o) {
        const Seg *was = nullptr;
        for (const Seg &q : s) {
            bool cap = !was || q.start || was->x1 != q.x0 || was->y1 != q.y0 || was->w < q.w - 0.004f;
            capsule(o, q.x0, q.y0, q.x1, q.y1, double(q.w) / 2, cap);
            was = &q;
        }
    }

    Lay &lay(int s) {
        bool fresh;
        Lay &r = slot(lays, s, fresh);
        if (!fresh) return r;
        r.raw.clear();
        int k = slabs[size_t(s)].layer;
        if (k < 0) { r.closed.clear(); r.filled.clear(); return r; }
        const Bits &fat = sec(s).fat;
        blot(tool.model[size_t(k)].s, r.raw);
        r.closed = r.raw;
        mo.close(r.closed, px(0.15));
        a = r.closed;
        flip(a);
        labels.build(a);
        std::vector<char> out(labels.runs.size(), 0);
        for (size_t i = 0; i < labels.runs.size(); i++) {
            const Run &q = labels.runs[i];
            bool leak = q.y == 0 || q.y == G.h - 1 || q.a == 0 || q.e == G.w;
            for (int w = q.a >> 6; w <= (q.e - 1) >> 6 && !leak; w++) leak = (~fat.row(q.y)[w] & mask(w, q.a, q.e)) != 0;
            if (leak) out[size_t(labels.find(int(i)))] = 1;
        }
        r.filled = r.closed;
        for (size_t i = 0; i < labels.runs.size(); i++) if (!out[size_t(labels.find(int(i)))]) r.filled.span(labels.runs[i].y, labels.runs[i].a, labels.runs[i].e);
        return r;
    }

    static Defect base(int kind, int layer, double z, double h, const Comp &q) {
        Defect e;
        e.kind = kind;
        e.layer = layer;
        e.z = z;
        e.h = h;
        e.area = q.area;
        e.x0 = q.x0; e.y0 = q.y0; e.x1 = q.x1; e.y1 = q.y1;
        e.size = norm(q.x1 - q.x0, q.y1 - q.y0);
        const Run &m = q.runs[q.runs.size() / 2];
        e.cx = G.ox + (m.a + m.e) * 0.5 * G.px;
        e.cy = G.yc(m.y);
        return e;
    }
    Defect make(int kind, int s, const Comp &q) { return base(kind, s, slabs[size_t(s)].z, slabs[size_t(s)].h, q); }

    static bool bridgeable(double X, double Y, const Bits &hold, const Bits &inside, double most) {
        for (int k = 0; k < 8; k++) {
            double u = std::cos(k * PI / 8), v = std::sin(k * PI / 8), ends[2] = {1e9, 1e9};
            for (int side = 0; side < 2; side++) for (double t = 0; t < most; t += 0.15) {
                double g = side ? -t : t, x = X + u * g, y = Y + v * g;
                if (hold.at(x, y)) { ends[side] = t; break; }
                if (t > 0.6 && !inside.at(x, y)) break;
            }
            if (ends[0] + ends[1] <= most) return true;
        }
        return false;
    }

    void slab(int s) {
        const Slab &B = slabs[size_t(s)];
        Sec &S = sec(s);
        Lay &L = lay(s);
        double A = G.area();
        coverage(s, S, L);
        if (B.layer >= 0) {
            const Level &v = tool.model[size_t(B.layer)];
            beads.build(v.s);
            outline(s, S);
            repeats(s, v);
            density(s, S, v);
            balance(s, S, v);
            grounding(s, S, L, v);
        }
        if (opt.supports && s > 0) overhang(s, S);
        double miss = double(countSub(S.sure, L.filled)) * A, extra = double(countSub(L.raw, S.may)) * A;
        if (S.area + extra > 0.5) {
            double iou = std::max(0.0, S.area - miss) / (S.area + extra);
            sum.iouTop += std::max(0.0, S.area - miss);
            sum.iouBottom += S.area + extra;
            if (S.area > 4 && iou < sum.iouWorst) { sum.iouWorst = iou; sum.iouWorstZ = B.z; }
        }
    }

    void coverage(int s, Sec &S, Lay &L) {
        bool none = slabs[size_t(s)].layer < 0;
        components(S.sure, 0.06, islands);
        a = S.sure;
        subTo(a, L.filled);
        double lost = double(a.count()) * G.area(), all = double(S.sure.count()) * G.area();
        bool gone = none || (all > 0.5 && lost > 0.9 * all);
        for (const Comp &q : islands) {
            if (share(q, L.filled) > 0.35) continue;
            double t = thickness(q);
            for (const Run &r : q.runs) a.wipe(r.y, r.a, r.e);
            if (t < 0.25) continue;
            Defect e = make(gone ? LAYER : ISLAND, s, q);
            e.thick = t;
            sum.d.push_back(e);
        }
        if (none) return;
        if (a.any()) {
            mo.open(a, px(0.1));
            andTo(a, S.sure);
            components(a, 0.12, comps);
            if (!comps.empty()) { c = S.sure; mo.open(c, px(0.45)); mo.dilate(c, px(0.1)); }
            for (const Comp &q : comps) {
                double t = thickness(q);
                if (t < 0.18) continue;
                Defect e = make(share(q, c) < 0.5 ? SLIT : EDGE, s, q);
                e.thick = t;
                sum.d.push_back(e);
            }
        }
        a = L.raw;
        subTo(a, S.fat);
        components(a, 0.03, comps);
        if (comps.empty()) return;
        Index<Line> rim;
        rim.build(S.lines);
        for (const Comp &q : comps) {
            Defect e = make(STRAY, s, q);
            e.thick = thickness(q);
            size_t step = std::max<size_t>(1, q.runs.size() / 40);
            for (size_t i = 0; i < q.runs.size(); i += step) for (int x : {q.runs[i].a, (q.runs[i].a + q.runs[i].e) / 2, q.runs[i].e - 1}) e.depth = std::max(e.depth, S.lines.empty() ? 9.0 : rim.nearest(G.xc(x), G.yc(q.runs[i].y), 9));
            sum.d.push_back(e);
        }
    }

    void outline(int s, Sec &S) {
        firm = S.sure;
        mo.open(firm, px(0.21));
        const Slab &B = slabs[size_t(s)];
        const Level &v = tool.model[size_t(B.layer)];
        double lh = B.h, nominal = lh * (opt.shape.line - lh * (1 - PI / 4));
        for (const Line &q : S.lines) {
            double dx = q.x1 - q.x0, dy = q.y1 - q.y0, len = norm(dx, dy), nx = -dy / len * q.in, ny = dx / len * q.in;
            int n = std::max(1, int(std::ceil(len / 0.4)));
            for (int i = 0; i < n; i++) {
                double t = (i + 0.5) / n, X = q.x0 + dx * t, Y = q.y0 + dy * t, step = 0.1 + G.px / 2;
                if (!firm.at(X + nx * step, Y + ny * step) || S.may.at(X - nx * step, Y - ny * step)) continue;
                int who = -1;
                double m = beads.nearest(X, Y, 4.5, &who), w = len / n;
                if (s == 0 && m < 0.35) continue;
                sum.contour += w;
                if (m < 0.6) {
                    sum.off.add(m, w);
                    sum.edge.add(std::fabs(m), w);
                }
                if (m > 0.45) sum.bare += w;
                if (m > sum.far) { sum.far = m; sum.farAt[0] = X; sum.farAt[1] = Y; sum.farAt[2] = B.z; }
                if (who < 0) continue;
                const Seg &g = v.s[size_t(who)];
                double wide = double(g.w), r = (g.thread || wide < 1.02 * double(g.h) ? PI / 4 * wide * wide : double(g.h) * (wide - double(g.h) * (1 - PI / 4))) / nominal;
                sum.beads.add(std::min(r, 4.9), w);
                if (r < 0.65 && m > 0.05) sum.starved += w;
            }
        }
    }

    void repeats(int s, const Level &v) {
        const Slab &B = slabs[size_t(s)];
        Defect e;
        double run = 0;
        auto close = [&]() {
            if (run >= 3) {
                e.kind = DOUBLE; e.layer = s; e.z = B.z; e.h = B.h; e.size = run; e.area = run * opt.shape.line; e.depth = 2; e.thick = opt.shape.line;
                e.cx = (e.x0 + e.x1) / 2; e.cy = (e.y0 + e.y1) / 2;
                sum.d.push_back(e);
            }
            run = 0;
        };
        float least = float(0.4 * opt.shape.line * B.h);
        for (size_t i = 0; i < v.s.size(); i++) {
            const Seg &q = v.s[i];
            if (q.start) close();
            double len = q.len();
            if (len < 1e-3 || q.area < least || q.thread || q.role == IRONING) { close(); continue; }
            double ux = (q.x1 - q.x0) / len, uy = (q.y1 - q.y0) / len;
            int n = std::max(1, int(std::ceil(len / 0.5)));
            for (int k = 0; k < n; k++) {
                double t = (k + 0.5) / n, X = q.x0 + (q.x1 - q.x0) * t, Y = q.y0 + (q.y1 - q.y0) * t;
                bool twice = false;
                beads.near(X, Y, 1, [&](int j) {
                    if (twice || size_t(j) + 3 >= i) return;
                    const Seg &o = v.s[size_t(j)];
                    if (o.area < least || o.thread || o.role == IRONING) return;
                    double l = o.len();
                    if (l < 1e-3) return;
                    double ox = (o.x1 - o.x0) / l, oy = (o.y1 - o.y0) / l, along = (X - o.x0) * ox + (Y - o.y0) * oy;
                    if (std::fabs(ux * oy - uy * ox) > 0.15 || along < -0.05 || along > l + 0.05) return;
                    twice = std::fabs((X - o.x0) * oy - (Y - o.y0) * ox) < 0.22 * std::min(double(q.w), double(o.w));
                });
                if (!twice) { close(); continue; }
                if (run == 0) { e = Defect(); e.x0 = e.x1 = X; e.y0 = e.y1 = Y; e.line = q.line; }
                run += len / n;
                e.x0 = std::min(e.x0, X); e.x1 = std::max(e.x1, X); e.y0 = std::min(e.y0, Y); e.y1 = std::max(e.y1, Y);
            }
        }
        close();
    }

    void crowd(int s, std::vector<float> &m, int w, int h, double cell, float limit, double leastArea, double leastSize, std::vector<Defect> &seen) {
        for (int y = 1; y + 1 < h; y++) for (int x = 1; x + 1 < w; x++) {
            if (m[size_t(y) * size_t(w) + size_t(x)] <= limit) continue;
            stack.assign(1, y * w + x);
            size_t n = 0;
            double worst = 0, all = 0;
            int x0 = x, x1 = x, y0 = y, y1 = y, bx = x, by = y;
            while (!stack.empty()) {
                int k = stack.back();
                stack.pop_back();
                double v = double(m[size_t(k)]);
                if (v <= double(limit)) continue;
                m[size_t(k)] = 0;
                int cx = k % w, cy = k / w;
                n++;
                all += v;
                if (v > worst) { worst = v; bx = cx; by = cy; }
                x0 = std::min(x0, cx); x1 = std::max(x1, cx); y0 = std::min(y0, cy); y1 = std::max(y1, cy);
                for (int j = -1; j <= 1; j++) for (int i = -1; i <= 1; i++) if (cx + i > 0 && cy + j > 0 && cx + i + 1 < w && cy + j + 1 < h && m[size_t(k + j * w + i)] > limit) stack.push_back(k + j * w + i);
            }
            Defect e;
            e.kind = OVER; e.layer = s; e.z = slabs[size_t(s)].z; e.h = slabs[size_t(s)].h;
            e.area = double(n) * cell * cell;
            e.x0 = G.ox + x0 * cell; e.x1 = G.ox + (x1 + 1) * cell; e.y0 = G.oy + y0 * cell; e.y1 = G.oy + (y1 + 1) * cell;
            e.size = norm(e.x1 - e.x0, e.y1 - e.y0);
            e.cx = G.ox + (bx + 0.5) * cell; e.cy = G.oy + (by + 0.5) * cell;
            e.thick = worst;
            e.depth = all / double(n);
            if (e.area < leastArea || e.size < leastSize) continue;
            bool dup = false;
            for (const Defect &o : seen) dup |= e.x0 < o.x1 && o.x0 < e.x1 && e.y0 < o.y1 && o.y0 < e.y1;
            if (dup) continue;
            const Level &v = tool.model[size_t(slabs[size_t(s)].layer)];
            double most = 0, len = 0, nominal = e.h * (opt.shape.line - e.h * (1 - PI / 4));
            beads.near(e.cx, e.cy, 1, [&](int i) { const Seg &q = v.s[size_t(i)]; double l = q.len(); most += l * double(q.area); len += l; });
            e.bead = len > 0 ? most / len / nominal : 0;
            seen.push_back(e);
            sum.d.push_back(e);
        }
    }

    void density(int s, Sec &S, const Level &v) {
        const double CELL = 0.25;
        double H = slabs[size_t(s)].h;
        int w = int(G.w * G.px / CELL) + 2, h = int(G.h * G.px / CELL) + 2, tw = G.ww, th = (G.h + 63) / 64;
        mass.assign(size_t(w) * size_t(h), 0);
        tile.assign(size_t(tw) * size_t(th), 0);
        arch.assign(tile.size(), 0);
        double T = 1 / (64 * G.px);
        for (const Seg &q : v.s) {
            double dx = q.x1 - q.x0, dy = q.y1 - q.y0, len = norm(dx, dy);
            if (len < 1e-9) continue;
            int n = std::max(1, int(std::ceil(len / 0.12)));
            double part = double(q.area) * len / n / 5, ease = q.thread ? H / std::max(0.05, double(q.w)) : double(q.h) > 1.5 * H ? H / double(q.h) : 1, ux = -dy / len * double(q.w) * 0.2, uy = dx / len * double(q.w) * 0.2;
            for (int i = 0; i < n; i++) for (int k = -2; k <= 2; k++) {
                double t = (i + 0.5) / n, x = q.x0 + dx * t + k * ux - G.ox, y = q.y0 + dy * t + k * uy - G.oy;
                if (x < 0 || y < 0) continue;
                size_t cx = size_t(x / CELL), cy = size_t(y / CELL), tx = size_t(x * T), ty = size_t(y * T);
                if (cx < size_t(w) && cy < size_t(h)) mass[cy * size_t(w) + cx] += float(part * ease);
                if (tx < size_t(tw) && ty < size_t(th)) { tile[ty * size_t(tw) + tx] += float(part); if (q.role == BRIDGE) arch[ty * size_t(tw) + tx] += float(part); }
            }
        }
        float full = float(1 / (4 * CELL * CELL * H));
        fine.assign(mass.size(), 0);
        for (size_t y = 0; y + 1 < size_t(h); y++) {
            const float *p = &mass[y * size_t(w)], *q = p + w;
            float *o = &fine[y * size_t(w)];
            for (int x = 0; x + 1 < w; x++) o[x] = (p[x] + p[x + 1] + q[x] + q[x + 1]) * full;
        }
        int cw = w / 2, ch = h / 2;
        wide.assign(size_t(cw) * size_t(ch), 0);
        for (int y = 1; y + 1 < ch; y++) for (int x = 1; x + 1 < cw; x++) {
            float t = 0;
            for (int j = -1; j <= 1; j++) for (int i = -1; i <= 1; i++) t += fine[size_t(2 * (y + j)) * size_t(w) + size_t(2 * (x + i))];
            wide[size_t(y) * size_t(cw) + size_t(x)] = t / 9;
        }
        std::vector<Defect> seen;
        crowd(s, fine, w, h, CELL, 1.6f, 1.2, 3, seen);
        crowd(s, wide, cw, ch, 2 * CELL, 1.38f, 1, 0, seen);

        c = S.sure;
        if (s > 0 && s + 1 < int(slabs.size())) { Bits &next = sec(s + 1).may; subTo(c, next); }
        double side = 64 * G.px;
        for (int ty = 0; ty < th; ty++) for (int x = 0; x < tw; x++) {
            size_t n = 0, k = size_t(ty) * size_t(tw) + size_t(x), rows = size_t(std::min(G.h, ty * 64 + 64) - ty * 64);
            for (size_t y = 0; y < rows; y++) n += size_t(std::popcount(c.row(ty * 64 + int(y))[x]));
            if (n < 4055 || arch[k] > 0.1f * tile[k]) continue;
            double area = double(n) * G.area(), r = double(tile[k]) / (area * H);
            sum.solidArea += area;
            sum.solidMass += area * r;
            sum.solid.add(std::min(r, 4.9), area);
            if (r > 0.78) continue;
            Defect e;
            e.kind = UNDER; e.layer = s; e.z = slabs[size_t(s)].z; e.h = H; e.area = area; e.thick = r; e.size = side;
            e.depth = 1 - r;
            e.x0 = G.ox + x * side; e.x1 = e.x0 + side; e.y0 = G.oy + ty * side; e.y1 = e.y0 + side;
            e.cx = (e.x0 + e.x1) / 2; e.cy = (e.y0 + e.y1) / 2;
            sum.d.push_back(e);
        }
    }

    void balance(int s, Sec &S, const Level &v) {
        double H = slabs[size_t(s)].h, got = 0, rim = 0;
        for (const Seg &q : v.s) got += double(q.area) * q.len() * (q.thread ? H / std::max(0.05, double(q.w)) : double(q.h) > 1.5 * H ? H / double(q.h) : 1);
        for (const Line &q : S.lines) rim += norm(q.x1 - q.x0, q.y1 - q.y0);
        double most = (double(S.may.count()) * G.area() + 0.05 * rim) * H;
        a = S.sure;
        mo.erode(a, px(0.3));
        double band = double(S.sure.count() - a.count()) * G.area();
        b = S.sure;
        if (s > 0 && s + 1 < int(slabs.size())) subTo(b, sec(s + 1).may);
        andTo(b, a);
        double least = (0.75 * band + 0.6 * double(b.count()) * G.area()) * H;
        sum.high += most;
        sum.low += least;
        if (got > 1.15 * most + 0.4) sum.heavy++;
        if (got < 0.75 * least - 0.4) sum.light++;
    }

    void support(double bottom, double low, double high, Bits &o) {
        auto it = std::lower_bound(tool.support.begin(), tool.support.end(), bottom + low, [](const Level &q, double v) { return q.z < v; });
        for (; it != tool.support.end() && it->z < bottom + high; ++it) blot(it->s, o);
    }

    void grounding(int s, Sec &S, Lay &L, const Level &v) {
        double bottom = slabs[size_t(s)].z - slabs[size_t(s)].h;
        if (bottom < 0.1 || s == 0) return;
        under.clear();
        support(bottom, -0.45, 0.05, under);
        auto it = std::lower_bound(tool.model.begin(), tool.model.end(), bottom - 0.06, [](const Level &q, double u) { return q.z < u; });
        for (; it != tool.model.end() && it->z < bottom + 0.05; ++it) blot(it->s, under);
        held = under;
        mo.dilate(held, px(0.12));
        Lay &P = lay(s - 1);
        Bits &below = sec(s - 1).may;
        d = P.filled;
        orTo(d, under);
        mo.dilate(d, px(0.3));
        components(L.closed, 0.1, comps);
        for (const Comp &q : comps) {
            double hold = double(runCount(q, held)) * G.area();
            if (hold > std::max(0.05, 0.02 * q.area)) continue;
            bool part = share(q, S.fat) > 0.5, stood = share(q, below) > 0.05;
            if (part && !stood) { sum.demanded += q.area; continue; }
            Defect e = make(part && share(q, P.filled) > 0.95 ? DUST : FLOAT, s, q);
            e.thick = thickness(q);
            sum.d.push_back(e);
        }
        a = L.closed;
        andTo(a, sec(s - 1).sure);
        subTo(a, d);
        if (a.any()) {
            mo.open(a, px(0.12));
            components(a, 0.4, comps);
            for (const Comp &q : comps) { Defect e = make(HANG, s, q); e.thick = thickness(q); sum.d.push_back(e); }
        }
        Defect one, two;
        double free1 = 0, free2 = 0, ends = 0;
        auto mark = [&](Defect &e, double X, double Y, uint32_t line, double n) {
            if (n == 0) { e.x0 = e.x1 = X; e.y0 = e.y1 = Y; e.cx = X; e.cy = Y; e.line = line; }
            e.x0 = std::min(e.x0, X); e.x1 = std::max(e.x1, X); e.y0 = std::min(e.y0, Y); e.y1 = std::max(e.y1, Y);
        };
        auto turns = [&](size_t i, int step, double dx, double dy) {
            double gone = 0;
            for (size_t k = i;; k += size_t(step)) {
                if (step > 0 ? k + 1 >= v.s.size() || v.s[k + 1].start : v.s[k].start || k == 0) return true;
                const Seg &n = v.s[k + size_t(step)];
                double ex = (n.x1 - n.x0) * step, ey = (n.y1 - n.y0) * step, m = norm(ex, ey);
                if (m > 0.8 || gone > 1.5) return m > 0 && dx * ex + dy * ey < -0.5 * m;
                gone += m;
            }
        };
        auto close = [&](double X, double Y) {
            for (double t = 0; t <= 1.5; t += 0.25) for (int k = 0; k < 16; k++) if (held.at(X + std::cos(k * PI / 8) * t, Y + std::sin(k * PI / 8) * t)) return true;
            return false;
        };
        for (size_t i = 0; i < v.s.size(); i++) {
            size_t from = i;
            double u0 = v.s[i].x0, v0 = v.s[i].y0, u1 = v.s[i].x1, v1 = v.s[i].y1, dx = u1 - u0, dy = v1 - v0, len = norm(dx, dy);
            if (len < 0.2) continue;
            uint32_t line = v.s[i].line;
            for (; i + 1 < v.s.size(); i++) {
                const Seg &n = v.s[i + 1];
                double ex = n.x1 - n.x0, ey = n.y1 - n.y0, m = norm(ex, ey);
                if (n.start || m < 1e-6 || dx * ex + dy * ey < 0.999 * len * m) break;
                u1 = n.x1;
                v1 = n.y1;
            }
            dx = u1 - u0;
            dy = v1 - v0;
            len = norm(dx, dy);
            if (len < 3) continue;
            dx /= len;
            dy /= len;
            double air = 0;
            int n = int(std::ceil(len / 0.4));
            for (int k = 0; k < n; k++) { double t = (k + 0.5) / n * len; if (!held.at(u0 + dx * t, v0 + dy * t) && !d.at(u0 + dx * t, v0 + dy * t)) air += len / n; }
            if (air < 0.6 * len || air < 2) continue;
            sum.spans++;
            ends += 2;
            int free = 0, soft = 0;
            for (int side = 0; side < 2; side++) {
                double X = side ? u1 : u0, Y = side ? v1 : v0, k = side ? 1 : -1;
                if (d.at(X, Y) || close(X, Y) || !turns(side ? i : from, side ? 1 : -1, k * dx, k * dy)) continue;
                bool possible = !S.fat.at(X, Y) || below.at(X, Y) || bridgeable(X, Y, held, S.fat, 16);
                (possible ? free : soft)++;
            }
            sum.cantilever += soft;
            sum.looseEnds += free;
            double X = (u0 + u1) / 2, Y = (v0 + v1) / 2;
            if (free == 1) { mark(one, X, Y, line, free1); free1++; }
            if (free == 2) { mark(two, X, Y, line, free2); free2++; }
        }
        for (int k = 0; k < 2; k++) {
            Defect &e = k ? two : one;
            double n = k ? free2 : free1;
            if (n < 1) continue;
            e.kind = k ? LOOSE : FREE; e.layer = s; e.z = slabs[size_t(s)].z; e.h = slabs[size_t(s)].h; e.size = n; e.area = n * 0.5; e.thick = n * (k ? 2 : 1) / ends; e.depth = n;
            sum.d.push_back(e);
        }
    }

    bool standsOnModel(double x, double y, double z) const {
        x += 1.37e-4;
        y += 2.11e-4;
        for (const Tri &t : mesh.t) {
            const auto &p = t.v[0], &q = t.v[1], &r = t.v[2];
            if ((x < p[0] && x < q[0] && x < r[0]) || (x > p[0] && x > q[0] && x > r[0]) || std::min({p[2], q[2], r[2]}) > z) continue;
            double d0 = (q[0] - p[0]) * (y - p[1]) - (q[1] - p[1]) * (x - p[0]), d1 = (r[0] - q[0]) * (y - q[1]) - (r[1] - q[1]) * (x - q[0]), d2 = (p[0] - r[0]) * (y - r[1]) - (p[1] - r[1]) * (x - r[0]);
            if (!((d0 > 0 && d1 > 0 && d2 > 0) || (d0 < 0 && d1 < 0 && d2 < 0))) continue;
            if ((p[2] * d1 + q[2] * d2 + r[2] * d0) / (d0 + d1 + d2) < z - 0.05) return true;
        }
        return false;
    }

    void overhang(int s, Sec &S) {
        double H = slabs[size_t(s)].h, bottom = slabs[size_t(s)].z - H, reach = H / std::tan(25 * PI / 180);
        a = sec(s - 1).may;
        mo.dilate(a, px(reach + 0.05));
        b = S.sure;
        subTo(b, a);
        if (!b.any() || bottom < 0.6) return;
        mo.open(b, px(0.25));
        components(b, 1, comps);
        if (comps.empty()) return;
        c.clear();
        for (int j = s - 2; j >= 0 && slabs[size_t(j)].z > bottom - 0.6; j--) orTo(c, sec(j).may);
        under.clear();
        support(bottom, -0.5, 0.05, under);
        mo.dilate(under, px(1.4));
        for (const Comp &q : comps) {
            sum.needed += q.area;
            double cov = share(q, under);
            if (cov > 0.4) { sum.held += q.area; continue; }
            if (share(q, c) > 0.5) continue;
            size_t step = std::max<size_t>(1, q.px / 60), at = step / 2, seen = 0;
            int ok = 0, all = 0, blocked = 0;
            double far = 0;
            for (const Run &r : q.runs) {
                for (; at < seen + size_t(r.e - r.a); at += step) {
                    double X = G.xc(r.a + int(at - seen)), Y = G.yc(r.y), near = 6;
                    all++;
                    ok += bridgeable(X, Y, a, S.fat, 10);
                    for (int k = 0; k < 16; k++) for (double t = 0.2; t < near; t += 0.2) if (a.at(X + std::cos(k * PI / 8) * t, Y + std::sin(k * PI / 8) * t)) { near = t; break; }
                    far = std::max(far, near);
                    if (opt.bedOnly && all <= 8) blocked += standsOnModel(X, Y, bottom);
                }
                seen += size_t(r.e - r.a);
            }
            if (!all || ok > 0.5 * all || (opt.bedOnly && 2 * blocked >= std::min(all, 8))) continue;
            Defect e = make(BARE, s, q);
            e.thick = far + reach;
            e.depth = 1 - cov;
            sum.d.push_back(e);
        }
    }

    void column(int j) {
        const Level &v = tool.support[size_t(j)];
        double h = v.h, bottom = v.z - h;
        Bits &own = firm;
        own.clear();
        blot(v.s, own);
        std::vector<Comp> parts;
        components(own, 0.05, parts);
        std::vector<Node> &mine = nodes[size_t(j)];
        mine.resize(parts.size());
        cutBand(std::max(0.0, bottom), v.z, c, b, d, nullptr, a, under);
        mo.erode(b, px(0.1));
        andTo(b, own);
        components(b, 0.15, comps);
        for (const Comp &q : comps) { Defect e = base(INSIDE, j, v.z, h, q); if ((e.thick = thickness(q)) > 0.14) sum.d.push_back(e); }
        auto model = std::lower_bound(tool.model.begin(), tool.model.end(), bottom - 0.45, [](const Level &q, double u) { return q.z < u; });
        for (int side = 0; side < 2; side++) {
            c.clear();
            bool some = false;
            for (auto it = model; it != tool.model.end() && it->z - it->h < v.z + 0.03; ++it) {
                if (std::fabs(side ? it->z - it->h - v.z : it->z - bottom) > 0.02) continue;
                blot(it->s, c);
                some = true;
            }
            if (!some) continue;
            andTo(c, own);
            mo.open(c, px(0.08));
            components(c, 0.3, comps);
            for (const Comp &q : comps) { Defect e = base(TOUCH, j, v.z, h, q); e.depth = side; if ((e.thick = thickness(q)) > 0.18) sum.d.push_back(e); }
        }
        under.clear();
        for (auto it = model; it != tool.model.end() && it->z < bottom + 0.05; ++it) blot(it->s, under);
        for (size_t k = 0; k < parts.size(); k++) {
            const Comp &q = parts[k];
            Node &n = mine[k];
            n.area = q.area;
            n.z = v.z;
            n.h = h;
            n.d = base(IDLE, j, v.z, h, q);
            n.bed = bottom < 0.1;
            n.model = double(runCount(q, under)) * G.area() > 0.05;
            size_t step = std::max<size_t>(1, q.runs.size() / 80);
            for (size_t i = 0; i < q.runs.size() && !n.carries; i += step) for (int x = q.runs[i].a; x < q.runs[i].e && !n.carries; x += std::max(1, px(1))) n.carries = mesh.roof.above(G.xc(x), G.yc(q.runs[i].y), bottom + 0.05, 1.5);
        }
        double best = 0;
        for (int i = j - 1; i >= 0 && tool.support[size_t(i)].z > bottom - 0.45; i--) {
            const Level &o = tool.support[size_t(i)];
            if (o.z > bottom + 0.05) continue;
            if (best > 0 && o.z < best - 0.02) break;
            best = o.z;
            a.clear();
            blot(o.s, a);
            components(a, 0.05, comps);
            c = own;
            mo.dilate(c, px(0.15));
            labels.build(c);
            for (size_t w = 0; w < comps.size(); w++) {
                if (!runCount(comps[w], c)) continue;
                b.clear();
                for (const Run &r : comps[w].runs) b.span(r.y, r.a, r.e);
                mo.dilate(b, px(0.15));
                for (size_t k = 0; k < parts.size(); k++) {
                    const Comp &p = parts[k];
                    if (p.x0 > comps[w].x1 + 0.3 || comps[w].x0 > p.x1 + 0.3 || p.y0 > comps[w].y1 + 0.3 || comps[w].y0 > p.y1 + 0.3) continue;
                    if (double(runCount(p, b)) * G.area() > std::max(0.04, 0.02 * std::min(p.area, comps[w].area))) mine[k].under.push_back({i, int(w)});
                }
            }
        }
        for (const Node &n : mine) if (!n.bed && !n.model && n.under.empty()) { Defect e = n.d; e.kind = AIR; sum.d.push_back(e); }
    }
};

struct Cluster {
    int kind = 0, layers = 0, last = -1;
    double z0 = 1e9, z1 = -1e9, area = 0, volume = 0, worst = 0, thick = 0, size = 0, depth = 0, excess = 0, peak = 0, bead = 0, x = 0, y = 0, z = 0, ratio = 0, x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9;
    uint32_t line = 0;
};

static std::vector<Cluster> cluster(std::vector<Defect> &d) {
    std::sort(d.begin(), d.end(), [](const Defect &a, const Defect &b) {
        if (a.kind != b.kind) return a.kind < b.kind;
        if (a.layer != b.layer) return a.layer < b.layer;
        if (a.area != b.area) return a.area > b.area;
        return a.cx != b.cx ? a.cx < b.cx : a.cy < b.cy;
    });
    std::vector<int> up(d.size());
    std::iota(up.begin(), up.end(), 0);
    auto find = [&](int i) { while (up[size_t(i)] != i) i = up[size_t(i)] = up[size_t(up[size_t(i)])]; return i; };
    size_t back = 0;
    for (size_t i = 0; i < d.size(); i++) {
        while (back < i && (d[back].kind != d[i].kind || d[back].layer < d[i].layer - 2)) back++;
        size_t seen = 0;
        for (size_t j = i; j-- > back && seen < 4000; seen++) {
            const Defect &p = d[i], &q = d[j];
            if (p.x0 > q.x1 + 0.2 || q.x0 > p.x1 + 0.2 || p.y0 > q.y1 + 0.2 || q.y0 > p.y1 + 0.2) continue;
            int u = find(int(i)), v = find(int(j));
            if (u != v) up[size_t(std::max(u, v))] = std::min(u, v);
        }
    }
    std::vector<int> id(d.size(), -1);
    std::vector<Cluster> out;
    for (size_t i = 0; i < d.size(); i++) {
        size_t r = size_t(find(int(i)));
        if (id[r] < 0) { id[r] = int(out.size()); out.emplace_back(); out.back().kind = d[i].kind; }
        Cluster &c = out[size_t(id[r])];
        const Defect &e = d[i];
        if (c.last != e.layer) { c.layers++; c.last = e.layer; }
        c.z0 = std::min(c.z0, e.z - e.h);
        c.z1 = std::max(c.z1, e.z);
        c.area += e.area;
        c.volume += e.area * e.h;
        c.ratio += e.area * e.depth;
        c.excess += e.area * e.h * (e.depth - 1);
        c.peak = std::max(c.peak, e.area * e.h * (e.depth - 1));
        c.bead = std::max(c.bead, e.bead);
        if (e.area > c.worst) { c.worst = e.area; c.x = e.cx; c.y = e.cy; c.z = e.z; c.line = e.line; }
        c.depth = std::max(c.depth, e.depth);
        c.size = std::max(c.size, e.size);
        c.thick = std::max(c.thick, e.thick);
        c.x0 = std::min(c.x0, e.x0); c.y0 = std::min(c.y0, e.y0); c.x1 = std::max(c.x1, e.x1); c.y1 = std::max(c.y1, e.y1);
    }
    for (Cluster &c : out) c.ratio /= std::max(1e-9, c.area);
    std::sort(out.begin(), out.end(), [](const Cluster &a, const Cluster &b) { return a.kind != b.kind ? a.kind < b.kind : a.volume > b.volume; });
    return out;
}

static double shiftX = 0, shiftY = 0;

static double misfit(const std::vector<Line> &rim, const Index<Seg> &ix, double dx, double dy, size_t step) {
    double s = 0, w = 0;
    for (size_t i = 0; i < rim.size(); i += step) {
        const Line &l = rim[i];
        double len = norm(l.x1 - l.x0, l.y1 - l.y0);
        int n = std::clamp(int(len / 2), 1, 20);
        for (int k = 0; k < n; k++) {
            double t = (k + 0.5) / n;
            s += std::min(1.0, std::fabs(ix.nearest(l.x0 + (l.x1 - l.x0) * t - dx, l.y0 + (l.y1 - l.y0) * t - dy, 1.0))) * len / n;
        }
        w += len;
    }
    return w > 0 ? s / w : 1;
}

static double sunk = 0;

static void align() {
    struct Probe { std::vector<Line> rim; Index<Seg> ix; std::vector<Seg> s; };
    std::vector<Level> &v = tool.all;
    if (v.empty()) return;
    std::vector<Probe> probes(6);
    std::vector<std::pair<double, double>> tries{{0, 0}};
    double lh = opt.shape.layer;
    std::vector<double> heightsAt(probes.size(), 0);
    for (size_t i = 0; i < probes.size(); i++) {
        double z = (0.06 + 0.16 * double(i)) * std::min(mesh.hi[2], v.back().z);
        size_t k = std::min(size_t(std::lower_bound(v.begin(), v.end(), z, [](const Level &l, double u) { return l.z < u; }) - v.begin()), v.size() - 1);
        Probe &p = probes[i];
        heightsAt[i] = v[k].z;
        mesh.cut(v[k].z - lh / 2, p.rim);
        double a = 1e9, b = 1e9, c = -1e9, d = -1e9, e = 1e9, f = 1e9, g = -1e9, h = -1e9;
        for (Seg s : v[k].s) {
            if (s.role == SUPPORT || s.role == ADHESION) continue;
            double H = s.h > 0 ? double(s.h) : lh;
            s.w = float(s.area < PI / 4 * H * H ? std::sqrt(4 * double(s.area) / PI) : double(s.area) / H + H * (1 - PI / 4));
            p.s.push_back(s);
            double r = double(s.w) / 2;
            a = std::min({a, s.x0 - r, s.x1 - r}); c = std::max({c, s.x0 + r, s.x1 + r}); b = std::min({b, s.y0 - r, s.y1 - r}); d = std::max({d, s.y0 + r, s.y1 + r});
        }
        for (const Line &l : p.rim) { e = std::min({e, l.x0, l.x1}); g = std::max({g, l.x0, l.x1}); f = std::min({f, l.y0, l.y1}); h = std::max({h, l.y0, l.y1}); }
        p.ix.build(p.s);
        if (p.rim.empty() || p.s.empty()) continue;
        tries.push_back({(e + g - a - c) / 2, (f + h - b - d) / 2});
        tries.push_back({e - a, f - b});
        tries.push_back({g - c, h - d});
    }
    auto score = [&](double dx, double dy) {
        double s = 0;
        int n = 0;
        for (const Probe &p : probes) if (!p.rim.empty()) { s += p.s.empty() ? 1 : misfit(p.rim, p.ix, dx, dy, std::max<size_t>(1, p.rim.size() / 250)); n++; }
        return n ? s / n : 1;
    };
    std::vector<double> marks(tries.size());
    struct None {};
    sweep<None>(opt.threads, int(tries.size()), 1, [&](None &, int i) { marks[size_t(i)] = score(tries[size_t(i)].first, tries[size_t(i)].second); });
    size_t pick = 0;
    for (size_t i = 1; i < tries.size(); i++) if (marks[i] < marks[pick] - (pick ? 1e-6 : 0.01)) pick = i;
    double x = tries[pick].first, y = tries[pick].second, best = marks[pick];
    for (double step : {0.08, 0.04, 0.02, 0.01}) for (int turn = 0; turn < 6; turn++) {
        double at[4][2] = {{x - step, y}, {x + step, y}, {x, y - step}, {x, y + step}}, got[4];
        sweep<None>(opt.threads, 4, 1, [&](None &, int i) { got[i] = score(at[i][0], at[i][1]); });
        int k = int(std::min_element(got, got + 4) - got);
        if (got[k] >= best - 2e-4) break;
        best = got[k];
        x = at[k][0];
        y = at[k][1];
    }
    std::vector<Line> low, next;
    auto length = [](const std::vector<Line> &q) { double n = 0; for (const Line &l : q) n += norm(l.x1 - l.x0, l.y1 - l.y0); return n; };
    mesh.cut(lh / 2, low);
    mesh.cut(1.5 * lh, next);
    if (length(low) < 0.2 * length(next)) {
        std::vector<std::vector<Line>> was;
        for (size_t i = 0; i < probes.size(); i++) { was.push_back(probes[i].rim); mesh.cut(heightsAt[i] + lh / 2, probes[i].rim); }
        if (score(x, y) < 0.8 * best) { sunk = lh; mesh.sink(lh); }
        else for (size_t i = 0; i < probes.size(); i++) probes[i].rim = was[i];
    }
    shiftX = x;
    shiftY = y;
    for (Level &l : v) for (Seg &s : l.s) { s.x0 += x; s.x1 += x; s.y0 += y; s.y1 += y; }
}

struct Sorter {
    Slicer cutter;
    Morph mo;
    Bits a, b;
};

static void classify() {
    double first = tool.all.empty() ? 0 : tool.all.front().z;
    sweep<Sorter>(opt.threads, int(tool.all.size()), 2, [&](Sorter &w, int i) {
        Level &l = tool.all[size_t(i)];
        bool some = false;
        for (const Seg &s : l.s) some |= s.role == UNKNOWN;
        if (!some) return;
        w.cutter.section(mesh, l.z - std::min(l.z, opt.shape.layer) / 2, w.a, w.b, nullptr);
        w.mo.dilate(w.b, px(0.4));
        for (size_t p = 0; p < l.s.size();) {
            size_t q = p;
            double in = 0, all = 0, shade = 0;
            for (; q < l.s.size() && l.s[q].path == l.s[p].path; q++) {
                const Seg &s = l.s[q];
                int n = std::max(1, int(s.len() / 0.8));
                for (int k = 0; k < n; k++) {
                    double t = (k + 0.5) / n, X = s.x0 + (s.x1 - s.x0) * t, Y = s.y0 + (s.y1 - s.y0) * t, u = s.len() / n + 1e-6;
                    all += u;
                    if (w.b.at(X, Y)) in += u;
                    else if (mesh.roof.above(X, Y, l.z + 0.05, 1.0)) shade += u;
                }
            }
            if (l.s[p].role == UNKNOWN) {
                Role r = WALL;
                if (in < 0.5 * all) r = opt.supports || shade > 0.5 * all ? SUPPORT : l.z < first + 0.15 ? ADHESION : WALL;
                for (size_t k = p; k < q; k++) l.s[k].role = r;
            }
            p = q;
        }
    });
    if (opt.supports || tool.tagged) return;
    double some = 0;
    for (const Level &l : tool.all) for (const Seg &s : l.s) if (s.role == SUPPORT) some += s.len();
    if (some < std::max(150.0, 0.005 * tool.length)) for (Level &l : tool.all) for (Seg &s : l.s) if (s.role == SUPPORT) s.role = WALL;
}

static std::string brief(const char *f, double a = 0, double b = 0, double c = 0) {
    char t[256];
    std::snprintf(t, sizeof t, f, a, b, c);
    return t;
}

int main(int argc, char **argv) {
    auto t0 = std::chrono::steady_clock::now(), was = t0;
    auto lap = [&](const char *name) {
        auto now = std::chrono::steady_clock::now();
        if (opt.timing) std::fprintf(stderr, "%-10s %.1f ms\n", name, std::chrono::duration<double, std::milli>(now - was).count());
        was = now;
    };
    try {
        Args args(argc, argv, {"--supports", "--support-build-plate-only", "--json", "--timing"});
        if (args.plain.size() != 2) throw std::runtime_error("usage: oracle_geom <stl> <gcode> [--line-width 0.45] [--layer-height 0.2] [--filament 1.75] [--supports] [--support-build-plate-only] [--threads n] [--json]");
        opt.shape.line = args.num("--line-width", 0.45);
        opt.shape.layer = args.num("--layer-height", 0.2);
        opt.shape.filament = args.num("--filament", 1.75);
        opt.bedOnly = args.has("--support-build-plate-only");
        opt.supports = args.has("--supports") || opt.bedOnly;
        opt.json = args.has("--json");
        opt.timing = args.has("--timing");
        opt.threads = int(args.num("--threads", 0));
        if (opt.threads < 1) opt.threads = int(std::clamp(std::thread::hardware_concurrency(), 1u, 32u));
        if (opt.shape.line <= 0 || opt.shape.layer <= 0 || opt.shape.filament <= 0) throw std::runtime_error("sizes must be positive");

        std::string trouble;
        std::thread reader([&]() { try { mesh.load(args.plain[0]); std::thread edges([&]() { mesh.checkEdges(); }); mesh.survey(); edges.join(); } catch (const std::exception &e) { trouble = e.what(); } });
        std::string trouble2;
        try { parse(tool, args.plain[1], opt.shape); } catch (const std::exception &e) { trouble2 = e.what(); }
        reader.join();
        if (!trouble.empty() || !trouble2.empty()) throw std::runtime_error(trouble.empty() ? trouble2 : trouble);
        lap("load");
        align();
        lap("align");

        double x0 = mesh.lo[0], y0 = mesh.lo[1], x1 = mesh.hi[0], y1 = mesh.hi[1], a0 = x0, b0 = y0, a1 = x1, b1 = y1;
        for (const Level &l : tool.all) for (const Seg &s : l.s) if (s.role != ADHESION) { a0 = std::min({a0, s.x0, s.x1}); a1 = std::max({a1, s.x0, s.x1}); b0 = std::min({b0, s.y0, s.y1}); b1 = std::max({b1, s.y0, s.y1}); }
        x0 = std::max(a0, x0 - 30) - 2; y0 = std::max(b0, y0 - 30) - 2; x1 = std::min(a1, x1 + 30) + 2; y1 = std::min(b1, y1 + 30) + 2;
        double area = (x1 - x0) * (y1 - y0);
        G.set(x0, y0, x1, y1, std::max(0.05, std::sqrt(area / 12e6)));
        classify();
        lap("classify");
        double lowest = 1e9;
        for (Level &l : tool.all) {
            Level m, p;
            m.z = p.z = l.z;
            for (const Seg &s : l.s) if (s.role == SUPPORT) p.s.push_back(s); else if (s.role != ADHESION) m.s.push_back(s);
            if (!m.s.empty() || !p.s.empty()) lowest = std::min(lowest, l.z);
            if (!p.s.empty()) tool.support.push_back(std::move(p));
            if (!m.s.empty()) tool.model.push_back(std::move(m));
        }
        heights(tool.model, opt.shape);
        heights(tool.support, opt.shape);
        double firstBottom = 0, partMass = 0, supportMass = 0;
        if (lowest < 1e8) {
            double tag = 0;
            for (const std::vector<Level> *t : {&tool.model, &tool.support}) if (!t->empty() && t->front().z == lowest) for (const Seg &s : t->front().s) if (s.h > 0) tag = std::max(tag, double(s.h));
            firstBottom = lowest - (tag > 0 ? tag : std::min(lowest, std::max(1.5 * opt.shape.layer, 0.36)));
        }
        widths(tool.model);
        widths(tool.support);
        for (const Level &l : tool.model) for (const Seg &s : l.s) partMass += double(s.area) * s.len();
        for (const Level &l : tool.support) for (const Seg &s : l.s) supportMass += double(s.area) * s.len();

        double typical = opt.shape.layer, last = 0;
        {
            std::map<int, int> hs;
            for (const Level &l : tool.model) hs[int(std::lround(l.h * 1000))]++;
            int best = 0;
            for (auto &[k, n] : hs) if (n > best) { best = n; typical = std::max(0.02, k / 1000.0); }
        }
        for (size_t i = 0; i < tool.model.size(); i++) {
            const Level &l = tool.model[i];
            while (l.z - l.h - last > typical * 0.75) { double h = std::min(typical, l.z - l.h - last); last += h; slabs.push_back({last, h, -1}); }
            slabs.push_back({l.z, l.h, int(i)});
            last = std::max(last, l.z);
        }
        while (mesh.hi[2] - last > typical * 0.55) { last += typical; slabs.push_back({last, typical, -1}); }
        lap("prepare");
        if (slabs.size() > 20000) throw std::runtime_error("too many layers");
        if (!tool.model.empty() || !tool.support.empty()) sweep<Worker>(opt.threads, int(slabs.size()), 6, [](Worker &w, int s) { w.slab(s); });
        lap("slabs");
        nodes.resize(tool.support.size());
        sweep<Worker>(opt.threads, int(tool.support.size()), 2, [](Worker &w, int j) { w.column(j); });
        double idle = 0;
        for (size_t j = nodes.size(); j-- > 0;) for (Node &n : nodes[j]) {
            if (n.carries) { for (auto [i, k] : n.under) if (size_t(k) < nodes[size_t(i)].size()) nodes[size_t(i)][size_t(k)].carries = true; }
            else { total.d.push_back(n.d); idle += n.area * n.h; }
        }
        if (opt.bedOnly) for (std::vector<Node> &row : nodes) for (Node &n : row) {
            for (auto [i, k] : n.under) if (size_t(k) < nodes[size_t(i)].size()) n.bed |= nodes[size_t(i)][size_t(k)].bed;
            if (!n.bed && n.model && n.under.empty()) { Defect e = n.d; e.kind = PERCH; total.d.push_back(e); }
        }
        lap("supports");

        std::vector<Cluster> all = cluster(total.d);
        bool weak = mesh.open > 0;
        double scale = weak ? 4 : 1, rim = std::max(1.0, total.contour), solidRatio = total.solid.at(0.5), wallRatio = total.beads.at(0.5);
        auto major = [&](const Cluster &c) {
            switch (c.kind) {
            case LAYER: return c.worst >= 0.5 * scale;
            case ISLAND: return (c.volume >= 0.15 * scale && c.thick >= 0.45) || c.volume >= 1.0 * scale;
            case SLIT: return c.size >= 1.5 && c.thick >= 0.35 && c.volume >= 0.3 * scale;
            case EDGE: return c.thick >= 0.33 && (c.worst >= 0.8 * scale || (c.worst >= 0.4 * scale && c.volume >= 0.8 * scale));
            case STRAY: return c.depth >= 0.5 && (c.worst >= 0.3 * scale || c.volume >= 0.5 * scale);
            case DOUBLE: case OVER: return c.peak >= 5 || c.excess >= std::max(10.0, 0.003 * partMass);
            case UNDER: return c.ratio * c.volume >= 2;
            case FLOAT: return c.worst >= 1.2 * scale;
            case DUST: return c.worst >= 12 * scale;
            case HANG: return c.worst >= 3 * scale;
            case FREE: return c.size >= 8 && c.thick >= 0.2;
            case LOOSE: return c.size >= 4 && c.thick >= 0.2;
            case AIR: return c.worst >= 3 || c.volume >= 1.5;
            case INSIDE: return c.worst >= 0.5 && c.volume >= 0.15;
            case TOUCH: return c.worst >= 4;
            case IDLE: return c.volume >= 4;
            case PERCH: return c.worst >= 2;
            case BARE: return c.area >= 6 && c.thick >= 1.2;
            default: return false;
            }
        };
        auto minor = [&](const Cluster &c) {
            switch (c.kind) {
            case LAYER: return c.worst >= 0.15;
            case ISLAND: return c.thick >= 0.4;
            case SLIT: return c.thick >= 0.3 && c.volume >= 0.1;
            case EDGE: return c.thick >= 0.33 && c.volume >= 0.15;
            case STRAY: return c.depth >= 0.35 && c.volume >= 0.05;
            case DOUBLE: case OVER: return c.excess >= 1;
            case UNDER: return c.ratio * c.volume >= 1;
            case FREE: case LOOSE: return c.size >= 3 && c.thick >= 0.1;
            case IDLE: return c.volume >= 1;
            case BARE: return c.area >= 3 && c.thick >= 1;
            case TOUCH: return c.worst >= 1.5;
            case FLOAT: return c.worst >= 0.8;
            case DUST: return c.volume >= 1;
            case AIR: return c.worst >= 0.5;
            default: return true;
            }
        };
        struct Text { const char *name, *category, *text; };
        static const Text text[KINDS] = {
            {"missing_layer", "geometry", "the STL has solid here and the layer has no plastic"},
            {"missing_island", "geometry", "a separate piece of the cross-section was not printed"},
            {"hollow_slit_wall", "geometry", "a thin wall of the STL was not printed"},
            {"missing_wall", "geometry", "the wall is open and leaves part of the cross-section unprinted"},
            {"stray_plastic", "geometry", "plastic was printed outside the STL"},
            {"double_extrusion", "volume", "the same line was printed twice on one layer"},
            {"overfill", "volume", "more plastic was printed than the layer has room for"},
            {"underfill", "volume", "a solid surface has too little plastic"},
            {"floating_extrusion", "air_grounding", "this piece has nothing under it"},
            {"floating_extrusion", "air_grounding", "loose lines inside the part have nothing under them"},
            {"floating_extrusion", "air_grounding", "this area hangs over plastic that is missing below"},
            {"free_bridge_end", "air_grounding", "bridge lines are anchored at one end only"},
            {"unanchored_bridge", "air_grounding", "bridge lines are not anchored at either end"},
            {"mid_air_support", "supports", "support starts with nothing under it"},
            {"welded_support", "supports", "support is printed inside the model"},
            {"welded_support", "supports", "support touches the model with no gap"},
            {"stray_exterior_support", "supports", "support holds nothing up"},
            {"support_on_model", "supports", "support stands on the model while build plate only is set"},
            {"bare_overhang", "supports", "an overhang was left without support"}};
        std::vector<Fault> faults;
        auto put = [&](const char *kind, const char *category, bool heavy, double n, double value, double limit, const char *unit, std::string why, double x = 0, double y = 0, double z = 0, double line = 0) {
            for (Fault &f : faults) if (f.kind == kind) {
                if (heavy == f.major) f.count += n;
                if (heavy && !f.major) { f.major = true; f.count = n; f.value = value; f.limit = limit; f.unit = unit; f.text = why; f.x = x; f.y = y; f.z = z; f.line = line; }
                return;
            }
            Fault f;
            f.kind = kind; f.category = category; f.major = heavy; f.count = n; f.value = value; f.limit = limit; f.unit = unit; f.text = std::move(why); f.x = x; f.y = y; f.z = z; f.line = line;
            faults.push_back(f);
        };
        bool half = solidRatio > 0 && solidRatio < 0.72 && wallRatio < 0.75;
        for (int pass = 0; pass < 2; pass++) for (const Cluster &c : all) {
            bool big = major(c);
            if (big != (pass == 0) || (!big && !minor(c))) continue;
            const Text &t = text[c.kind];
            const char *name = c.kind == ISLAND && c.volume < 1 ? "dropped_small_island" : c.kind == UNDER && half ? "half_flow" : c.kind == OVER && c.ratio > 1.75 && c.bead < 1.35 ? "double_extrusion" : t.name;
            bool ends = c.kind == FREE || c.kind == LOOSE;
            put(name, t.category, big, 1, ends ? c.size : c.volume, 0, ends ? "lines" : "mm3", std::string(t.text) + brief(", %.4g mm2 at worst over %.0f layers", c.worst, c.layers), c.x - shiftX, c.y - shiftY, c.z, c.line);
        }
        if (tool.model.empty()) put("missing_layer", "geometry", true, double(slabs.size()), 0, 0, "mm3", "no plastic belongs to the part");
        double p95 = total.edge.at(0.95), median = total.off.at(0.5), iou = total.iouBottom > 0 ? total.iouTop / total.iouBottom : 0;
        if (total.contour > 10 && (p95 > 0.2 || std::fabs(median) > 0.08)) put("dimensional_error", "geometry", p95 > 0.35 || std::fabs(median) > 0.15, 1, p95, 0.2, "mm", brief("the outline is off by %.3f mm at the 95th percentile and %+.3f mm in the middle", p95, median), total.farAt[0] - shiftX, total.farAt[1] - shiftY, total.farAt[2]);
        bool told = false;
        for (const Fault &f : faults) told |= f.major && f.category == "geometry" && f.kind != "stray_plastic" && f.kind != "dimensional_error";
        if (!told && total.bare > std::max(8.0, 0.02 * rim)) put("missing_wall", "geometry", true, 1, total.bare, 0.02 * rim, "mm", brief("%.0f mm of outline has no plastic within 0.45 mm", total.bare), total.farAt[0] - shiftX, total.farAt[1] - shiftY, total.farAt[2]);
        bool thinWalls = wallRatio > 0 && wallRatio < 0.68 && median > 0.03;
        if (thinWalls || (total.starved > 40 && total.starved > 0.1 * rim)) put("half_flow", "volume", true, 1, wallRatio, 0.68, "ratio", brief("wall lines hold %.0f %% of the nominal plastic and %.0f mm of outline is starved", 100 * wallRatio, total.starved));
        else if (total.starved > 15 && total.starved > 0.02 * rim) put("underfill", "volume", false, 1, total.starved, 0.02 * rim, "mm", brief("%.0f mm of outline is printed with starved lines", total.starved));
        double low = 0.75 * total.low, high = 1.08 * total.high, expected = std::clamp(partMass, low, std::max(low, high)), ratio = expected > 0 ? partMass / expected : 0;
        int layersTotal = std::max<int>(1, int(tool.model.size()));
        bool off = ratio < 0.97 || ratio > 1.02;
        if (off || total.heavy > std::max(2, layersTotal / 20) || total.light > std::max(2, layersTotal / 20)) put("volume_balance", "volume", ratio < 0.8 || ratio > 1.1, 1, partMass, partMass > high ? high : low, "mm3", brief("%.4g mm3 of plastic for a part that can hold %.4g to %.4g mm3", partMass, low, high));
        if (firstBottom > 0.08) put("first_layer_in_air", "air_grounding", firstBottom > 0.15, 1, firstBottom, 0.08, "mm", brief("the first plastic starts %.2f mm above the bed", firstBottom), 0, 0, lowest);

        Json j;
        j.open("", '{');
        j.flag("ok", true);
        j.open("metrics", '{');
        j.put("layer_count", double(tool.model.size()));
        j.put("support_layer_count", double(tool.support.size()));
        j.put("height_mm", tool.model.empty() ? 0 : tool.model.back().z);
        j.put("stl_height_mm", mesh.hi[2]);
        j.put("stl_volume_mm3", std::fabs(mesh.volume));
        j.put("stl_triangles", double(mesh.t.size()));
        j.put("stl_open_edges", double(mesh.open));
        j.put("offset_x_mm", -shiftX);
        j.put("offset_y_mm", -shiftY);
        j.put("clipped_bottom_mm", sunk);
        j.put("dim_error_mm", p95);
        j.put("dim_error_median_mm", median);
        j.put("dim_error_max_mm", total.far);
        j.put("layer_iou", iou);
        j.put("layer_iou_worst", total.iouWorst);
        j.put("layer_iou_worst_z", total.iouWorstZ);
        j.put("outline_mm", total.contour);
        j.put("bare_outline_mm", total.bare);
        j.put("part_mm3", partMass);
        j.put("support_mm3", supportMass);
        j.put("expected_low_mm3", low);
        j.put("expected_high_mm3", high);
        j.put("volume_ratio", ratio);
        j.put("fill_ratio", mesh.volume != 0 ? partMass / std::fabs(mesh.volume) : 0);
        j.put("solid_density", solidRatio);
        j.put("wall_flow_ratio", wallRatio);
        j.put("starved_outline_mm", total.starved);
        j.put("first_layer_bottom_mm", firstBottom);
        j.put("bridge_spans", total.spans);
        j.put("loose_bridge_ends", total.looseEnds);
        j.put("model_cantilever_ends", total.cantilever);
        j.put("model_unsupported_islands_mm2", total.demanded);
        j.put("overhang_mm2", total.needed);
        j.put("overhang_held_mm2", total.held);
        j.put("idle_support_mm3", idle);
        j.flag("tagged", tool.tagged);
        j.flag("supports_present", !tool.support.empty());
        j.put("grid_mm", G.px);
        j.shut('}');
        emit(j, faults);
        j.put("wall_ms", std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - t0).count());
        j.shut('}');
        if (opt.json) std::printf("%s\n", j.s.c_str());
        else {
            std::printf("%zu layers, IoU %.4f, outline error %.3f mm, %zu faults\n", tool.model.size(), iou, p95, faults.size());
            for (const Fault &f : faults) std::printf("%s %s x%.0f: %s (X%.2f Y%.2f Z%.2f)\n", f.major ? "major" : "minor", f.kind.c_str(), f.count, f.text.c_str(), f.x, f.y, f.z);
        }
        lap("judge");
        return 0;
    } catch (const std::exception &e) {
        Json j;
        j.open("", '{');
        j.flag("ok", false);
        j.put("error", e.what());
        j.shut('}');
        std::printf("%s\n", j.s.c_str());
        return 2;
    }
}
