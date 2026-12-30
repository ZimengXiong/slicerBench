#pragma once
#include "core.hpp"

enum Role : uint8_t { UNKNOWN, WALL, FILL, SKIN, BRIDGE, IRONING, SUPPORT, ADHESION, TOWER, CUSTOM, ROLES };

inline Role roleOf(std::string_view s) {
    std::string t(s);
    for (char &c : t) c = lower(c);
    auto has = [&](const char *k) { return t.find(k) != std::string::npos; };
    if (has("support") || has("raft")) return SUPPORT;
    if (has("skirt") || has("draft") || has("brim")) return ADHESION;
    if (has("tower") || has("wipe") || has("prime")) return TOWER;
    if (has("custom")) return CUSTOM;
    if (has("ironing")) return IRONING;
    if (has("overhang")) return WALL;
    if (has("bridge")) return BRIDGE;
    if (has("wall") || has("perim") || has("shell") || has("gap") || has("outer") || has("inner")) return WALL;
    if (has("top") || has("bottom") || has("solid") || has("skin")) return SKIN;
    if (has("fill")) return FILL;
    return UNKNOWN;
}

struct Seg {
    double x0, y0, x1, y1;
    float area, w, h, told;
    uint32_t line;
    int path;
    uint8_t role;
    bool start, thread;
    double len() const { return norm(x1 - x0, y1 - y0); }
};

struct Level {
    double z = 0, h = 0;
    std::vector<Seg> s;
};

struct Toolpath {
    std::vector<Level> all, model, support;
    double mass = 0, sloped = 0, length = 0;
    size_t moves = 0;
    bool tagged = false, hasSupport = false;
};

struct Shape {
    double line = 0.45, layer = 0.2, filament = 1.75;
};

inline void parse(Toolpath &t, const std::string &path, const Shape &shape) {
    std::vector<char> data = slurp(path);
    std::map<long, int> at;
    long last = -1;
    int spot = -1;
    auto level = [&](double z) -> Level & {
        long k = std::lround(z * 1000);
        if (k != last) {
            auto [it, fresh] = at.try_emplace(k, int(t.all.size()));
            if (fresh) { t.all.emplace_back(); t.all.back().z = double(k) / 1000; }
            last = k;
            spot = it->second;
        }
        return t.all[size_t(spot)];
    };
    double x = 0, y = 0, z = 0, e = 0, declH = 0, declW = 0, unit = 1, flow = 1, cross = shape.filament * shape.filament * PI / 4, knownLen = 0;
    bool rel = false, erel = false, said = false, joined = false, bad = false;
    int pathId = 0;
    Role role = UNKNOWN, lastRole = UNKNOWN;
    lines(data, [&](const char *c, const char *q, uint32_t ln, bool) {
        if (c >= q) return;
        if (*c == ';') {
            while (c < q && (*c == ';' || blank(*c))) c++;
            std::string_view s(c, size_t(q - c));
            if (starts(s, "TYPE:")) role = roleOf(s.substr(5));
            else if (starts(s, "FEATURE:") || starts(s, "FEATURE ")) role = roleOf(s.substr(8));
            else if (starts(s, "HEIGHT:")) declH = loose(s.substr(7));
            else if (starts(s, "WIDTH:")) declW = loose(s.substr(6));
            else if (starts(s, "LAYER_HEIGHT:")) declH = loose(s.substr(13));
            else if (starts(s, "LINE_WIDTH:")) declW = loose(s.substr(11));
            return;
        }
        if (upper(*c) == 'N' && q - c > 1 && digit(c[1])) { while (c < q && !blank(*c)) c++; while (c < q && blank(*c)) c++; }
        if (c >= q) return;
        char k = upper(*c++);
        if ((k != 'G' && k != 'M') || c >= q || !digit(*c)) return;
        int code = 0;
        while (c < q && digit(*c) && code < 100000) code = code * 10 + (*c++ - '0');
        if (c < q && *c == '.') return;
        if (k == 'M') {
            if (code == 82) { erel = false; said = true; }
            else if (code == 83) { erel = true; said = true; }
            else if (code == 221) while (c < q && *c != ';') if (upper(*c++) == 'S') { bad = false; double v = number(c, q, bad); if (!bad && v > 0) flow = v / 100; }
            return;
        }
        if (code == 90) { rel = false; if (!said) erel = false; return; }
        if (code == 91) { rel = true; if (!said) erel = true; return; }
        if (code == 20 || code == 21) { unit = code == 20 ? 25.4 : 1; return; }
        if (code > 3 && code != 92) return;
        double nx = x, ny = y, nz = z, ne = e, I = 0, J = 0, R = 0;
        bool hasE = false;
        bad = false;
        while (c < q && *c != ';' && *c != '(' && *c != '*') {
            char w = upper(*c++);
            if (w < 'A' || w > 'Z') continue;
            double v = number(c, q, bad) * unit;
            if (bad) return;
            bool r = rel && code != 92;
            if (w == 'X') nx = v + (r ? x : 0);
            else if (w == 'Y') ny = v + (r ? y : 0);
            else if (w == 'Z') nz = v + (r ? z : 0);
            else if (w == 'E') { ne = v + (erel && code != 92 ? e : 0); hasE = true; }
            else if (w == 'I') I = v;
            else if (w == 'J') J = v;
            else if (w == 'R') R = v;
        }
        if (std::fabs(nx) > 1e5 || std::fabs(ny) > 1e5 || std::fabs(nz) > 1e5) return;
        if (code == 92) { x = nx; y = ny; z = nz; e = ne; return; }
        double de = hasE ? (ne - e) * flow : 0, L = norm(nx - x, ny - y), r = 0, a0 = 0, da = 0;
        if (code >= 2 && R != 0 && L > 1e-9) {
            double hh = std::sqrt(std::max(0.0, R * R - L * L / 4)) * ((code == 2) == (R > 0) ? 1 : -1);
            I = (nx - x) / 2 + hh * (ny - y) / L;
            J = (ny - y) / 2 - hh * (nx - x) / L;
        }
        bool arc = code >= 2 && (I != 0 || J != 0);
        if (arc) {
            r = norm(I, J);
            a0 = std::atan2(-J, -I);
            da = std::atan2(ny - y - J, nx - x - I) - a0;
            if (code == 2 && da >= -1e-9) da -= 2 * PI;
            if (code == 3 && da <= 1e-9) da += 2 * PI;
            L = r * std::fabs(da);
        }
        if (de > 0 && L > 1e-6) {
            double A = de * cross / L;
            t.moves++;
            if (role != CUSTOM && role != TOWER && nz > 0) {
                bool first = !joined || lastRole != role;
                if (first) pathId++;
                if (std::fabs(nz - z) > 1e-6) t.sloped += L;
                t.length += L;
                t.mass += de * cross;
                if (role != UNKNOWN) knownLen += L;
                Level &lv = level(std::max(z, nz));
                bool thread = declH > 1.3 * shape.layer ? (role == BRIDGE || role == WALL) && declW < 1.12 * declH : role == BRIDGE && declH > 0 && std::fabs(declW - declH) < 1e-3;
                double told = declW > 0 && declH > 0 && L > 0.2 ? thread ? PI / 4 * declW * declW : declH * (declW - declH * (1 - PI / 4)) : 0;
                float ratio = told > 0 ? float(A / told) : 0.f;
                auto put = [&](double ax, double ay, double bx, double by, bool f) { lv.s.push_back({ax, ay, bx, by, float(A), 0, float(declH), ratio, ln, pathId, uint8_t(role), f, thread}); };
                if (arc) {
                    int n = std::clamp(int(std::ceil(std::fabs(da) / (2 * std::acos(std::max(0.5, 1 - 0.005 / std::max(r, 0.01)))))), 1, 2000);
                    double ox = x, oy = y;
                    for (int i = 1; i <= n; i++) {
                        double u = a0 + da * i / n, qx = i == n ? nx : x + I + r * std::cos(u), qy = i == n ? ny : y + J + r * std::sin(u);
                        put(ox, oy, qx, qy, first && i == 1);
                        ox = qx;
                        oy = qy;
                    }
                } else put(x, y, nx, ny, first);
                joined = true;
                lastRole = role;
            }
        } else if (L > 1e-6 || std::fabs(nz - z) > 1e-6 || de < 0) joined = false;
        x = nx;
        y = ny;
        z = nz;
        e = ne;
    });
    t.tagged = knownLen > 0.5 * t.length;
    std::sort(t.all.begin(), t.all.end(), [](const Level &a, const Level &b) { return a.z < b.z; });
    if (t.sloped > 0.002 * t.length) {
        std::vector<double> len(t.all.size(), 0);
        double most = 0;
        for (size_t i = 0; i < t.all.size(); i++) { for (const Seg &s : t.all[i].s) len[i] += s.len(); most = std::max(most, len[i]); }
        double mean = t.length / std::max(1.0, t.all.back().z / shape.layer);
        std::vector<Level> kept;
        std::vector<size_t> loosely;
        for (size_t i = 0; i < t.all.size(); i++) if (len[i] > 0.15 * std::min(mean, most)) kept.push_back(std::move(t.all[i])); else loosely.push_back(i);
        for (size_t i : loosely) {
            Level &l = t.all[i];
            auto it = std::lower_bound(kept.begin(), kept.end(), l.z - 0.002, [](const Level &a, double v) { return a.z < v; });
            if (it == kept.end() || it->z - l.z > 1.05 * shape.layer) {
                double z1 = std::ceil(l.z / shape.layer - 1e-6) * shape.layer;
                it = std::lower_bound(kept.begin(), kept.end(), z1 - 1e-6, [](const Level &a, double v) { return a.z < v; });
                if (it == kept.end() || std::fabs(it->z - z1) > 1e-6) { it = kept.insert(it, Level{}); it->z = z1; }
            }
            it->s.insert(it->s.end(), l.s.begin(), l.s.end());
        }
        t.all = std::move(kept);
    }
}

inline void heights(std::vector<Level> &levels, const Shape &shape) {
    std::map<int, int> steps;
    double prev = 0, usual = 0;
    int most = 0, all = 0;
    for (const Level &l : levels) { if (prev > 0) { steps[int(std::lround((l.z - prev) * 100))]++; all++; } prev = l.z; }
    for (auto &[k, n] : steps) if (n > most) { most = n; usual = k / 100.0; }
    if (most < 0.7 * all) usual = 0;
    prev = 0;
    for (Level &l : levels) {
        std::map<int, double> hs;
        for (const Seg &s : l.s) if (s.h > 0 && s.role != BRIDGE && s.role != IRONING) hs[int(std::lround(s.h * 1000))] += s.len();
        double best = 0;
        for (auto &[k, v] : hs) if (v > best) { best = v; l.h = k / 1000.0; }
        if (best <= 0) {
            double step = l.z - prev;
            l.h = usual > 0 && prev > 0 && step > 1.6 * usual ? usual : step > 0.005 && step < 2.2 * shape.layer ? step : shape.layer;
        }
        prev = l.z;
    }
}

inline void widths(std::vector<Level> &levels) {
    for (Level &l : levels) {
        std::vector<double> even(l.s.size());
        for (size_t i = 0; i < l.s.size(); i++) {
            double len = l.s[i].len(), vol = len * double(l.s[i].area);
            auto take = [&](size_t k) { double d = l.s[k].len(); len += d; vol += d * double(l.s[k].area); };
            for (size_t p = i, q = i; len < 0.6;) {
                bool back = !l.s[p].start && p > 0, on = q + 1 < l.s.size() && !l.s[q + 1].start;
                if (back) take(--p);
                if (on) take(++q);
                if (!back && !on) break;
            }
            even[i] = len > 0 ? vol / len : double(l.s[i].area);
        }
        for (size_t i = 0; i < l.s.size(); i++) {
            Seg &s = l.s[i];
            double A = even[i], h = s.h > 0 && (s.role == SUPPORT || s.role == FILL) ? double(s.h) : l.h;
            s.w = float(s.thread || A < PI / 4 * h * h ? std::sqrt(4 * A / PI) : A / h + h * (1 - PI / 4));
            s.h = float(h);
        }
        size_t put = 0;
        for (size_t i = 0; i < l.s.size();) {
            size_t j = i;
            double len = 0, vol = 0, cx = 0, cy = 0;
            do {
                const Seg &s = l.s[j++];
                double d = s.len(), v = d * s.area;
                len += d;
                vol += v;
                cx += v * (s.x0 + s.x1) / 2;
                cy += v * (s.y0 + s.y1) / 2;
            } while (j < l.s.size() && !l.s[j].start && len < 2);
            if (len < 1.3 * l.s[i].w && (j == l.s.size() || l.s[j].start) && vol > 0) {
                Seg s = l.s[i];
                double e = std::min(1e-3, len / 4);
                s.x0 = cx / vol - e;
                s.x1 = cx / vol + e;
                s.y0 = s.y1 = cy / vol;
                s.area = float(vol / (2 * e));
                s.w = float(2 * std::sqrt(vol / (PI * std::max(0.05f, s.h))));
                l.s[put++] = s;
            } else {
                while (j < l.s.size() && !l.s[j].start) j++;
                while (i < j) l.s[put++] = l.s[i++];
            }
            i = j;
        }
        l.s.resize(put);
    }
}
