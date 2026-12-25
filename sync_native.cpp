// 原生热路径：把「扫描结果 + 基线 → 分类/动作」的逐文件判断放到 C++。
// 只处理 time_size / size 比较、backup/mirror/update/two-way；content 与 custom 仍走 Python。
#include <pybind11/pybind11.h>
#include <pybind11/stl.h>
#include <climits>
#include <cmath>
#include <cstdint>
#include <string>
#include <tuple>
#include <vector>

namespace py = pybind11;

static const long long NO_SIZE = -1;
static const long long NO_TIME = LLONG_MIN / 4;

enum Cat {
    C_EQUAL = 0, C_LEFT_ONLY = 1, C_RIGHT_ONLY = 2,
    C_LEFT_AFTER_RIGHT_DELETE = 3, C_RIGHT_AFTER_LEFT_DELETE = 4,
    C_LEFT_NEWER = 5, C_RIGHT_NEWER = 6, C_CONFLICT = 7,
    C_TIME_UNKNOWN = 8, C_ERROR = 9,
};
enum Act {
    A_NONE = 0, A_COPY_L2R = 1, A_COPY_R2L = 2, A_DELETE_L = 3,
    A_DELETE_R = 4, A_SKIP = 5, A_MANUAL = 6, A_KEEP_BOTH = 7,
    A_RENAME_R = 8, A_RENAME_L = 9,
};

static inline long long prec_floor(int p) {
    if (p >= 60) return 60;
    if (p >= 1) return 1;
    return 0;
}

static inline double eff_tol(double tol, int pa, int pb) {
    double floor = (double)std::max(prec_floor(pa), prec_floor(pb));
    return std::max(tol, floor);
}

static inline bool times_eq(long long a, long long b, int pa, int pb, double tol) {
    if (a == NO_TIME || b == NO_TIME) return false;
    double diff = std::fabs((double)a - (double)b);
    return diff <= eff_tol(tol, pa, pb);
}

// 当前这一端相对基线是否变过（与 sync_rules._side_changed 一致）
static inline bool side_changed(long long size, long long mtime, int prec,
                                long long b_size, long long b_mtime, int b_prec,
                                double tol) {
    if (size == NO_SIZE) return b_size != NO_SIZE;
    if (b_size == NO_SIZE) return true;
    if (size != b_size) return true;
    if (mtime == NO_TIME || b_mtime == NO_TIME) return false;
    return !times_eq(mtime, b_mtime, prec, b_prec, tol);
}

static int newer_or_conflict(long long lm, long long rm, int lp, int rp, double tol) {
    if (lm == NO_TIME || rm == NO_TIME) return C_CONFLICT;
    if (times_eq(lm, rm, lp, rp, tol)) return C_CONFLICT;
    return lm > rm ? C_LEFT_NEWER : C_RIGHT_NEWER;
}

static int classify_one(long long ls, long long lm, int lp,
                        long long rs, long long rm, int rp,
                        bool has_base,
                        long long bls, long long blm, int blp,
                        long long brs, long long brm, int brp,
                        bool size_mode, double tol) {
    if (ls == NO_SIZE && rs == NO_SIZE) return C_EQUAL;
    if (has_base) {
        bool lch = side_changed(ls, lm, lp, bls, blm, blp, tol);
        bool rch = side_changed(rs, rm, rp, brs, brm, brp, tol);
        if (ls != NO_SIZE && rs != NO_SIZE) {
            if (!lch && !rch) return C_EQUAL;
            if (lch && !rch) return C_LEFT_NEWER;
            if (rch && !lch) return C_RIGHT_NEWER;
            return C_CONFLICT;
        }
        if (ls != NO_SIZE) {
            if (brs == NO_SIZE) return C_LEFT_ONLY;
            if (lch) return C_CONFLICT;
            return C_LEFT_AFTER_RIGHT_DELETE;
        }
        if (rs != NO_SIZE) {
            if (bls == NO_SIZE) return C_RIGHT_ONLY;
            if (rch) return C_CONFLICT;
            return C_RIGHT_AFTER_LEFT_DELETE;
        }
        return C_EQUAL;
    }
    if (ls == NO_SIZE) return C_RIGHT_ONLY;
    if (rs == NO_SIZE) return C_LEFT_ONLY;
    if (size_mode) {
        if (ls == rs) return C_EQUAL;
        return newer_or_conflict(lm, rm, lp, rp, tol);
    }
    // time_size
    if (lm == NO_TIME || rm == NO_TIME) return C_TIME_UNKNOWN;
    if (times_eq(lm, rm, lp, rp, tol)) return ls == rs ? C_EQUAL : C_CONFLICT;
    return lm > rm ? C_LEFT_NEWER : C_RIGHT_NEWER;
}

static inline bool in_copy_cats(int c) {
    return c == C_LEFT_ONLY || c == C_LEFT_AFTER_RIGHT_DELETE ||
           c == C_LEFT_NEWER || c == C_RIGHT_NEWER ||
           c == C_CONFLICT || c == C_TIME_UNKNOWN;
}
static inline bool in_right_only(int c) {
    return c == C_RIGHT_ONLY || c == C_RIGHT_AFTER_LEFT_DELETE;
}

static int action_for(const std::string& variant, int c, bool allow_delete) {
    if (c == C_EQUAL) return A_NONE;
    if (c == C_ERROR) return A_SKIP;
    if (variant == "backup") {
        return in_copy_cats(c) ? A_COPY_L2R : A_NONE;
    }
    if (variant == "mirror") {
        if (in_copy_cats(c)) return A_COPY_L2R;
        if (in_right_only(c)) return allow_delete ? A_DELETE_R : A_SKIP;
        return A_SKIP;
    }
    if (variant == "update") {
        if (c == C_LEFT_ONLY || c == C_LEFT_NEWER) return A_COPY_L2R;
        if (in_right_only(c)) return A_NONE;
        return A_SKIP;
    }
    if (variant == "two-way") {
        if (c == C_LEFT_ONLY || c == C_LEFT_NEWER) return A_COPY_L2R;
        if (c == C_RIGHT_ONLY || c == C_RIGHT_NEWER) return A_COPY_R2L;
        if (c == C_LEFT_AFTER_RIGHT_DELETE)
            return allow_delete ? A_DELETE_L : A_SKIP;
        if (c == C_RIGHT_AFTER_LEFT_DELETE)
            return allow_delete ? A_DELETE_R : A_SKIP;
        if (c == C_CONFLICT || c == C_TIME_UNKNOWN) return A_MANUAL;
        return A_SKIP;
    }
    return A_SKIP;
}

static std::vector<std::tuple<int, int, bool, bool>> classify_batch(
        const std::vector<long long>& l_size,
        const std::vector<long long>& l_mtime,
        const std::vector<int>& l_prec,
        const std::vector<long long>& r_size,
        const std::vector<long long>& r_mtime,
        const std::vector<int>& r_prec,
        const std::vector<int>& base_has,
        const std::vector<long long>& b_l_size,
        const std::vector<long long>& b_l_mtime,
        const std::vector<int>& b_l_prec,
        const std::vector<long long>& b_r_size,
        const std::vector<long long>& b_r_mtime,
        const std::vector<int>& b_r_prec,
        const std::string& variant, const std::string& mode,
        double tol, bool allow_delete) {
    size_t n = l_size.size();
    std::vector<std::tuple<int, int, bool, bool>> out;
    out.reserve(n);
    bool size_mode = (mode == "size");
    for (size_t i = 0; i < n; ++i) {
        bool has_base = base_has[i] != 0;
        bool lch = false, rch = false;
        if (has_base) {
            lch = side_changed(l_size[i], l_mtime[i], l_prec[i],
                               b_l_size[i], b_l_mtime[i], b_l_prec[i], tol);
            rch = side_changed(r_size[i], r_mtime[i], r_prec[i],
                               b_r_size[i], b_r_mtime[i], b_r_prec[i], tol);
        }
        int cat = classify_one(l_size[i], l_mtime[i], l_prec[i],
                               r_size[i], r_mtime[i], r_prec[i],
                               has_base, b_l_size[i], b_l_mtime[i], b_l_prec[i],
                               b_r_size[i], b_r_mtime[i], b_r_prec[i],
                               size_mode, tol);
        int act = action_for(variant, cat, allow_delete);
        bool dirty = !has_base || lch || rch;
        bool needs_hash = (cat == C_CONFLICT && l_size[i] != NO_SIZE &&
                           r_size[i] != NO_SIZE && l_size[i] == r_size[i]);
        out.emplace_back(cat, act, dirty, needs_hash);
    }
    return out;
}

PYBIND11_MODULE(sync_native, m) {
    m.doc() = "transfer sync native hot path (classification only)";
    m.def("classify_batch", &classify_batch, "classify + action for scanned files");
    m.attr("NO_SIZE") = NO_SIZE;
    m.attr("NO_TIME") = NO_TIME;
}
