#pragma once
#include <algorithm>
#include <atomic>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <functional>
#include <limits>
#include <map>
#include <stdexcept>
#include <string>
#include <string_view>
#include <thread>
#include <utility>
#include <vector>

inline constexpr double PI = 3.14159265358979323846;

inline double norm(double x, double y) { return std::sqrt(x * x + y * y); }

inline std::vector<char> slurp(const std::string &path) {
    std::filesystem::path p(path);
    std::ifstream f(p, std::ios::binary);
    if (!f) throw std::runtime_error("cannot open " + path);
    std::vector<char> b(size_t(std::filesystem::file_size(p)));
    if (!b.empty() && !f.read(b.data(), std::streamsize(b.size()))) throw std::runtime_error("cannot read " + path);
    return b;
}

inline bool digit(char c) { return c >= '0' && c <= '9'; }
inline bool blank(char c) { return c == ' ' || c == '\t'; }
inline char upper(char c) { return c >= 'a' && c <= 'z' ? char(c - 32) : c; }
inline char lower(char c) { return c >= 'A' && c <= 'Z' ? char(c + 32) : c; }

inline double number(const char *&p, const char *e, bool &bad) {
    static const double ten[] = {1, 1e1, 1e2, 1e3, 1e4, 1e5, 1e6, 1e7, 1e8, 1e9, 1e10, 1e11, 1e12, 1e13, 1e14, 1e15, 1e16, 1e17, 1e18};
    const char *s = p;
    bool neg = false;
    if (s < e && (*s == '-' || *s == '+')) neg = *s++ == '-';
    uint64_t m = 0;
    int seen = 0, frac = 0, drop = 0;
    for (; s < e && digit(*s); s++, seen++) { if (m < 100000000000000000ull) m = m * 10 + uint64_t(*s - '0'); else drop++; }
    if (s < e && *s == '.') for (s++; s < e && digit(*s); s++, seen++) if (m < 100000000000000000ull && frac < 18) { m = m * 10 + uint64_t(*s - '0'); frac++; }
    bool tail = s < e && !blank(*s) && *s != '*' && *s != ';' && *s != '(' && !(upper(*s) >= 'A' && upper(*s) <= 'Z');
    bool power = seen && e - s > 1 && ((*s == 'e' && (digit(s[1]) || s[1] == '-' || s[1] == '+')) || (*s == 'E' && e - s > 3 && (s[1] == '-' || s[1] == '+') && s[2] == '0' && digit(s[3])));
    bool word = s + 2 < e && (upper(*s) == 'N' || upper(*s) == 'I') && (upper(s[1]) == 'A' || upper(s[1]) == 'N');
    if (!seen || tail || power || word) {
        bad = true;
        while (s < e && !blank(*s)) s++;
        p = s;
        return 0;
    }
    double v = double(m) / ten[frac];
    while (drop-- > 0) v *= 10;
    p = s;
    return neg ? -v : v;
}

inline double loose(std::string_view s) {
    while (!s.empty() && (blank(s.front()) || s.front() == '"')) s.remove_prefix(1);
    const char *p = s.data();
    bool bad = false;
    std::string_view t = s.substr(0, s.find_first_not_of("+-.0123456789"));
    double v = number(p, t.data() + t.size(), bad);
    return bad ? 0 : v;
}

inline bool starts(std::string_view s, std::string_view k) {
    if (s.size() < k.size()) return false;
    for (size_t i = 0; i < k.size(); i++) if (lower(s[i]) != lower(k[i])) return false;
    return true;
}

template <class F> void lines(const std::vector<char> &data, F &&each) {
    const char *p = data.data(), *end = p + data.size();
    uint32_t n = 0;
    while (p < end) {
        const char *nl = static_cast<const char *>(std::memchr(p, '\n', size_t(end - p)));
        const char *q = nl ? nl : end, *c = p;
        p = nl ? nl + 1 : end;
        ++n;
        while (q > c && (q[-1] == '\r' || blank(q[-1]))) q--;
        while (c < q && blank(*c)) c++;
        each(c, q, n, nl != nullptr);
    }
}

struct Json {
    std::string s;
    bool first = true;
    void comma() { if (!first) s += ','; first = false; }
    void name(std::string_view k) { comma(); quote(k); s += ':'; }
    void quote(std::string_view v) {
        s += '"';
        for (char c : v) {
            if (c == '"' || c == '\\') { s += '\\'; s += c; }
            else if (static_cast<unsigned char>(c) < 32 || static_cast<unsigned char>(c) > 126) s += '?';
            else s += c;
        }
        s += '"';
    }
    void raw(double v) {
        char b[40];
        if (!std::isfinite(v)) v = 0;
        if (std::fabs(v) < 1e15 && v == std::floor(v)) std::snprintf(b, sizeof b, "%.0f", v == 0 ? 0.0 : v);
        else std::snprintf(b, sizeof b, "%.5g", v);
        if (std::fabs(v) >= 1000 && v != std::floor(v)) std::snprintf(b, sizeof b, "%.3f", v);
        s += b;
    }
    void put(std::string_view k, double v) { name(k); raw(v); }
    void put(std::string_view k, std::string_view v) { name(k); quote(v); }
    void put(std::string_view k, const char *v) { put(k, std::string_view(v)); }
    void flag(std::string_view k, bool v) { name(k); s += v ? "true" : "false"; }
    void open(std::string_view k, char c) { if (k.empty()) comma(); else name(k); s += c; first = true; }
    void shut(char c) { s += c; first = false; }
};

struct Fault {
    std::string kind, category;
    bool major = false;
    double count = 0, x = 0, y = 0, z = 0, line = 0, value = 0, limit = 0;
    std::string unit, text;
};

inline void emit(Json &j, const std::vector<Fault> &faults) {
    j.open("faults", '[');
    for (const Fault &f : faults) {
        j.open("", '{');
        j.put("class", f.kind);
        j.put("category", f.category);
        j.put("severity", f.major ? "major" : "minor");
        j.put("count", f.count);
        j.put("value", f.value);
        j.put("limit", f.limit);
        j.put("unit", f.unit);
        j.put("x", f.x);
        j.put("y", f.y);
        j.put("z", f.z);
        if (f.line > 0) j.put("line", f.line);
        j.put("message", f.text);
        j.shut('}');
    }
    j.shut(']');
}

template <class W, class F> void sweep(int threads, int n, int grain, F &&each) {
    std::atomic<int> next{0};
    auto body = [&]() {
        W w;
        for (int a; (a = next.fetch_add(grain)) < n;) for (int i = a; i < std::min(n, a + grain); i++) each(w, i);
    };
    int k = std::min(threads, (n + grain - 1) / grain);
    std::vector<std::thread> pool;
    for (int i = 1; i < k; i++) pool.emplace_back(body);
    if (n > 0) body();
    for (std::thread &t : pool) t.join();
}

struct Args {
    std::vector<std::string> plain;
    std::map<std::string, std::string> named;
    Args(int argc, char **argv, const std::vector<std::string> &switches) {
        for (int i = 1; i < argc; i++) {
            std::string k = argv[i];
            if (k.size() < 3 || k.compare(0, 2, "--")) { plain.push_back(k); continue; }
            size_t eq = k.find('=');
            if (eq != std::string::npos) named[k.substr(0, eq)] = k.substr(eq + 1);
            else if (std::find(switches.begin(), switches.end(), k) != switches.end()) named[k] = "1";
            else if (i + 1 < argc) named[k] = argv[++i];
            else throw std::runtime_error("missing value for " + k);
        }
    }
    bool has(const std::string &k) const { return named.count(k) > 0; }
    double num(const std::string &k, double other) const {
        auto it = named.find(k);
        if (it == named.end()) return other;
        char *end = nullptr;
        double v = std::strtod(it->second.c_str(), &end);
        if (end == it->second.c_str() || !std::isfinite(v)) throw std::runtime_error("bad value for " + k);
        return v;
    }
};
