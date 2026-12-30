#include "core.hpp"
#include <chrono>

struct Event {
    double count = 0, worst = 0, x = 0, y = 0, z = 0;
    uint32_t line = 0;
    void add(double v, double a, double b, double c, uint32_t n) {
        if (count == 0) { x = a; y = b; z = c; line = n; }
        count++;
        if (std::fabs(v) > std::fabs(worst)) worst = v;
    }
};

struct Relief {
    int w, h;
    double x0, y0;
    std::vector<float> z;
    Relief(double a, double b, double c, double d) : w(std::max(1, int(c - a) + 1)), h(std::max(1, int(d - b) + 1)), x0(a), y0(b), z(size_t(w) * size_t(h), -1e9f) {}
    float *at(double x, double y) {
        double i = std::floor(x - x0), j = std::floor(y - y0);
        return i < 0 || j < 0 || i >= w || j >= h ? nullptr : &z[size_t(j) * size_t(w) + size_t(i)];
    }
};

static std::string brief(const char *f, double a = 0, double b = 0, double c = 0) {
    char t[256];
    std::snprintf(t, sizeof t, f, a, b, c);
    return t;
}

int main(int argc, char **argv) {
    auto t0 = std::chrono::steady_clock::now();
    try {
        Args args(argc, argv, {"--json", "--centered"});
        if (args.plain.size() != 1) throw std::runtime_error("usage: oracle_vm <gcode> [--bed 350x350x350] [--nozzle-max 300] [--bed-max 130] [--filament 1.75] [--centered] [--json]");
        double bed[3] = {350, 350, 350};
        if (args.has("--bed")) {
            const std::string &s = args.named["--bed"];
            size_t p = 0;
            for (int i = 0; i < 3; i++) {
                size_t q = s.find_first_of("xX,", p);
                std::string part = s.substr(p, q == std::string::npos ? q : q - p);
                char *end = nullptr;
                bed[i] = std::strtod(part.c_str(), &end);
                if (end == part.c_str() || *end || !(bed[i] > 0) || bed[i] > 5000 || (i < 2 && q == std::string::npos)) throw std::runtime_error("--bed needs XxYxZ");
                p = q + 1;
            }
        }
        double nozzleMax = args.num("--nozzle-max", 300), bedMax = args.num("--bed-max", 130), filament = args.num("--filament", 1.75), cross = filament * filament * PI / 4;
        std::vector<char> data = slurp(args.plain[0]);

        Event number_, feed, noFeed, wrongFeed, off[2], offTravel[2], tall, plunge, dip, spike, blob, dry, damp, pull, yank, cold, hot, bedHot, junk, half;
        Relief top(-bed[0] / 2 - 20, -bed[1] / 2 - 20, bed[0] + 20, bed[1] + 20);
        double x = 0, y = 0, z = 0, e = 0, F = -1, unit = 1, speed = 1, flow = 1, debt = 0, net = 0, used = 0, mean = 0, wet = 0, travel = 0, printed = 0, maxFlow = 0, target = -1, bedTarget = -1, pendingPull = 0, topZ = 0;
        double box[4] = {1e9, 1e9, -1e9, -1e9};
        uint32_t pendingLine = 0, count = 0, badLines = 0;
        size_t extrusions = 0, travels = 0, retracts = 0, known = 0;
        int tool = 0;
        bool rel = false, erel = false, said = false, custom = false, printing = false, pulled = false, centered = args.has("--centered"), knownX = false, knownY = false, knownZ = false;

        lines(data, [&](const char *c, const char *q, uint32_t ln, bool) {
            count = ln;
            if (c >= q) return;
            if (*c == ';') {
                while (c < q && (*c == ';' || blank(*c))) c++;
                std::string_view s(c, size_t(q - c));
                if (starts(s, "TYPE:") || starts(s, "FEATURE:")) {
                    std::string t(s.substr(s.find(':') + 1));
                    for (char &k : t) k = lower(k);
                    custom = t.find("custom") != std::string::npos || t.find("tower") != std::string::npos || t.find("prime") != std::string::npos || t.find("wipe") != std::string::npos;
                } else if (starts(s, "bed_shape =") || starts(s, "printable_area =") || starts(s, "bed_shape=") || starts(s, "printable_area=")) {
                    size_t at = s.find('=') + 1;
                    if (loose(s.substr(at)) < -1) centered = true;
                }
                return;
            }
            const char *stop = c;
            bool raw = false;
            for (; stop < q && *stop != ';'; stop++) raw |= static_cast<unsigned char>(*stop) < 32 ? *stop != '\t' : static_cast<unsigned char>(*stop) > 126;
            char k = upper(*c);
            if (raw || digit(k) || k == '-' || k == '.' || k == '+' || k == '=' || k == ',') { junk.add(1, x, y, z, ln); badLines++; return; }
            if (k == 'N' && c + 1 < stop && digit(c[1])) {
                while (c < stop && !blank(*c)) c++;
                while (c < stop && blank(*c)) c++;
                if (c >= stop) return;
                k = upper(*c);
            }
            if (k == 'T' && c + 1 < stop && digit(c[1])) { tool = std::atoi(std::string(c + 1, stop).c_str()); debt = pendingPull = 0; return; }
            if (k != 'G' && k != 'M') return;
            c++;
            if (c >= stop || !digit(*c)) {
                if (c >= stop || blank(*c)) { junk.add(1, x, y, z, ln); badLines++; }
                return;
            }
            int code = 0;
            while (c < stop && digit(*c) && code < 100000) code = code * 10 + (*c++ - '0');
            if (c < stop && *c == '.') return;
            bool motion = k == 'G' && (code <= 3 || code == 92), heat = k == 'M' && (code == 104 || code == 109 || code == 140 || code == 190), rate = k == 'M' && (code == 220 || code == 221);
            if (k == 'M' && (code == 82 || code == 83)) { erel = code == 83; said = true; return; }
            if (k == 'G') {
                if (code == 90 || code == 91) { rel = code == 91; if (!said) erel = rel; return; }
                if (code == 20 || code == 21) { unit = code == 20 ? 25.4 : 1; return; }
                if (code == 10 || code == 11) { pulled = code == 10; return; }
                if (code == 28) {
                    bool X = false, Y = false, Z = false;
                    for (; c < stop; c++) { X |= upper(*c) == 'X'; Y |= upper(*c) == 'Y'; Z |= upper(*c) == 'Z'; }
                    bool all = !X && !Y && !Z;
                    if (X || all) knownX = false;
                    if (Y || all) knownY = false;
                    if (Z || all) { z = 0; knownZ = false; }
                    return;
                }
            }
            if (!motion && !heat && !rate) return;
            double v[26] = {};
            bool has[26] = {};
            while (c < stop && *c != '(' && *c != '*') {
                char w = upper(*c++);
                if (blank(w)) continue;
                if (w < 'A' || w > 'Z') { number_.add(1, x, y, z, ln); badLines++; return; }
                if (c >= stop || blank(*c)) {
                    if (heat || rate) continue;
                    half.add(1, x, y, z, ln);
                    badLines++;
                    return;
                }
                bool bad = false;
                double d = number(c, stop, bad);
                if (bad) { number_.add(1, x, y, z, ln); badLines++; return; }
                v[w - 'A'] = d;
                has[w - 'A'] = true;
            }
            auto on = [&](char w) { return has[w - 'A']; };
            auto val = [&](char w) { return v[w - 'A']; };
            if (heat) {
                if (!on('S') && !on('R')) return;
                double t = on('S') ? val('S') : val('R');
                if (code == 104 || code == 109) {
                    if (t > nozzleMax || t < 0) hot.add(t, x, y, z, ln);
                    if (!on('T') || int(val('T')) == tool) target = t;
                } else {
                    if (t > bedMax || t < 0) bedHot.add(t, x, y, z, ln);
                    bedTarget = t;
                }
                return;
            }
            if (rate) { if (on('S') && val('S') > 0) (code == 220 ? speed : flow) = val('S') / 100; return; }
            bool r = rel && code != 92;
            double nx = on('X') ? val('X') * unit + (r ? x : 0) : x, ny = on('Y') ? val('Y') * unit + (r ? y : 0) : y, nz = on('Z') ? val('Z') * unit + (r ? z : 0) : z;
            double ne = on('E') ? val('E') * unit + (erel && code != 92 ? e : 0) : e;
            if (code == 92) {
                if (!on('X') && !on('Y') && !on('Z') && !on('E')) ne = 0;
                x = nx; y = ny; z = nz; e = ne;
                return;
            }
            if (std::max({std::fabs(nx), std::fabs(ny), std::fabs(nz)}) > 10000 || ne - e > 10000) { number_.add(std::max({std::fabs(nx), std::fabs(ny), std::fabs(nz)}), x, y, z, ln); return; }
            if (on('F')) { F = val('F') * unit; if (F < 0) wrongFeed.add(F, x, y, z, ln); }
            bool wasX = knownX, wasY = knownY, wasZ = knownZ;
            knownX |= on('X');
            knownY |= on('Y');
            knownZ |= on('Z');
            double de = (on('E') ? ne - e : 0) * flow, dx = nx - x, dy = ny - y, dz = nz - z, L = norm(dx, dy), I = val('I') * unit, J = val('J') * unit, rad = 0, a0 = 0, da = 0;
            if (code >= 2 && on('R') && val('R') != 0 && L > 1e-9) {
                double R = val('R') * unit, hh = std::sqrt(std::max(0.0, R * R - L * L / 4)) * ((code == 2) == (R > 0) ? 1 : -1);
                I = dx / 2 + hh * dy / L;
                J = dy / 2 - hh * dx / L;
            }
            bool arc = code >= 2 && (I != 0 || J != 0);
            if (arc) {
                rad = norm(I, J);
                a0 = std::atan2(-J, -I);
                da = std::atan2(ny - y - J, nx - x - I) - a0;
                if (code == 2 && da >= -1e-9) da -= 2 * PI;
                if (code == 3 && da <= 1e-9) da += 2 * PI;
                L = rad * std::fabs(da);
            }
            bool moves = L > 1e-7 || std::fabs(dz) > 1e-7, lays = de > 0 && L > 1e-6;
            if (F == 0 && (moves || de != 0)) feed.add(1, nx, ny, nz, ln);
            else if (F < -0.5 && !on('F') && lays) noFeed.add(1, nx, ny, nz, ln);
            if (lays) {
                extrusions++;
                double A = de * cross / L, mm3 = de * cross, rateNow = A * std::max(0.0, F) / 60 * speed;
                printed += L;
                wet += mm3;
                if (L > 0.3) maxFlow = std::max(maxFlow, rateNow);
                if (!custom) {
                    if (pendingPull > 0) { pull.add(pendingPull, x, y, z, pendingLine); pendingPull = 0; }
                    if (printing && !pulled) { if (debt > 0.5) dry.add(debt, x, y, z, ln); else if (debt > 0.15) damp.add(debt, x, y, z, ln); }
                    double limit = std::max(0.6, 5 * (known > 50 ? mean : 0.12));
                    if (A > limit && mm3 > 0.4) spike.add(A, nx, ny, nz, ln);
                    else if (L > 0.3 && A < limit) { known++; mean += (A - mean) / double(std::min<size_t>(known, 5000)); }
                    if (L > 0.3) printing = true;
                    topZ = std::max(topZ, nz);
                }
                debt = 0;
                pendingPull = 0;
            } else {
                if (de < -150) yank.add(-de, x, y, z, ln);
                if (de < 0) { if (debt < 0.01 && printing) retracts++; debt -= de; if (printing && !custom && debt > 15 && debt > pendingPull) { pendingPull = debt; pendingLine = ln; } }
                else if (de > 0) {
                    double over = de - debt;
                    debt = std::max(0.0, -over);
                    if (over > 3 && printing && !custom) blob.add(over, x, y, z, ln);
                }
                if (moves) { travels++; travel += L; }
            }
            net += de;
            used = std::max(used, net);
            int n = std::clamp(int(std::ceil(L)), 1, 4000);
            double deep = 0, long_ = 0;
            for (int i = 0; i <= n && moves; i++) {
                double t = double(i) / n, X = x + dx * t, Y = y + dy * t, Z = z + dz * t;
                if (arc) { X = x + I + rad * std::cos(a0 + da * t); Y = y + J + rad * std::sin(a0 + da * t); }
                if (lays && !custom) { box[0] = std::min(box[0], X); box[1] = std::min(box[1], Y); box[2] = std::max(box[2], X); box[3] = std::max(box[3], Y); }
                if (i == 0 && (!wasX || !wasY)) continue;
                if (!knownX || !knownY) break;
                if (i) for (int o = 0; o < 2; o++) {
                    double lx = o ? -bed[0] / 2 : 0, ly = o ? -bed[1] / 2 : 0, out = std::max({lx - X, X - lx - bed[0], ly - Y, Y - ly - bed[1]});
                    if (out > 0.011) { (lays && !custom ? off : offTravel)[o].add(out, X, Y, Z, ln); if (lays && !custom && L < 1e4) break; }
                }
                if (!knownZ || (i == 0 && !wasZ)) continue;
                float *cell = top.at(X, Y);
                if (!cell) continue;
                double depth = double(*cell) - Z;
                if (depth > 0.5) { deep = std::max(deep, depth); long_ += L / n + (i ? 0 : 0.01); }
            }
            if (deep > 0 && !custom && printing) (deep > 0.75 || long_ > 2 ? plunge : dip).add(deep, nx, ny, nz, ln);
            if (lays) {
                if (nz > bed[2] + 0.001 || nz < -0.5) tall.add(nz, nx, ny, nz, ln);
                if (target >= 0 && target < 150 && !custom) cold.add(target, x, y, z, ln);
                for (int i = 0; i <= n; i++) {
                    double t = double(i) / n, X = x + dx * t, Y = y + dy * t;
                    if (arc) { X = x + I + rad * std::cos(a0 + da * t); Y = y + J + rad * std::sin(a0 + da * t); }
                    if (float *cell = top.at(X, Y)) *cell = std::max(*cell, float(std::max(z, nz)));
                }
            }
            x = nx; y = ny; z = nz; e = ne;
        });

        std::vector<Fault> faults;
        auto put = [&](const char *kind, bool major, const Event &v, double limit, const char *unit, std::string text) {
            if (v.count < 1) return;
            for (Fault &f : faults) if (f.kind == kind) { f.count += v.count; f.major |= major; f.text += "; " + text; return; }
            Fault f;
            f.kind = kind; f.category = "firmware_motion"; f.major = major; f.count = v.count; f.x = v.x; f.y = v.y; f.z = v.z; f.line = v.line; f.value = v.worst; f.limit = limit; f.unit = unit; f.text = std::move(text);
            faults.push_back(f);
        };
        put("bad_number", true, number_, 0, "", number_.worst > 10000 ? brief("coordinate %.4g is out of any printer's range", number_.worst) : "a coordinate or parameter is not a number");
        put("zero_feedrate", true, feed, 0, "mm/min", "moves run at F0, the printer stops there");
        put("zero_feedrate", true, wrongFeed, 0, "mm/min", "feedrate is negative");
        put("zero_feedrate", true, noFeed, 0, "mm/min", "extrusion starts before any feedrate is set");
        const Event &o = off[centered], &ot = offTravel[centered];
        bool looksCentered = !centered && off[0].count > 0 && off[1].count == 0 && box[0] < -1;
        put("off_bed", true, o, 0, "mm", brief("prints up to %.2f mm outside the %.0f x %.0f bed", o.worst, bed[0], bed[1]) + (looksCentered ? ", coordinates look centred on 0,0 but the file does not say so" : ""));
        put("off_bed", true, tall, bed[2], "mm", brief("prints at Z %.2f, the bed allows -0.5 to %.0f", tall.worst, bed[2]));
        put("off_bed", ot.worst > 25, ot, 0, "mm", brief("travels up to %.2f mm outside the bed", ot.worst));
        put("z_order", true, plunge, 0.5, "mm", brief("the nozzle moves %.2f mm deep through printed plastic", plunge.worst));
        put("z_order", false, dip, 0.5, "mm", brief("the nozzle dips %.2f mm into printed plastic", dip.worst));
        put("e_spike", true, spike, std::max(0.6, 5 * mean), "mm2", brief("one line holds %.2f mm2 of plastic, the file normally uses %.3f", spike.worst, mean));
        put("e_spike", true, blob, 3, "mm", brief("%.2f mm of filament is pushed out in one spot", blob.worst));
        put("retraction_error", true, pull, 15, "mm", brief("%.1f mm of filament is pulled back in the middle of the print", pull.worst));
        put("retraction_error", true, yank, 150, "mm", brief("%.0f mm of filament is pulled back in one move", yank.worst));
        put("retraction_error", true, dry, 0.5, "mm", brief("lines start with %.2f mm still pulled back", dry.worst));
        put("retraction_error", damp.count > 20, damp, 0.15, "mm", brief("lines start with %.2f mm still pulled back", damp.worst));
        put("temp_error", true, cold, 150, "C", brief("prints with the nozzle set to %.0f C", target >= 0 && target < 150 ? target : cold.worst));
        put("temp_error", true, hot, nozzleMax, "C", brief("nozzle target %.0f C, the limit is %.0f", hot.worst, nozzleMax));
        put("temp_error", true, bedHot, bedMax, "C", brief("bed target %.0f C, the limit is %.0f", bedHot.worst, bedMax));
        put("syntax_error", true, junk, 0, "", "lines that are not G-code");
        put("syntax_error", true, half, 0, "", "a move has a letter without a number");
        if (!extrusions) { Event none; none.add(0, 0, 0, 0, count); put("syntax_error", true, none, 1, "", "the file never extrudes"); }

        Json j;
        j.open("", '{');
        j.flag("ok", true);
        j.open("metrics", '{');
        j.put("gcode_lines", double(count));
        j.put("gcode_bytes", double(data.size()));
        j.put("extrusion_moves", double(extrusions));
        j.put("travel_moves", double(travels));
        j.put("filament_mm", used);
        j.put("extruded_mm3", used * cross);
        j.put("laid_mm3", wet);
        j.put("print_mm", printed);
        j.put("travel_mm", travel);
        j.put("retractions", double(retracts));
        j.put("top_z_mm", topZ);
        j.put("min_x", extrusions ? box[0] : 0);
        j.put("min_y", extrusions ? box[1] : 0);
        j.put("max_x", extrusions ? box[2] : 0);
        j.put("max_y", extrusions ? box[3] : 0);
        j.put("mean_line_mm2", mean);
        j.put("peak_flow_mm3_s", maxFlow);
        j.put("nozzle_target_c", target);
        j.put("bed_target_c", bedTarget);
        j.put("bad_lines", double(badLines));
        j.flag("centered_origin", centered);
        j.flag("looks_centered", looksCentered);
        j.shut('}');
        emit(j, faults);
        j.put("wall_ms", std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - t0).count());
        j.shut('}');
        if (args.has("--json")) std::printf("%s\n", j.s.c_str());
        else {
            std::printf("%u lines, %.1f mm of filament, %zu faults\n", count, used, faults.size());
            for (const Fault &f : faults) std::printf("%s %s x%.0f: %s (line %.0f)\n", f.major ? "major" : "minor", f.kind.c_str(), f.count, f.text.c_str(), f.line);
        }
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
