// 原生热路径：把「扫描结果 + 基线 → 分类/动作」的逐文件判断放到 C++。
// 只处理 time_size / size 比较、backup/mirror/update/two-way；content 与 custom 仍走 Python。
#include <pybind11/pybind11.h>
#include <pybind11/stl.h>
#include <algorithm>
#include <climits>
#include <cmath>
#include <cstdint>
#include <atomic>
#include <condition_variable>
#include <deque>
#include <filesystem>
#include <fstream>
#include <cstdio>
#include <cstring>
#include <cctype>
#include <cerrno>
#include <functional>
#include <map>
#include <memory>
#include <queue>
#include <mutex>
#include <string>
#include <thread>
#include <tuple>
#include <unordered_map>
#include <unordered_set>
#include <vector>
#ifdef _WIN32
#define NOMINMAX
#include <windows.h>
#include <shellapi.h>
#endif

namespace py = pybind11;

static const long long NO_SIZE = -1;
static const long long NO_TIME = LLONG_MIN / 4;
static std::atomic<long long> g_scan_files[2];
static std::atomic<long long> g_scan_bytes[2];
static std::atomic<long long> g_plan_done{0};
static std::atomic<long long> g_plan_total{0};
static std::atomic<int> g_plan_phase{0};
static std::atomic<long long> g_sort_done[2];
static std::atomic<long long> g_sort_total[2];
static std::atomic<int> g_sort_phase[2];
static std::atomic<bool> g_cancel{false};

static inline bool cancel_requested() {
    return g_cancel.load(std::memory_order_relaxed);
}

enum Cat {
    C_EQUAL = 0, C_LEFT_ONLY = 1, C_RIGHT_ONLY = 2,
    C_LEFT_AFTER_RIGHT_DELETE = 3, C_RIGHT_AFTER_LEFT_DELETE = 4,
    C_LEFT_NEWER = 5, C_RIGHT_NEWER = 6, C_CONFLICT = 7,
    C_TIME_UNKNOWN = 8, C_ERROR = 9,
};
enum Act {
    A_NONE = 0, A_COPY_L2R = 1, A_COPY_R2L = 2, A_DELETE_L = 3,
    A_DELETE_R = 4, A_SKIP = 5, A_MANUAL = 6, A_KEEP_BOTH = 7,
    A_RENAME_R = 8, A_RENAME_L = 9, A_COPY_DATED = 10,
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
        if (c == C_RIGHT_NEWER) return A_COPY_DATED;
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
        bool has_base = !base_has.empty() && base_has[i] != 0;
        bool lch = false, rch = false;
        long long bls = NO_SIZE, blt = NO_TIME, brs = NO_SIZE, brt = NO_TIME;
        int blp = 0, brp = 0;
        if (has_base) {
            bls = b_l_size[i];
            blt = b_l_mtime[i];
            blp = b_l_prec[i];
            brs = b_r_size[i];
            brt = b_r_mtime[i];
            brp = b_r_prec[i];
            lch = side_changed(l_size[i], l_mtime[i], l_prec[i],
                               bls, blt, blp, tol);
            rch = side_changed(r_size[i], r_mtime[i], r_prec[i],
                               brs, brt, brp, tol);
        }
        int cat = classify_one(l_size[i], l_mtime[i], l_prec[i],
                               r_size[i], r_mtime[i], r_prec[i],
                               has_base, bls, blt, blp, brs, brt, brp,
                               size_mode, tol);
        int act = action_for(variant, cat, allow_delete);
        bool dirty = !has_base || lch || rch;
        bool needs_hash = (cat == C_CONFLICT && l_size[i] != NO_SIZE &&
                           r_size[i] != NO_SIZE && l_size[i] == r_size[i]);
        out.emplace_back(cat, act, dirty, needs_hash);
    }
    return out;
}

#ifdef _WIN32
static std::wstring to_wide(const std::string& s) {
    if (s.empty()) return std::wstring();
    int n = MultiByteToWideChar(CP_UTF8, 0, s.data(), (int)s.size(), nullptr, 0);
    std::wstring w(n, L'\0');
    MultiByteToWideChar(CP_UTF8, 0, s.data(), (int)s.size(), &w[0], n);
    return w;
}

static bool file_meta(const std::wstring& p, long long& size, long long& mtime) {
    WIN32_FILE_ATTRIBUTE_DATA d;
    if (!GetFileAttributesExW(p.c_str(), GetFileExInfoStandard, &d)) return false;
    if (d.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) return false;
    size = ((long long)d.nFileSizeHigh << 32) | (unsigned long long)d.nFileSizeLow;
    ULARGE_INTEGER t;
    t.LowPart = d.ftLastWriteTime.dwLowDateTime;
    t.HighPart = d.ftLastWriteTime.dwHighDateTime;
    mtime = (long long)((t.QuadPart - 116444736000000000ULL) / 10000000ULL);
    return true;
}

static std::string file_id_str(const std::wstring& p) {
    HANDLE h = CreateFileW(p.c_str(), 0,
                           FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                           nullptr, OPEN_EXISTING, FILE_FLAG_BACKUP_SEMANTICS, nullptr);
    if (h == INVALID_HANDLE_VALUE) return "";
    BY_HANDLE_FILE_INFORMATION info;
    std::string out;
    if (GetFileInformationByHandle(h, &info)) {
        unsigned long long idx = ((unsigned long long)info.nFileIndexHigh << 32) |
                                 (unsigned long long)info.nFileIndexLow;
        out = std::to_string((unsigned long long)info.dwVolumeSerialNumber) + ":" +
              std::to_string(idx);
    }
    CloseHandle(h);
    return out;
}

static std::string to_utf8(const std::wstring& w) {
    if (w.empty()) return std::string();
    int n = WideCharToMultiByte(CP_UTF8, 0, w.data(), (int)w.size(),
                                nullptr, 0, nullptr, nullptr);
    std::string s(n, '\0');
    WideCharToMultiByte(CP_UTF8, 0, w.data(), (int)w.size(),
                        &s[0], n, nullptr, nullptr);
    return s;
}

// 原生本地/UNC 扫描：FindFirstFileExW 递归 + 线程池并行列目录。
// 不跟随任何 reparse point（符号链接/目录联接）；保留名跳过；返回 (rel,size,mtime) 与目录列表。
static std::tuple<std::vector<std::tuple<std::string, long long, long long>>,
                  std::vector<std::string>, long long, long long,
                  std::vector<std::tuple<std::string, std::string>>, long long>
scan_local(const std::string& root_s, int workers,
           const std::string& version_dir, const std::string& tmp_tag,
           const std::string& part_suffix, const std::string& out_path = "",
           size_t collect_limit = 0, int scan_slot = 0) {
    std::vector<std::tuple<std::string, long long, long long>> files;
    std::vector<std::string> dirs;
    std::vector<std::tuple<std::string, std::string>> errors;
    long long reserved = 0, links = 0, file_count = 0;
    int slot = std::max(0, std::min(scan_slot, 1));
    std::ofstream out;
    bool spilled = false;
    std::wstring root = to_wide(root_s);
    while (root.size() > 1 &&
           (root.back() == L'\\' || root.back() == L'/') &&
           !(root.size() == 3 && root[1] == L':')) {
        root.pop_back();
    }
    if (root.empty()) {
        errors.emplace_back(".", "本地路径为空");
        return std::make_tuple(files, dirs, reserved, links, errors, file_count);
    }
    std::wstring w_ver = to_wide(version_dir), w_tmp = to_wide(tmp_tag),
                 w_part = to_wide(part_suffix);
    auto rel_wide = [](const std::string& rel) {
        std::wstring w = to_wide(rel);
        std::replace(w.begin(), w.end(), L'/', L'\\');
        return w;
    };
    auto abs_of = [&](const std::string& rel) {
        if (rel.empty()) return root;
        return root + L"\\" + rel_wide(rel);
    };
    std::deque<std::string> queue;
    queue.push_back("");
    std::mutex qm, om;
    std::condition_variable cv;
    int active = 0;
    bool done = false;
    auto worker = [&]() {
        for (;;) {
            if (cancel_requested()) return;
            std::string rel_dir;
            {
                std::unique_lock<std::mutex> lk(qm);
                cv.wait(lk, [&] { return !queue.empty() || done; });
                if (done) return;
                rel_dir = queue.front();
                queue.pop_front();
                ++active;
            }
            std::vector<std::tuple<std::string, long long, long long>> lfiles;
            std::vector<std::string> ldirs;
            std::vector<std::tuple<std::string, std::string>> lerrors;
            long long lreserved = 0, llinks = 0;
            std::wstring abs = abs_of(rel_dir);
            if (!abs.empty() && abs.back() != L'\\') abs += L"\\";
            std::wstring pattern = abs + L"*";
            WIN32_FIND_DATAW fd;
            HANDLE h = FindFirstFileExW(pattern.c_str(), FindExInfoBasic, &fd,
                                        FindExSearchNameMatch, nullptr,
                                        FIND_FIRST_EX_LARGE_FETCH);
            if (h == INVALID_HANDLE_VALUE) {
                DWORD e = GetLastError();
                if (e != ERROR_FILE_NOT_FOUND && e != ERROR_NO_MORE_FILES) {
                    lerrors.emplace_back(rel_dir.empty() ? "." : rel_dir,
                                         std::to_string(e));
                }
            } else {
                do {
                    if (cancel_requested()) break;
                    std::wstring name = fd.cFileName;
                    if (name == L"." || name == L"..") continue;
                    if (name == w_ver ||
                        (name.size() >= w_tmp.size() &&
                         name.compare(0, w_tmp.size(), w_tmp) == 0) ||
                        (name.size() >= w_part.size() &&
                         name.compare(name.size() - w_part.size(),
                                      w_part.size(), w_part) == 0)) {
                        ++lreserved;
                        continue;
                    }
                    if ((fd.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT) &&
                        (fd.dwReserved0 == 0xA000000CUL ||
                         fd.dwReserved0 == 0xA0000003UL)) {
                        ++llinks;
                        continue;
                    }
                    std::string rel = rel_dir.empty() ? to_utf8(name)
                                                      : rel_dir + "/" + to_utf8(name);
                    if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) {
                        ldirs.push_back(rel);
                    } else {
                        long long sz = ((long long)fd.nFileSizeHigh << 32) |
                                       (unsigned long long)fd.nFileSizeLow;
                        ULARGE_INTEGER t;
                        t.LowPart = fd.ftLastWriteTime.dwLowDateTime;
                        t.HighPart = fd.ftLastWriteTime.dwHighDateTime;
                        long long mt = (long long)((t.QuadPart -
                                     116444736000000000ULL) / 10000000ULL);
                        lfiles.emplace_back(rel, sz, mt);
                    }
                } while (FindNextFileW(h, &fd));
                FindClose(h);
            }
            {
                std::lock_guard<std::mutex> lk(om);
                reserved += lreserved;
                links += llinks;
                file_count += (long long)lfiles.size();
                long long lbytes = 0;
                for (auto& t : lfiles) lbytes += std::get<1>(t);
                g_scan_files[slot].fetch_add((long long)lfiles.size());
                g_scan_bytes[slot].fetch_add(lbytes);
                bool collect_ok = out_path.empty() ||
                    (collect_limit > 0 && !spilled &&
                     file_count <= (long long)collect_limit);
                if (!collect_ok && !out_path.empty()) {
                    if (!spilled) {
                        out.open(std::filesystem::path(to_wide(out_path)),
                                 std::ios::binary | std::ios::trunc);
                        if (!out.is_open()) {
                            errors.emplace_back(".", "无法创建扫描临时文件");
                        }
                        for (auto& t : files) {
                            const std::string& rel = std::get<0>(t);
                            uint32_t n = (uint32_t)rel.size();
                            long long sz = std::get<1>(t), mt = std::get<2>(t);
                            out.write(reinterpret_cast<const char*>(&n), sizeof(n));
                            out.write(rel.data(), (std::streamsize)rel.size());
                            out.write(reinterpret_cast<const char*>(&sz), sizeof(sz));
                            out.write(reinterpret_cast<const char*>(&mt), sizeof(mt));
                        }
                        files.clear();
                        spilled = true;
                    }
                }
                if (!out_path.empty() && spilled) {
                    for (auto& t : lfiles) {
                        const std::string& rel = std::get<0>(t);
                        uint32_t n = (uint32_t)rel.size();
                        long long sz = std::get<1>(t), mt = std::get<2>(t);
                        out.write(reinterpret_cast<const char*>(&n), sizeof(n));
                        out.write(rel.data(), (std::streamsize)rel.size());
                        out.write(reinterpret_cast<const char*>(&sz), sizeof(sz));
                        out.write(reinterpret_cast<const char*>(&mt), sizeof(mt));
                    }
                } else {
                    files.insert(files.end(), lfiles.begin(), lfiles.end());
                }
                dirs.insert(dirs.end(), ldirs.begin(), ldirs.end());
                errors.insert(errors.end(), lerrors.begin(), lerrors.end());
            }
            {
                std::lock_guard<std::mutex> lk(qm);
                for (auto& d : ldirs) queue.push_back(d);
                --active;
                if (queue.empty() && active == 0) done = true;
                cv.notify_all();
            }
        }
    };
    int nth = std::max(1, std::min(workers, 16));
    g_scan_files[slot].store(0);
    g_scan_bytes[slot].store(0);
    std::vector<std::thread> ths;
    {
        // 原生扫描可能跑几秒到几分钟；释放 GIL，主线程才能刷新界面/响应停止按钮。
        py::gil_scoped_release release;
        for (int t = 0; t < nth; ++t) ths.emplace_back(worker);
        for (auto& t : ths) t.join();
    }
    if (out.is_open()) out.close();
    if (cancel_requested()) throw std::runtime_error("cancelled");
    return std::make_tuple(files, dirs, reserved, links, errors, file_count);
}

// 仅处理「目标原本不存在」的本地新文件复制；覆盖/删除/版本目录仍走 Python 通用路径。
// 返回 (status, size, mtime, file_id)：
//   0 成功；1 源文件不符合计划（或复制中变了）；2 目标已存在/刚出现；
//   3 复制失败；4 临时文件大小校验失败。
static std::vector<std::tuple<int, long long, long long, std::string>> copy_new_files(
        const std::vector<std::tuple<std::string, std::string, long long, long long>>& tasks,
        int workers, const std::string& tmp_tag) {
    size_t n = tasks.size();
    std::vector<std::tuple<int, long long, long long, std::string>> out(
        n, std::make_tuple((int)3, (long long)0, (long long)0, std::string()));
    if (n == 0) return out;
    std::atomic<size_t> next{0};
    std::atomic<unsigned long long> seq{1};
    int nth = std::max(1, std::min((int)workers, (int)n));
    auto run = [&]() {
        for (;;) {
            size_t i = next.fetch_add(1);
            if (i >= n) break;
            const std::string& ss = std::get<0>(tasks[i]);
            const std::string& ds = std::get<1>(tasks[i]);
            long long exp_size = std::get<2>(tasks[i]);
            long long exp_mtime = std::get<3>(tasks[i]);
            std::wstring src = to_wide(ss), dst = to_wide(ds);
            long long s_size = 0, s_mtime = 0;
            if (!file_meta(src, s_size, s_mtime) || s_size != exp_size ||
                s_mtime != exp_mtime) {
                out[i] = std::make_tuple(1, (long long)0, (long long)0, std::string());
                continue;
            }
            long long d_size = 0, d_mtime = 0;
            if (file_meta(dst, d_size, d_mtime)) {
                out[i] = std::make_tuple(2, (long long)0, (long long)0, std::string());
                continue;
            }
            bool done = false;
            for (int attempt = 0; attempt < 20 && !done; ++attempt) {
                unsigned long long id = seq.fetch_add(1);
                std::wstring tmp = dst + L"." + to_wide(tmp_tag) + L"-" +
                                   std::to_wstring(GetCurrentProcessId()) + L"-" +
                                   std::to_wstring(id);
                if (GetFileAttributesW(tmp.c_str()) != INVALID_FILE_ATTRIBUTES) {
                    continue;
                }
                if (!CopyFileExW(src.c_str(), tmp.c_str(), nullptr, nullptr, nullptr,
                                 COPY_FILE_FAIL_IF_EXISTS)) {
                    DeleteFileW(tmp.c_str());
                    out[i] = std::make_tuple(3, (long long)0, (long long)0, std::string());
                    done = true;
                    break;
                }
                long long t_size = 0, t_mtime = 0;
                if (!file_meta(tmp, t_size, t_mtime) || t_size != exp_size) {
                    DeleteFileW(tmp.c_str());
                    out[i] = std::make_tuple(4, (long long)0, (long long)0, std::string());
                    done = true;
                    break;
                }
                if (!MoveFileExW(tmp.c_str(), dst.c_str(), 0)) {
                    DWORD e = GetLastError();
                    DeleteFileW(tmp.c_str());
                    long long z1 = 0, z2 = 0;
                    int code = file_meta(dst, z1, z2) ? 2 : 3;
                    (void)e;
                    out[i] = std::make_tuple(code, (long long)0, (long long)0, std::string());
                    done = true;
                    break;
                }
                long long s2_size = 0, s2_mtime = 0;
                if (!file_meta(src, s2_size, s2_mtime) || s2_size != exp_size ||
                    s2_mtime != exp_mtime) {
                    DeleteFileW(dst.c_str());
                    out[i] = std::make_tuple(1, (long long)0, (long long)0, std::string());
                    done = true;
                    break;
                }
                out[i] = std::make_tuple(0, t_size, t_mtime, file_id_str(dst));
                done = true;
            }
            if (!done) {
                out[i] = std::make_tuple(3, (long long)0, (long long)0, std::string());
            }
        }
    };
    std::vector<std::thread> ths;
    {
        // 批量复制同样可能跑很久；释放 GIL，避免主界面显示“未响应”。
        py::gil_scoped_release release;
        for (int t = 0; t < nth; ++t) ths.emplace_back(run);
        for (auto& t : ths) t.join();
    }
    return out;
}

// ---------------------------------------------------------------------------
// 统一流式引擎：扫描结果外部排序、与 SQLite baseline 顺序合并、分类落紧凑文件。
// 这里不按同步模式或文件数切换路径；内存只与排序块大小有关。
// ---------------------------------------------------------------------------

static inline void check_cancel() {
    if (cancel_requested()) throw std::runtime_error("cancelled");
}

struct BinWriter {
    FILE* f = nullptr;
    std::vector<char> buf;
    explicit BinWriter(const std::string& path) {
        buf.resize(1 << 20);
        f = _wfopen(to_wide(path).c_str(), L"wb");
        if (!f) throw std::runtime_error("无法创建临时文件：" + path +
                                         " (errno=" + std::to_string(errno) + ")");
        setvbuf(f, buf.data(), _IOFBF, buf.size());
    }
    ~BinWriter() { if (f) fclose(f); }
    void write(const void* p, size_t n) {
        if (n && fwrite(p, 1, n, f) != n) throw std::runtime_error("写临时文件失败");
    }
    void u8(uint8_t v) { write(&v, 1); }
    void u32(uint32_t v) { write(&v, 4); }
    void i64(long long v) { write(&v, 8); }
    void str(const std::string& s) {
        u32((uint32_t)s.size());
        if (!s.empty()) write(s.data(), s.size());
    }
    long long tell() { return _ftelli64(f); }
    void close() { if (f) { fclose(f); f = nullptr; } }
};

struct BinReader {
    FILE* f = nullptr;
    std::vector<char> buf;
    explicit BinReader(const std::string& path) {
        buf.resize(1 << 20);
        f = _wfopen(to_wide(path).c_str(), L"rb");
        if (!f) throw std::runtime_error("无法读取临时文件");
        setvbuf(f, buf.data(), _IOFBF, buf.size());
    }
    ~BinReader() { if (f) fclose(f); }
    bool read(void* p, size_t n) {
        if (!n) return true;
        return fread(p, 1, n, f) == n;
    }
    bool u8(uint8_t& v) { return read(&v, 1); }
    bool u32(uint32_t& v) { return read(&v, 4); }
    bool i64(long long& v) { return read(&v, 8); }
    bool str(std::string& s) {
        uint32_t n = 0;
        if (!u32(n)) return false;
        if (n > (1u << 30)) throw std::runtime_error("临时文件损坏");
        s.resize(n);
        return n == 0 || read(&s[0], n);
    }
};

struct ScanRec {
    std::string rel;
    long long size = 0;
    long long mtime = 0;
};

static bool read_scan_rec(BinReader& r, ScanRec& out) {
    uint32_t n = 0;
    if (!r.u32(n)) return false;
    if (n > (1u << 30)) throw std::runtime_error("扫描临时文件损坏");
    out.rel.resize(n);
    if (n && !r.read(&out.rel[0], n)) return false;
    return r.i64(out.size) && r.i64(out.mtime);
}

static void write_scan_rec(BinWriter& w, const ScanRec& rec) {
    w.u32((uint32_t)rec.rel.size());
    w.write(rec.rel.data(), rec.rel.size());
    w.i64(rec.size);
    w.i64(rec.mtime);
}

// SHA-256（不依赖外部库，避免把运行期库带进 exe）
struct Sha256 {
    uint32_t h[8] = {0x6a09e667u, 0xbb67ae85u, 0x3c6ef372u, 0xa54ff53au,
                     0x510e527fu, 0x9b05688cu, 0x1f83d9abu, 0x5be0cd19u};
    uint8_t buf[64]{};
    size_t n = 0;
    uint64_t total = 0;
    static inline uint32_t rotr(uint32_t x, uint32_t k) {
        return (x >> k) | (x << (32 - k));
    }
    void block(const uint8_t* p) {
        static const uint32_t K[64] = {
            0x428a2f98u,0x71374491u,0xb5c0fbcfu,0xe9b5dba5u,0x3956c25bu,0x59f111f1u,
            0x923f82a4u,0xab1c5ed5u,0xd807aa98u,0x12835b01u,0x243185beu,0x550c7dc3u,
            0x72be5d74u,0x80deb1feu,0x9bdc06a7u,0xc19bf174u,0xe49b69c1u,0xefbe4786u,
            0x0fc19dc6u,0x240ca1ccu,0x2de92c6fu,0x4a7484aau,0x5cb0a9dcu,0x76f988dau,
            0x983e5152u,0xa831c66du,0xb00327c8u,0xbf597fc7u,0xc6e00bf3u,0xd5a79147u,
            0x06ca6351u,0x14292967u,0x27b70a85u,0x2e1b2138u,0x4d2c6dfcu,0x53380d13u,
            0x650a7354u,0x766a0abbu,0x81c2c92eu,0x92722c85u,0xa2bfe8a1u,0xa81a664bu,
            0xc24b8b70u,0xc76c51a3u,0xd192e819u,0xd6990624u,0xf40e3585u,0x106aa070u,
            0x19a4c116u,0x1e376c08u,0x2748774cu,0x34b0bcb5u,0x391c0cb3u,0x4ed8aa4au,
            0x5b9cca4fu,0x682e6ff3u,0x748f82eeu,0x78a5636fu,0x84c87814u,0x8cc70208u,
            0x90befffau,0xa4506cebu,0xbef9a3f7u,0xc67178f2u};
        uint32_t w[64];
        for (int i = 0; i < 16; ++i) {
            w[i] = ((uint32_t)p[i*4] << 24) | ((uint32_t)p[i*4+1] << 16) |
                   ((uint32_t)p[i*4+2] << 8) | (uint32_t)p[i*4+3];
        }
        for (int i = 16; i < 64; ++i) {
            uint32_t s0 = rotr(w[i-15],7) ^ rotr(w[i-15],18) ^ (w[i-15] >> 3);
            uint32_t s1 = rotr(w[i-2],17) ^ rotr(w[i-2],19) ^ (w[i-2] >> 10);
            w[i] = w[i-16] + s0 + w[i-7] + s1;
        }
        uint32_t a=h[0],b=h[1],c=h[2],d=h[3],e=h[4],f=h[5],g=h[6],hh=h[7];
        for (int i = 0; i < 64; ++i) {
            uint32_t S1 = rotr(e,6) ^ rotr(e,11) ^ rotr(e,25);
            uint32_t ch = (e & f) ^ (~e & g);
            uint32_t t1 = hh + S1 + ch + K[i] + w[i];
            uint32_t S0 = rotr(a,2) ^ rotr(a,13) ^ rotr(a,22);
            uint32_t maj = (a & b) ^ (a & c) ^ (b & c);
            uint32_t t2 = S0 + maj;
            hh=g; g=f; f=e; e=d+t1; d=c; c=b; b=a; a=t1+t2;
        }
        h[0]+=a; h[1]+=b; h[2]+=c; h[3]+=d; h[4]+=e; h[5]+=f; h[6]+=g; h[7]+=hh;
    }
    void update(const uint8_t* p, size_t len) {
        total += len;
        while (len) {
            size_t take = std::min(len, sizeof(buf) - n);
            memcpy(buf + n, p, take);
            n += take; p += take; len -= take;
            if (n == 64) { block(buf); n = 0; }
        }
    }
    std::string hex() {
        uint64_t bits = total * 8;
        uint8_t pad[128]{};
        pad[0] = 0x80;
        size_t padn = (n < 56) ? (56 - n) : (120 - n);
        update(pad, padn);
        uint8_t lenb[8];
        for (int i = 0; i < 8; ++i) lenb[i] = (uint8_t)(bits >> (56 - i*8));
        update(lenb, 8);
        static const char* hx = "0123456789abcdef";
        std::string out;
        out.reserve(64);
        for (int i = 0; i < 8; ++i) {
            for (int j = 7; j >= 0; --j) {
                uint8_t v = (uint8_t)(h[i] >> (j * 4));
                out.push_back(hx[v & 15]);
            }
        }
        return out;
    }
};

static std::string sha256_file(const std::string& path, std::string& err) {
    FILE* f = _wfopen(to_wide(path).c_str(), L"rb");
    if (!f) { err = "打不开文件"; return std::string(); }
    std::vector<uint8_t> buf(1 << 20);
    Sha256 s;
    try {
        for (;;) {
            size_t got = fread(buf.data(), 1, buf.size(), f);
            if (got) s.update(buf.data(), got);
            if (got < buf.size()) {
                if (ferror(f)) { err = "读取文件失败"; fclose(f); return std::string(); }
                break;
            }
        }
    } catch (...) { fclose(f); throw; }
    fclose(f);
    return s.hex();
}

static std::vector<ScanRec> read_run(BinReader& r) {
    std::vector<ScanRec> v;
    ScanRec rec;
    while (read_scan_rec(r, rec)) v.push_back(std::move(rec));
    return v;
}

// 外部排序：扫描二进制 → 有界内存排序块 → 多路归并 → 按相对路径升序的二进制。
// 返回 (记录数, 临时块数)。任何规模都走这一条，没有“内存/磁盘”模式分支。
static std::tuple<long long, long long> sort_scan(
        const std::string& in_path, const std::string& out_path,
        size_t run_limit, long long expected_count, int sort_slot = 0) {
    int slot = std::max(0, std::min(sort_slot, 1));
    g_sort_phase[slot].store(1);
    g_sort_done[slot].store(0);
    g_sort_total[slot].store(std::max<long long>(0, expected_count));
    if (run_limit < 1000) run_limit = 1000;
    std::vector<std::string> runs;
    long long total = 0;
    // 百万级外部排序可能跑几十秒；不释放 GIL 会让界面泵线程/进度轮询全部停摆（窗口未响应）。
    py::gil_scoped_release release;
    try {
        BinReader in(in_path);
        ScanRec rec;
        while (true) {
            check_cancel();
            std::vector<ScanRec> chunk;
            chunk.reserve(run_limit);
            bool eof = false;
            while (chunk.size() < run_limit) {
                if (!read_scan_rec(in, rec)) { eof = true; break; }
                chunk.push_back(std::move(rec));
                ++total;
            }
            if (chunk.empty()) break;
            std::sort(chunk.begin(), chunk.end(), [](const ScanRec& a, const ScanRec& b) {
                return a.rel < b.rel;
            });
            // 同侧重复路径只保留一条（扫描线程不会产生；防临时文件损坏时重复计数）。
            chunk.erase(std::unique(chunk.begin(), chunk.end(),
                [](const ScanRec& a, const ScanRec& b) { return a.rel == b.rel; }),
                chunk.end());
            char suffix[64];
            snprintf(suffix, sizeof(suffix), ".run%lld", (long long)runs.size());
            std::string rp = out_path + suffix;
            BinWriter w(rp);
            for (const auto& c : chunk) write_scan_rec(w, c);
            w.close();
            runs.push_back(rp);
            g_sort_done[slot].fetch_add((long long)chunk.size());
            if (eof) break;
        }
        if (runs.empty()) {
            BinWriter w(out_path);
            w.close();
            g_sort_phase[slot].store(0);
            return std::make_tuple(0LL, 0LL);
        }
        if (runs.size() == 1) {
            if (_wrename(to_wide(runs[0]).c_str(), to_wide(out_path).c_str()) != 0) {
                throw std::runtime_error("无法落排序结果");
            }
            runs.clear();
            g_sort_phase[slot].store(0);
            return std::make_tuple(total, 0LL);
        }
        struct RunState {
            BinReader* r = nullptr;
            ScanRec rec;
            bool ok = false;
            size_t idx = 0;
        };
        std::vector<std::unique_ptr<BinReader>> readers;
        std::vector<std::unique_ptr<RunState>> states;
        for (const auto& rp : runs) {
            readers.emplace_back(new BinReader(rp));
            states.emplace_back(new RunState());
            states.back()->r = readers.back().get();
            states.back()->idx = states.size() - 1;
            states.back()->ok = read_scan_rec(*states.back()->r, states.back()->rec);
        }
        struct Cmp {
            bool operator()(const RunState* a, const RunState* b) const {
                return a->rec.rel > b->rec.rel;
            }
        };
        std::priority_queue<RunState*, std::vector<RunState*>, Cmp> pq;
        for (auto& st : states) if (st->ok) pq.push(st.get());
        BinWriter out(out_path);
        long long written = 0;
        while (!pq.empty()) {
            check_cancel();
            RunState* st = pq.top(); pq.pop();
            write_scan_rec(out, st->rec);
            ++written;
            if ((written & 65535) == 0) {
                g_sort_done[slot].store(written);
                g_sort_total[slot].store(std::max<long long>(total, written));
            }
            st->ok = read_scan_rec(*st->r, st->rec);
            if (st->ok) pq.push(st);
        }
        out.close();
        for (const auto& rp : runs) _wremove(to_wide(rp).c_str());
        g_sort_done[slot].store(written);
        g_sort_total[slot].store(std::max<long long>(total, written));
        g_sort_phase[slot].store(0);
        return std::make_tuple(written, (long long)runs.size());
    } catch (...) {
        for (const auto& rp : runs) _wremove(to_wide(rp).c_str());
        g_sort_phase[slot].store(0);
        throw;
    }
}

// 扫描结果里“下面确实有文件”的目录集合。用来找真正的空目录，避免对每个文件
// 在 Python 里重复拆祖先路径。
static std::vector<std::string> nonempty_dirs(const std::string& scan_path) {
    py::gil_scoped_release release;   // 百万级扫描记录的目录归并同样不应占住 GIL
    std::unordered_set<std::string> parents;
    BinReader r(scan_path);
    ScanRec rec;
    while (read_scan_rec(r, rec)) {
        size_t p = rec.rel.rfind('/');
        if (p != std::string::npos) parents.insert(rec.rel.substr(0, p));
    }
    std::unordered_set<std::string> out;
    for (const auto& p0 : parents) {
        std::string p = p0;
        for (;;) {
            if (!out.insert(p).second) break;
            size_t q = p.rfind('/');
            if (q == std::string::npos) break;
            p.resize(q);
        }
    }
    return std::vector<std::string>(out.begin(), out.end());
}

// ---------------------------------------------------------------------------
// SQLite 只通过系统自带的 sqlite3.dll 读取/写入 baseline；不把 sqlite 源码编进扩展。
// ---------------------------------------------------------------------------
struct sqlite3;
struct sqlite3_stmt;
using sqlite3_destructor_type = void(*)(void*);
struct SqliteApi {
    HMODULE h = nullptr;
    int (*open_v2)(const char*, sqlite3**, int, const char*) = nullptr;
    int (*close_v2)(sqlite3*) = nullptr;
    const char* (*errmsg)(sqlite3*) = nullptr;
    int (*busy_timeout)(sqlite3*, int) = nullptr;
    int (*prepare_v2)(sqlite3*, const char*, int, sqlite3_stmt**, const char**) = nullptr;
    int (*bind_text)(sqlite3_stmt*, int, const char*, int, sqlite3_destructor_type) = nullptr;
    int (*bind_int64)(sqlite3_stmt*, int, long long) = nullptr;
    int (*bind_null)(sqlite3_stmt*, int) = nullptr;
    int (*step)(sqlite3_stmt*) = nullptr;
    int (*finalize)(sqlite3_stmt*) = nullptr;
    int (*column_type)(sqlite3_stmt*, int) = nullptr;
    const unsigned char* (*column_text)(sqlite3_stmt*, int) = nullptr;
    int (*column_bytes)(sqlite3_stmt*, int) = nullptr;
    long long (*column_int64)(sqlite3_stmt*, int) = nullptr;
    int (*reset)(sqlite3_stmt*) = nullptr;
    int (*clear_bindings)(sqlite3_stmt*) = nullptr;
    int (*exec)(sqlite3*, const char*, int (*)(void*, int, char**, char**), void*, char**) = nullptr;
    int (*changes)(sqlite3*) = nullptr;
    bool load(const std::string& dll_path) {
        if (h) return true;
        if (!dll_path.empty()) h = LoadLibraryW(to_wide(dll_path).c_str());
        if (!h) h = GetModuleHandleW(L"sqlite3.dll");
        if (!h) h = LoadLibraryW(L"sqlite3.dll");
        if (!h) return false;
        bool ok = true;
        #define LOAD_SQLITE(name) do { \
            name = (decltype(name))GetProcAddress(h, "sqlite3_" #name); \
            if (!name) ok = false; \
        } while (0)
        LOAD_SQLITE(open_v2);
        LOAD_SQLITE(close_v2);
        LOAD_SQLITE(errmsg);
        LOAD_SQLITE(busy_timeout);
        LOAD_SQLITE(prepare_v2);
        LOAD_SQLITE(bind_text);
        LOAD_SQLITE(bind_int64);
        LOAD_SQLITE(bind_null);
        LOAD_SQLITE(step);
        LOAD_SQLITE(finalize);
        LOAD_SQLITE(column_type);
        LOAD_SQLITE(column_text);
        LOAD_SQLITE(column_bytes);
        LOAD_SQLITE(column_int64);
        LOAD_SQLITE(reset);
        LOAD_SQLITE(clear_bindings);
        LOAD_SQLITE(exec);
        LOAD_SQLITE(changes);
        #undef LOAD_SQLITE
        return ok;
    }
};

static SqliteApi& sqlite_api() {
    static SqliteApi api;
    return api;
}

static inline int prec_string_to_code(const std::string& s) {
    if (s == "min") return 2;
    if (s == "s") return 1;
    return 0; // ns / None
}

static inline const char* prec_code_to_string(int p) {
    if (p == 2) return "min";
    if (p == 1) return "s";
    return "ns";
}

static inline int prec_floor_code(int p) {
    if (p == 2) return 60;
    if (p == 1) return 1;
    return 0;
}

static std::string sqlite_err(sqlite3* db) {
    auto& api = sqlite_api();
    const char* m = api.errmsg ? api.errmsg(db) : "";
    return m ? std::string(m) : std::string();
}

struct BaseRow {
    bool present = false;
    std::string rel;
    long long l_size = NO_SIZE, l_mtime = NO_TIME;
    int l_prec = 0;
    std::string l_fid;
    long long r_size = NO_SIZE, r_mtime = NO_TIME;
    int r_prec = 0;
    std::string r_fid;
    std::string l_hash, r_hash, last_action;
};

class BaselineReader {
public:
    sqlite3* db = nullptr;
    sqlite3_stmt* st = nullptr;
    bool opened = false;
    bool done = false;
    std::string error;
    void open(const std::string& db_path, const std::string& pair_id,
              const std::string& dll_path) {
        auto& api = sqlite_api();
        if (!api.load(dll_path)) {
            error = "找不到 sqlite3.dll，无法读取 baseline";
            return;
        }
        int rc = api.open_v2(db_path.c_str(), &db, 0x00000001 | 0x00008000, nullptr);
        if (rc != 0) {
            error = "无法打开状态库";
            return;
        }
        api.busy_timeout(db, 5000);
        const char* sql =
            "SELECT rel_path,l_size,l_mtime,l_precision,l_file_id,"
            "r_size,r_mtime,r_precision,r_file_id,l_hash,r_hash,last_action "
            "FROM sync_state WHERE pair_id=? ORDER BY rel_path";
        rc = api.prepare_v2(db, sql, -1, &st, nullptr);
        if (rc != 0) {
            error = sqlite_err(db);
            return;
        }
        api.bind_text(st, 1, pair_id.c_str(), (int)pair_id.size(), nullptr);
        opened = true;
    }
    std::string text_col(int i) {
        auto& api = sqlite_api();
        if (api.column_type(st, i) == 5) return std::string();
        const unsigned char* p = api.column_text(st, i);
        int n = api.column_bytes(st, i);
        return p ? std::string((const char*)p, (size_t)n) : std::string();
    }
    long long int_col(int i) {
        auto& api = sqlite_api();
        if (api.column_type(st, i) == 5) return LLONG_MIN / 4;
        return api.column_int64(st, i);
    }
    long long size_col(int i) {
        auto& api = sqlite_api();
        if (api.column_type(st, i) == 5) return NO_SIZE;
        return api.column_int64(st, i);
    }
    bool next(BaseRow& out) {
        if (!opened || done) return false;
        auto& api = sqlite_api();
        int rc = api.step(st);
        if (rc == 101) { done = true; return false; }
        if (rc != 100) {
            error = sqlite_err(db);
            throw std::runtime_error("读取 baseline 失败：" + error);
        }
        out = BaseRow();
        out.present = true;
        out.rel = text_col(0);
        out.l_size = size_col(1);
        out.l_mtime = int_col(2);
        out.l_prec = prec_string_to_code(text_col(3));
        out.l_fid = text_col(4);
        out.r_size = size_col(5);
        out.r_mtime = int_col(6);
        out.r_prec = prec_string_to_code(text_col(7));
        out.r_fid = text_col(8);
        out.l_hash = text_col(9);
        out.r_hash = text_col(10);
        out.last_action = text_col(11);
        return true;
    }
    void close() {
        auto& api = sqlite_api();
        if (st) { api.finalize(st); st = nullptr; }
        if (db) { api.close_v2(db); db = nullptr; }
        opened = false;
    }
    ~BaselineReader() { close(); }
};

static const long long BASE_NO_TIME = LLONG_MIN / 4;

static inline double eff_tol_code(double tol, int pa, int pb) {
    return std::max(tol, (double)std::max(prec_floor_code(pa), prec_floor_code(pb)));
}
static inline bool times_eq_code(long long a, long long b, int pa, int pb, double tol) {
    if (a == BASE_NO_TIME || b == BASE_NO_TIME) return false;
    return std::fabs((double)a - (double)b) <= eff_tol_code(tol, pa, pb);
}
static inline bool side_changed_code(long long size, long long mtime, int prec,
                                     long long bs, long long bm, int bp, double tol) {
    if (size == NO_SIZE) return bs != NO_SIZE;
    if (bs == NO_SIZE) return true;
    if (size != bs) return true;
    if (mtime == BASE_NO_TIME || bm == BASE_NO_TIME) return false;
    return !times_eq_code(mtime, bm, prec, bp, tol);
}
static inline int newer_or_conflict_code(long long lm, long long rm, int lp, int rp,
                                         double tol) {
    if (lm == BASE_NO_TIME || rm == BASE_NO_TIME) return C_CONFLICT;
    if (times_eq_code(lm, rm, lp, rp, tol)) return C_CONFLICT;
    return lm > rm ? C_LEFT_NEWER : C_RIGHT_NEWER;
}

static int classify_core(long long ls, long long lm, int lp,
                         long long rs, long long rm, int rp,
                         bool has_base, long long bls, long long blm, int blp,
                         long long brs, long long brm, int brp,
                         bool size_mode, double tol) {
    if (ls == NO_SIZE && rs == NO_SIZE) return C_EQUAL;
    if (has_base) {
        bool lch = side_changed_code(ls, lm, lp, bls, blm, blp, tol);
        bool rch = side_changed_code(rs, rm, rp, brs, brm, brp, tol);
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
        return newer_or_conflict_code(lm, rm, lp, rp, tol);
    }
    if (lm == BASE_NO_TIME || rm == BASE_NO_TIME) return C_TIME_UNKNOWN;
    if (times_eq_code(lm, rm, lp, rp, tol)) return ls == rs ? C_EQUAL : C_CONFLICT;
    return lm > rm ? C_LEFT_NEWER : C_RIGHT_NEWER;
}

static std::wstring abs_rel_path(const std::string& root, const std::string& rel) {
    std::wstring wr = to_wide(rel);
    for (auto& c : wr) if (c == L'/') c = L'\\';
    std::wstring base = to_wide(root);
    if (!base.empty() && base.back() != L'\\' && base.back() != L'/') base += L'\\';
    return base + wr;
}

static void write_side_rec(BinWriter& w, bool present, long long size, long long mtime,
                           int prec, const std::string& fid) {
    w.i64(present ? size : NO_SIZE);
    w.i64(present ? mtime : BASE_NO_TIME);
    w.u8((uint8_t)(present ? prec : 0));
    w.str(present ? fid : std::string());
}

static void write_base_rec(BinWriter& w, const BaseRow& b) {
    w.u8(b.present ? 1 : 0);
    write_side_rec(w, b.l_size != NO_SIZE, b.l_size, b.l_mtime, b.l_prec, b.l_fid);
    write_side_rec(w, b.r_size != NO_SIZE, b.r_size, b.r_mtime, b.r_prec, b.r_fid);
    w.str(b.l_hash);
    w.str(b.r_hash);
    w.str(b.last_action);
}

// 统一合并：两侧已排序扫描文件 + 状态库按主键排序的 baseline 三路归并。
// 输出 equal/diff/gone 三个流，等价行与差异行都不会先在 Python 里变成百万对象。
static py::dict merge_plan(
        const std::string& l_path, const std::string& r_path,
        const std::string& db_path, const std::string& pair_id, bool has_base,
        const std::string& diff_path, const std::string& diff_index_path,
        const std::string& equal_path, const std::string& equal_index_path,
        const std::string& gone_path, const std::string& gone_index_path,
        const std::vector<int>& action_table,
        const std::vector<std::string>& filter_exts,
        const std::vector<std::string>& filter_include,
        const std::vector<std::string>& filter_exclude,
        const std::vector<std::string>& pair_include,
        const std::vector<std::string>& pair_exclude,
        long long min_size, long long max_size,
        long long min_age, long long max_age, double filter_now,
        const std::string& mode, double tol,
        const std::string& left_root, const std::string& right_root,
        const std::string& sqlite_dll,
        long long l_count, long long r_count) {
    g_plan_phase.store(2);
    g_plan_done.store(0);
    g_plan_total.store(std::max<long long>(std::max(l_count, r_count), 1));
    std::vector<long long> cat_counts(10, 0);
    std::vector<long long> act_counts(10, 0);
    long long merged = 0, equal_n = 0, equal_dirty_n = 0, diff_n = 0, gone_n = 0, base_n = 0;
    bool size_mode = (mode == "size");
    bool content_mode = (mode == "content");
    auto wildcard = [](const std::string& s, const std::string& p) -> bool {
        // 与 Python fnmatch 常用子集对齐：*、?、[abc]/[!abc]；输入均已小写。
        std::function<bool(size_t,size_t)> go = [&](size_t i, size_t j) -> bool {
            while (j < p.size() && p[j] != '*') {
                if (i >= s.size()) return false;
                if (p[j] == '?') { ++i; ++j; continue; }
                if (p[j] == '[') {
                    size_t k = j + 1;
                    bool neg = k < p.size() && (p[k] == '!' || p[k] == '^');
                    if (neg) ++k;
                    bool hit = false; bool closed = false;
                    while (k < p.size()) {
                        if (p[k] == ']') { closed = true; break; }
                        if (k + 2 < p.size() && p[k+1] == '-' && p[k+2] != ']') {
                            if (s[i] >= p[k] && s[i] <= p[k+2]) hit = true;
                            k += 3;
                        } else {
                            if (s[i] == p[k]) hit = true;
                            ++k;
                        }
                    }
                    if (!closed) { if (s[i] != '[') return false; ++i; ++j; continue; }
                    if (neg) hit = !hit;
                    if (!hit) return false;
                    ++i; j = k + 1; continue;
                }
                if (s[i] != p[j]) return false;
                ++i; ++j;
            }
            if (j == p.size()) return i == s.size();
            while (j < p.size() && p[j] == '*') ++j;
            if (j == p.size()) return true;
            for (size_t k = i; k <= s.size(); ++k)
                if (go(k, j)) return true;
            return false;
        };
        return go(0, 0);
    };
    auto passed_filter = [&](const std::string& rel, long long size, long long mtime) -> bool {
        bool any = !filter_exts.empty() || !filter_include.empty() || !filter_exclude.empty() ||
                   !pair_include.empty() || !pair_exclude.empty() ||
                   min_size || max_size || min_age || max_age;
        if (!any) return true;
        std::string low = rel;
        for (auto& c : low) c = (char)std::tolower((unsigned char)c);
        if (!filter_exts.empty()) {
            size_t dot = low.rfind('.');
            if (dot == std::string::npos) return false;
            std::string ext = low.substr(dot);
            bool hit = false;
            for (const auto& e : filter_exts) if (e == ext) { hit = true; break; }
            if (!hit) return false;
        }
        if (!filter_include.empty()) {
            bool hit = false;
            for (const auto& p : filter_include) if (wildcard(low, p)) { hit = true; break; }
            if (!hit) return false;
        }
        if (!pair_include.empty()) {
            bool hit = false;
            for (const auto& p : pair_include) if (wildcard(low, p)) { hit = true; break; }
            if (!hit) return false;
        }
        for (const auto& p : filter_exclude) if (wildcard(low, p)) return false;
        for (const auto& p : pair_exclude) if (wildcard(low, p)) return false;
        if (min_size && size < min_size) return false;
        if (max_size && size > max_size) return false;
        if (min_age || max_age) {
            if (mtime == BASE_NO_TIME) return false;
            double age = filter_now - (double)mtime;
            if (min_age && age < (double)min_age) return false;
            if (max_age && age > (double)max_age) return false;
        }
        return true;
    };
    BinReader lr(l_path), rr(r_path);
    std::unique_ptr<BaselineReader> base_reader;
    BaseRow cur_base;
    std::string cur_base_rel;
    bool have_base = false;
    try {
        if (has_base) {
            base_reader.reset(new BaselineReader());
            base_reader->open(db_path, pair_id, sqlite_dll);
            if (!base_reader->error.empty()) throw std::runtime_error(base_reader->error);
            base_n = 0;
            have_base = base_reader->next(cur_base);
            if (have_base) { cur_base_rel = cur_base.rel; ++base_n; }
        }
    } catch (...) {
        g_plan_phase.store(0);
        throw;
    }
    BinWriter diffw(diff_path), difxi(diff_index_path);
    BinWriter eqw(equal_path), eqxi(equal_index_path);
    BinWriter gonew(gone_path), gonexi(gone_index_path);
    ScanRec lrec, rrec;
    bool have_l = read_scan_rec(lr, lrec);
    bool have_r = read_scan_rec(rr, rrec);
    try {
        // 三路归并 + 分类是百万文件对比最重的一段：释放 GIL，泵线程才能刷新进度/响应停止。
        {
        py::gil_scoped_release release;
        while (have_l || have_r || have_base) {
            check_cancel();
            long long ls = NO_SIZE, lm = BASE_NO_TIME, rs = NO_SIZE, rm = BASE_NO_TIME;
            int lp = 0, rp = 0;
            std::string rel;
            bool has_l = false, has_r = false;
            // 选出当前最小键（扫描记录和 baseline 三者之一）。
            const std::string* keys[3] = {nullptr, nullptr, nullptr};
            if (have_l) keys[0] = &lrec.rel;
            if (have_r) keys[1] = &rrec.rel;
            if (have_base) keys[2] = &cur_base_rel;
            const std::string* kin = keys[0];
            if (keys[1] && (!kin || *keys[1] < *kin)) kin = keys[1];
            if (keys[2] && (!kin || *keys[2] < *kin)) kin = keys[2];
            if (!kin) throw std::runtime_error("合并内部错误");
            rel = *kin;
            if (have_l && lrec.rel == rel) {
                if (passed_filter(lrec.rel, lrec.size, lrec.mtime)) {
                    has_l = true; ls = lrec.size; lm = lrec.mtime; lp = 1;
                }
                have_l = read_scan_rec(lr, lrec);
            }
            if (have_r && rrec.rel == rel) {
                if (passed_filter(rrec.rel, rrec.size, rrec.mtime)) {
                    has_r = true; rs = rrec.size; rm = rrec.mtime; rp = 1;
                }
                have_r = read_scan_rec(rr, rrec);
            }
            bool base_present = have_base && cur_base_rel == rel;
            BaseRow base;
                if (base_present) {
                    base = cur_base;
                    have_base = base_reader->next(cur_base);
                    if (have_base) { cur_base_rel = cur_base.rel; ++base_n; }
            }
            // 过滤掉的文件按“不存在”处理；baseline 对应行若两侧都不存在，则进入 gone。
            if (!has_l && !has_r) {
                if (base_present) {
                    gonexi.i64(gonew.tell());
                    gonew.str(rel);
                    ++gone_n;
                }
            } else {
                bool lch = has_base && base_present
                    ? side_changed_code(ls, lm, lp, base.l_size, base.l_mtime, base.l_prec, tol)
                    : has_l;
                bool rch = has_base && base_present
                    ? side_changed_code(rs, rm, rp, base.r_size, base.r_mtime, base.r_prec, tol)
                    : has_r;
                int cat = C_EQUAL;
                std::string lhash, rhash, reason;
                bool hashed = false;
                bool need_hash = false;
                if (content_mode) {
                    if (has_l && has_r) {
                        if (!has_base || !base_present) need_hash = true;
                        else if (lch && rch) need_hash = true;
                    }
                }
                int cbase = has_base && base_present ? 1 : 0;
                long long bls = base_present ? base.l_size : NO_SIZE;
                long long blm = base_present ? base.l_mtime : BASE_NO_TIME;
                int blp = base_present ? base.l_prec : 0;
                long long brs = base_present ? base.r_size : NO_SIZE;
                long long brm = base_present ? base.r_mtime : BASE_NO_TIME;
                int brp = base_present ? base.r_prec : 0;
                cat = classify_core(has_l ? ls : NO_SIZE, has_l ? lm : BASE_NO_TIME, lp,
                                    has_r ? rs : NO_SIZE, has_r ? rm : BASE_NO_TIME, rp,
                                    cbase, bls, blm, blp, brs, brm, brp,
                                    size_mode, tol);
                if (!content_mode && cat == C_CONFLICT && has_l && has_r && ls == rs)
                    need_hash = true;
                if (need_hash) {
                    std::string e1, e2;
                    lhash = sha256_file(to_utf8(abs_rel_path(left_root, rel)), e1);
                    rhash = sha256_file(to_utf8(abs_rel_path(right_root, rel)), e2);
                    if (!e1.empty() || !e2.empty()) {
                        cat = C_ERROR; reason = "计算哈希失败";
                        lhash.clear(); rhash.clear(); hashed = false;
                    } else {
                        hashed = true;
                        if (content_mode) {
                            if (lhash == rhash) cat = C_EQUAL;
                            else if (!has_base || !base_present)
                                cat = newer_or_conflict_code(lm, rm, lp, rp, tol);
                            else if (lch && rch) cat = C_CONFLICT;
                            // 有 baseline 且只一边变：classify_core 已给 left/right_newer。
                        } else if (lhash == rhash) {
                            cat = C_EQUAL;
                        }
                    }
                }
                int act = (cat >= 0 && cat < (int)action_table.size())
                    ? action_table[cat] : A_SKIP;
                if (cat == C_EQUAL) {
                    // 只有哈希相等或时间/大小判定相同才走这里；错误不会被当 equal。
                    bool dirty = !has_base || !base_present || lch || rch ||
                                 (content_mode && hashed);
                    eqxi.i64(eqw.tell());
                    eqw.str(rel);
                    // 复用 baseline 的 file id：只在同侧 size/mtime 未变时；否则留空。
                    std::string lfid = (has_l && base_present && !base.l_fid.empty()
                                        && base.l_size == ls && base.l_mtime == lm)
                        ? base.l_fid : std::string();
                    std::string rfid = (has_r && base_present && !base.r_fid.empty()
                                        && base.r_size == rs && base.r_mtime == rm)
                        ? base.r_fid : std::string();
                    write_side_rec(eqw, has_l, ls, lm, lp, lfid);
                    write_side_rec(eqw, has_r, rs, rm, rp, rfid);
                    eqw.u8(dirty ? 1 : 0);
                    ++equal_n;
                    if (dirty) ++equal_dirty_n;
                    ++cat_counts[C_EQUAL];
                    ++act_counts[A_NONE];
                } else {
                    difxi.i64(diffw.tell());
                    diffw.str(rel);
                    diffw.u32((uint32_t)cat);
                    diffw.u32((uint32_t)act);
                    diffw.u8((!has_base || !base_present || lch || rch ||
                              (content_mode && hashed)) ? 1 : 0);
                    write_side_rec(diffw, has_l, ls, lm, lp, std::string());
                    write_side_rec(diffw, has_r, rs, rm, rp, std::string());
                    diffw.str(lhash);
                    diffw.str(rhash);
                    diffw.str(reason);
                    write_base_rec(diffw, base);
                    ++diff_n;
                    if (cat >= 0 && cat < (int)cat_counts.size()) ++cat_counts[cat];
                    if (act >= 0 && act < (int)act_counts.size()) ++act_counts[act];
                }
            }
            ++merged;
            g_plan_done.store(merged);
        }
        diffw.close(); difxi.close();
        eqw.close(); eqxi.close();
        gonew.close(); gonexi.close();
        if (base_reader) base_reader->close();
        g_plan_phase.store(0);
        }
        py::dict out;
        out["merged"] = merged;
        out["equal"] = equal_n;
        out["equal_dirty"] = equal_dirty_n;
        out["diff"] = diff_n;
        out["gone"] = gone_n;
        out["baseline_rows"] = base_n;
        py::list counts, actions;
        for (int i = 0; i < 10; ++i) { counts.append(cat_counts[i]); actions.append(act_counts[i]); }
        out["counts"] = counts;
        out["actions"] = actions;
        return out;
    } catch (...) {
        diffw.close(); difxi.close(); eqw.close(); eqxi.close(); gonew.close(); gonexi.close();
        if (base_reader) base_reader->close();
        g_plan_phase.store(0);
        throw;
    }
}

static bool read_side_bin(BinReader& r, long long& size, long long& mtime,
                          int& prec, std::string& fid) {
    uint8_t p = 0;
    if (!r.i64(size) || !r.i64(mtime) || !r.u8(p) || !r.str(fid)) return false;
    prec = (int)p;
    return true;
}

// equal 行的 baseline 批量写回。只写 dirty=1 的行；一条事务 + 预处理语句，
// 不把 920 万行元组搬进 Python，也不在每条里重新 prepare。
static long long write_equal_baseline(
        const std::string& db_path, const std::string& pair_id,
        const std::string& equal_path, const std::string& now_text,
        const std::string& sqlite_dll, long long total_hint,
        bool plain_insert) {
    auto& api = sqlite_api();
    if (!api.load(sqlite_dll)) throw std::runtime_error("找不到 sqlite3.dll");
    sqlite3* db = nullptr;
    int rc = api.open_v2(db_path.c_str(), &db, 0x00000002 | 0x00008000, nullptr);
    if (rc != 0) throw std::runtime_error("无法打开状态库写 baseline");
    api.busy_timeout(db, 10000);
    api.exec(db, "PRAGMA cache_size=-131072", nullptr, nullptr, nullptr);
    sqlite3_stmt* st = nullptr;
    g_plan_phase.store(3);
    g_plan_done.store(0);
    g_plan_total.store(std::max<long long>(total_hint, 1));
    long long written = 0, seen = 0;
    auto fail = [&](const std::string& msg) {
        if (st) { api.finalize(st); st = nullptr; }
        if (db) { api.close_v2(db); db = nullptr; }
        g_plan_phase.store(0);
        throw std::runtime_error(msg);
    };
    char* emsg = nullptr;
    rc = api.exec(db, "BEGIN IMMEDIATE", nullptr, nullptr, &emsg);
    if (rc != 0) fail("无法开始 baseline 写事务");
    const char* sql = plain_insert
        ? "INSERT OR REPLACE INTO sync_state (pair_id,rel_path,l_size,l_mtime,l_precision,"
          "r_size,r_mtime,r_precision,l_hash,r_hash,last_action,updated_at,"
          "l_file_id,r_file_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)"
        : "INSERT INTO sync_state (pair_id,rel_path,l_size,l_mtime,l_precision,"
          "r_size,r_mtime,r_precision,l_hash,r_hash,last_action,updated_at,"
          "l_file_id,r_file_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
          "ON CONFLICT(pair_id,rel_path) DO UPDATE SET "
          "l_size=excluded.l_size,l_mtime=excluded.l_mtime,"
          "l_precision=excluded.l_precision,r_size=excluded.r_size,"
          "r_mtime=excluded.r_mtime,r_precision=excluded.r_precision,"
          "l_hash=excluded.l_hash,r_hash=excluded.r_hash,"
          "last_action=excluded.last_action,updated_at=excluded.updated_at,"
          "l_file_id=excluded.l_file_id,r_file_id=excluded.r_file_id";
    rc = api.prepare_v2(db, sql, -1, &st, nullptr);
    if (rc != 0) fail("无法准备 baseline 写入语句：" + sqlite_err(db));
    auto bind_text_or_null = [&](int idx, const std::string& s) {
        if (s.empty()) api.bind_null(st, idx);
        else api.bind_text(st, idx, s.data(), (int)s.size(), nullptr);
    };
    try {
        BinReader r(equal_path);
        uint32_t reln = 0;
        std::string rel, lfid, rfid;
        long long ls = NO_SIZE, lm = NO_TIME, rs = NO_SIZE, rm = NO_TIME;
        int lp = 0, rp = 0;
        uint8_t dirty = 0;
        while (true) {
            check_cancel();
            if (!r.u32(reln)) break;
            if (reln > (1u << 30)) fail("equal 临时文件损坏");
            rel.resize(reln);
            if (reln && !r.read(&rel[0], reln)) fail("equal 临时文件损坏");
            if (!read_side_bin(r, ls, lm, lp, lfid)) fail("equal 临时文件损坏");
            if (!read_side_bin(r, rs, rm, rp, rfid)) fail("equal 临时文件损坏");
            if (!r.u8(dirty)) fail("equal 临时文件损坏");
            ++seen;
            if ((seen & 65535) == 0) g_plan_done.store(seen);
            if (!dirty) continue;
            api.reset(st);
            api.clear_bindings(st);
            api.bind_text(st, 1, pair_id.data(), (int)pair_id.size(), nullptr);
            api.bind_text(st, 2, rel.data(), (int)rel.size(), nullptr);
            if (ls == NO_SIZE) api.bind_null(st, 3); else api.bind_int64(st, 3, ls);
            if (lm == NO_TIME || lm == BASE_NO_TIME) api.bind_null(st, 4);
            else api.bind_int64(st, 4, lm);
            bind_text_or_null(5, ls == NO_SIZE ? "" : prec_code_to_string(lp));
            if (rs == NO_SIZE) api.bind_null(st, 6); else api.bind_int64(st, 6, rs);
            if (rm == NO_TIME || rm == BASE_NO_TIME) api.bind_null(st, 7);
            else api.bind_int64(st, 7, rm);
            bind_text_or_null(8, rs == NO_SIZE ? "" : prec_code_to_string(rp));
            api.bind_null(st, 9);
            api.bind_null(st, 10);
            api.bind_text(st, 11, "equal", 5, nullptr);
            api.bind_text(st, 12, now_text.data(), (int)now_text.size(), nullptr);
            bind_text_or_null(13, lfid);
            bind_text_or_null(14, rfid);
            rc = api.step(st);
            if (rc != 101) fail("写 baseline 失败：" + sqlite_err(db));
            ++written;
        }
        rc = api.exec(db, "COMMIT", nullptr, nullptr, &emsg);
        if (rc != 0) fail("提交 baseline 失败：" + sqlite_err(db));
        api.finalize(st);
        api.close_v2(db);
        g_plan_done.store(std::max<long long>(seen, 1));
        g_plan_phase.store(0);
        return written;
    } catch (...) {
        if (db) {
            try { api.exec(db, "ROLLBACK", nullptr, nullptr, nullptr); } catch (...) {}
        }
        if (st) { api.finalize(st); st = nullptr; }
        if (db) { api.close_v2(db); db = nullptr; }
        g_plan_phase.store(0);
        throw;
    }
}

// ---------------------------------------------------------------------------
// 执行端批处理：本地/UNC 的新增、覆盖（先版本化）、删除（移版本目录）。
// 与对比一样不按模式或文件数分路；内存只与一个批次大小有关。
// ---------------------------------------------------------------------------

static std::atomic<long long> g_batch_done{0};
static std::atomic<long long> g_batch_total{0};
static std::atomic<int> g_batch_phase{0};
static std::atomic<long long> g_batch_copied{0};
static std::atomic<long long> g_batch_bytes{0};
static std::atomic<long long> g_batch_failed{0};
static std::atomic<long long> g_batch_deleted{0};
static std::atomic<long long> g_batch_versioned{0};
static const std::string g_version_dir = ".transfer_versions";

static std::wstring rel_to_wide(const std::string& rel) {
    std::wstring w = to_wide(rel);
    for (auto& c : w) if (c == L'/') c = L'\\';
    return w;
}

static std::wstring version_target(const std::string& root, const std::string& stamp,
                                   const std::string& rel, int n,
                                   const std::string& naming,
                                   const std::string& version_dir) {
    std::wstring base = to_wide(root);
    while (!base.empty() && (base.back() == L'\\' || base.back() == L'/')) base.pop_back();
    std::wstring vroot = base + L"\\" + to_wide(version_dir) + L"\\";
    std::wstring wr = rel_to_wide(rel);
    if (naming == "replace") {
        std::wstring target = vroot + wr;
        if (n > 0) target += L"-" + std::to_wstring(n);
        return target;
    }
    if (naming == "time_file") {
        size_t slash = wr.find_last_of(L"\\/");
        size_t start = slash == std::wstring::npos ? 0 : slash + 1;
        size_t dot = wr.rfind(L'.');
        std::wstring target;
        if (dot != std::wstring::npos && dot > start) {
            target = vroot + wr + L" " + to_wide(stamp) + wr.substr(dot);
        } else {
            target = vroot + wr + L" " + to_wide(stamp);
        }
        if (n > 0) target += L"-" + std::to_wstring(n);
        return target;
    }
    std::wstring target = vroot + to_wide(stamp) + L"\\" + wr;
    if (n > 0) target += L"-" + std::to_wstring(n);
    return target;
}

static std::string version_rel(const std::string& stamp, const std::string& rel, int n,
                               const std::string& naming,
                               const std::string& version_dir) {
    std::string suffix = n > 0 ? "-" + std::to_string(n) : "";
    if (naming == "replace") {
        return version_dir + "/" + rel + suffix;
    }
    if (naming == "time_file") {
        size_t slash = rel.find_last_of('/');
        size_t start = slash == std::string::npos ? 0 : slash + 1;
        size_t dot = rel.rfind('.');
        if (dot != std::string::npos && dot > start) {
            return version_dir + "/" + rel + " " + stamp +
                   rel.substr(dot) + suffix;
        }
        return version_dir + "/" + rel + " " + stamp + suffix;
    }
    return version_dir + "/" + stamp + "/" + rel + suffix;
}

static bool ensure_dir_w(const std::wstring& d) {
    if (d.empty()) return true;
    DWORD attr = GetFileAttributesW(d.c_str());
    if (attr != INVALID_FILE_ATTRIBUTES) {
        return (attr & FILE_ATTRIBUTE_DIRECTORY) != 0;
    }
    size_t pos = d.find_last_of(L"\\/");
    if (pos != std::wstring::npos && pos > 0) {
        std::wstring parent = d.substr(0, pos);
        if (parent.size() == 2 && parent[1] == L':') { /* drive root already exists */ }
        else if (!ensure_dir_w(parent)) return false;
    }
    if (CreateDirectoryW(d.c_str(), nullptr)) return true;
    return GetLastError() == ERROR_ALREADY_EXISTS;
}

static bool ensure_parent_dir(const std::wstring& path) {
    size_t pos = path.find_last_of(L"\\/");
    if (pos == std::wstring::npos) return true;
    return ensure_dir_w(path.substr(0, pos));
}

static bool move_to_version_file(const std::string& root, const std::string& rel,
                                 const std::string& stamp, std::string& out_rel,
                                 std::string& err, bool parents_ready = false,
                                 const std::string& naming = "time_folder",
                                 const std::string& version_dir = g_version_dir) {
    std::wstring src = to_wide(root);
    while (!src.empty() && (src.back() == L'\\' || src.back() == L'/')) src.pop_back();
    src += L"\\" + rel_to_wide(rel);
    for (int n = 0; n < 1000; ++n) {
        std::wstring vdst = version_target(root, stamp, rel, n, naming, version_dir);
        if (!parents_ready && !ensure_parent_dir(vdst)) {
            err = "无法创建版本目录";
            return false;
        }
        if (MoveFileExW(src.c_str(), vdst.c_str(), 0)) {
            out_rel = version_rel(stamp, rel, n, naming, version_dir);
            return true;
        }
        DWORD e = GetLastError();
        if (e == ERROR_ALREADY_EXISTS || e == ERROR_FILE_EXISTS) continue;
        err = "移入版本目录失败（错误码 " + std::to_string(e) + "）";
        return false;
    }
    err = "版本目录里同名文件太多";
    return false;
}

static bool recycle_file_w(const std::wstring& src) {
    std::wstring from = src;
    from.push_back(L'\0');
    from.push_back(L'\0');
    SHFILEOPSTRUCTW op{};
    op.wFunc = FO_DELETE;
    op.pFrom = from.c_str();
    op.fFlags = FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_NOERRORUI |
                FOF_SILENT | FOF_NOCONFIRMMKDIR;
    int r = SHFileOperationW(&op);
    return r == 0 && !op.fAnyOperationsAborted &&
           GetFileAttributesW(src.c_str()) == INVALID_FILE_ATTRIBUTES;
}

static bool dispose_file(const std::string& root, const std::string& rel,
                         const std::string& stamp, std::string& out_rel,
                         std::string& err, bool parents_ready,
                         const std::string& naming, const std::string& mode,
                         const std::string& version_dir) {
    std::wstring src = to_wide(root);
    while (!src.empty() && (src.back() == L'\\' || src.back() == L'/')) src.pop_back();
    src += L"\\" + rel_to_wide(rel);
    if (mode == "permanent") {
        if (DeleteFileW(src.c_str())) {
            out_rel.clear();
            return true;
        }
        err = "永久删除失败（错误码 " + std::to_string(GetLastError()) + "）";
        return false;
    }
    if (mode == "recycle" && root.size() >= 3 && root[1] == ':') {
        std::wstring droot = to_wide(root.substr(0, 3));
        UINT dt = GetDriveTypeW(droot.c_str());
        if (dt == DRIVE_FIXED || dt == DRIVE_REMOVABLE) {
            if (recycle_file_w(src)) {
                out_rel.clear();
                return true;
            }
        }
    }
    // UNC / FTP 或回收站失败：保留数据，回退到版本目录（失败安全）。
    return move_to_version_file(root, rel, stamp, out_rel, err,
                                parents_ready, naming, version_dir);
}

static DWORD CALLBACK copy_progress_cb(LARGE_INTEGER, LARGE_INTEGER, LARGE_INTEGER,
                                       LARGE_INTEGER, DWORD, DWORD, HANDLE, HANDLE,
                                       LPVOID) {
    return cancel_requested() ? PROGRESS_CANCEL : PROGRESS_CONTINUE;
}

using CopyTask = std::tuple<std::string,std::string,std::string,std::string,
                            long long,long long,bool,long long,long long,double>;
using CopyResult = std::tuple<int,long long,long long,std::string,std::string,std::string>;

static std::vector<CopyResult> copy_local_batch(
        const std::vector<CopyTask>& tasks, int workers,
        const std::string& tmp_tag, const std::string& stamp,
        const std::string& naming = "time_folder",
        const std::string& mode = "version",
        const std::string& version_dir = g_version_dir) {
    size_t n = tasks.size();
    std::vector<CopyResult> out(n, std::make_tuple(3, 0LL, 0LL, std::string(),
                                                   std::string(), std::string("未执行")));
    if (!n) return out;
    g_batch_done.store(0);
    g_batch_total.store((long long)n);
    g_batch_phase.store(4);
    g_batch_copied.store(0); g_batch_bytes.store(0); g_batch_failed.store(0);
    g_batch_deleted.store(0); g_batch_versioned.store(0);
    {
        // 目录只建一次；后面每个文件只做复制/改名，避免每文件重复 stat 父目录。
        std::unordered_set<std::wstring> dirs;
        for (const auto& t : tasks) {
            std::wstring dst = to_wide(std::get<1>(t));
            size_t p = dst.find_last_of(L"\\/");
            if (p != std::wstring::npos) dirs.insert(dst.substr(0, p));
            if (mode == "version" && std::get<6>(t)) {
                std::wstring v = version_target(std::get<2>(t), stamp,
                                                std::get<3>(t), 0, naming, version_dir);
                size_t q = v.find_last_of(L"\\/");
                if (q != std::wstring::npos) dirs.insert(v.substr(0, q));
            }
        }
        for (const auto& d : dirs) ensure_dir_w(d);
    }
    std::atomic<size_t> next{0};
    std::atomic<unsigned long long> seq{1};
    int nth = std::max(1, std::min((int)workers, (int)n));
    auto run = [&]() {
        for (;;) {
            size_t i = next.fetch_add(1);
            if (i >= n) break;
            if (cancel_requested()) {
                out[i] = std::make_tuple(5, 0LL, 0LL, std::string(), std::string(), "已停止");
                continue;
            }
            const std::string& src_s = std::get<0>(tasks[i]);
            const std::string& dst_s = std::get<1>(tasks[i]);
            const std::string& dst_root = std::get<2>(tasks[i]);
            const std::string& rel = std::get<3>(tasks[i]);
            long long exp_ssize = std::get<4>(tasks[i]);
            long long exp_smtime = std::get<5>(tasks[i]);
            bool overwrite = std::get<6>(tasks[i]);
            long long exp_dsize = std::get<7>(tasks[i]);
            long long exp_dmtime = std::get<8>(tasks[i]);
            double tol = std::get<9>(tasks[i]);
            std::wstring src = to_wide(src_s), dst = to_wide(dst_s);
            long long s_size = 0, s_mtime = 0;
            if (!file_meta(src, s_size, s_mtime) || s_size != exp_ssize ||
                s_mtime != exp_smtime) {
                out[i] = std::make_tuple(1, 0LL, 0LL, std::string(), std::string(),
                                         "对比后源文件已变化");
                g_batch_done.fetch_add(1);
                continue;
            }
            long long d_size = 0, d_mtime = 0;
            bool d_exists = file_meta(dst, d_size, d_mtime);
            if (overwrite) {
                if (!d_exists || (exp_dsize >= 0 && (d_size != exp_dsize ||
                    std::fabs((double)d_mtime - (double)exp_dmtime) >
                    std::max(tol, 1.0)))) {
                    out[i] = std::make_tuple(2, 0LL, 0LL, std::string(), std::string(),
                                             "对比后目标文件已变化");
                    g_batch_done.fetch_add(1);
                    continue;
                }
            } else if (d_exists) {
                out[i] = std::make_tuple(2, 0LL, 0LL, std::string(), std::string(),
                                         "对比后目标文件已出现");
                g_batch_done.fetch_add(1);
                continue;
            }
            std::string vrel, verr;
            if (overwrite) {
                if (!dispose_file(dst_root, rel, stamp, vrel, verr,
                                  true, naming, mode, version_dir)) {
                    out[i] = std::make_tuple(cancel_requested() ? 5 : 3, 0LL, 0LL,
                                             std::string(), std::string(), verr);
                    g_batch_done.fetch_add(1);
                    continue;
                }
            }
            bool copied = false;
            std::wstring tmp;
            for (int attempt = 0; attempt < 20 && !copied; ++attempt) {
                unsigned long long id = seq.fetch_add(1);
                tmp = dst + L"." + to_wide(tmp_tag) + L"-" +
                      std::to_wstring(GetCurrentProcessId()) + L"-" +
                      std::to_wstring(id);
                if (GetFileAttributesW(tmp.c_str()) != INVALID_FILE_ATTRIBUTES) continue;
                if (CopyFileExW(src.c_str(), tmp.c_str(), copy_progress_cb, nullptr,
                                nullptr, COPY_FILE_FAIL_IF_EXISTS)) {
                    copied = true;
                } else {
                    DeleteFileW(tmp.c_str());
                    if (cancel_requested()) {
                        out[i] = std::make_tuple(5, 0LL, 0LL, std::string(), vrel, "已停止");
                    } else {
                        out[i] = std::make_tuple(3, 0LL, 0LL, std::string(), vrel,
                            "复制失败（错误码 " + std::to_string(GetLastError()) + "）");
                    }
                    break;
                }
            }
            if (!copied) {
                if (std::get<0>(out[i]) == 3)
                    out[i] = std::make_tuple(3, 0LL, 0LL, std::string(), vrel,
                                             "无法创建临时复制文件");
                g_batch_done.fetch_add(1);
                continue;
            }
            long long t_size = 0, t_mtime = 0;
            if (!file_meta(tmp, t_size, t_mtime) || t_size != exp_ssize) {
                DeleteFileW(tmp.c_str());
                out[i] = std::make_tuple(4, 0LL, 0LL, std::string(), vrel,
                                         "复制字节数校验失败");
                g_batch_done.fetch_add(1);
                continue;
            }
            long long s2_size = 0, s2_mtime = 0;
            if (!file_meta(src, s2_size, s2_mtime) || s2_size != exp_ssize ||
                s2_mtime != exp_smtime) {
                DeleteFileW(tmp.c_str());
                out[i] = std::make_tuple(1, 0LL, 0LL, std::string(), vrel,
                                         "复制过程中源文件已变化");
                g_batch_done.fetch_add(1);
                continue;
            }
            if (!MoveFileExW(tmp.c_str(), dst.c_str(), 0)) {
                DWORD e = GetLastError();
                DeleteFileW(tmp.c_str());
                int code = file_meta(dst, d_size, d_mtime) ? 2 : 3;
                out[i] = std::make_tuple(code, 0LL, 0LL, std::string(), vrel,
                    "提交目标文件失败（错误码 " + std::to_string(e) + "）");
                g_batch_done.fetch_add(1);
                continue;
            }
            long long out_size = 0, out_mtime = 0;
            if (!file_meta(dst, out_size, out_mtime) || out_size != exp_ssize) {
                out[i] = std::make_tuple(4, 0LL, 0LL, std::string(), vrel,
                                         "写入后校验失败");
                g_batch_done.fetch_add(1);
                continue;
            }
            out[i] = std::make_tuple(0, out_size, out_mtime, file_id_str(dst), vrel, "");
            g_batch_copied.fetch_add(1);
            g_batch_bytes.fetch_add(out_size);
            g_batch_done.fetch_add(1);
        }
    };
    std::vector<std::thread> ths;
    {
        py::gil_scoped_release release;
        for (int t = 0; t < nth; ++t) ths.emplace_back(run);
        for (auto& t : ths) t.join();
    }
    g_batch_phase.store(0);
    return out;
}

using DeleteTask = std::tuple<std::string,std::string,std::string,long long,long long,double>;
using DeleteResult = std::tuple<int,std::string,std::string>;

static std::vector<DeleteResult> move_to_version_batch(
        const std::vector<DeleteTask>& tasks, int workers, const std::string& stamp,
        const std::string& naming = "time_folder",
        const std::string& mode = "version",
        const std::string& version_dir = g_version_dir) {
    size_t n = tasks.size();
    std::vector<DeleteResult> out(n, std::make_tuple(3, std::string(), std::string("未执行")));
    if (!n) return out;
    g_batch_done.store(0);
    g_batch_total.store((long long)n);
    g_batch_phase.store(5);
    g_batch_copied.store(0); g_batch_bytes.store(0); g_batch_failed.store(0);
    g_batch_deleted.store(0); g_batch_versioned.store(0);
    {
        std::unordered_set<std::wstring> dirs;
        for (const auto& t : tasks) {
            if (mode == "version") {
                std::wstring v = version_target(std::get<1>(t), stamp,
                                                std::get<2>(t), 0, naming, version_dir);
                size_t q = v.find_last_of(L"\\/");
                if (q != std::wstring::npos) dirs.insert(v.substr(0, q));
            }
        }
        for (const auto& d : dirs) ensure_dir_w(d);
    }
    std::atomic<size_t> next{0};
    int nth = std::max(1, std::min((int)workers, (int)n));
    auto run = [&]() {
        for (;;) {
            size_t i = next.fetch_add(1);
            if (i >= n) break;
            if (cancel_requested()) {
                out[i] = std::make_tuple(5, std::string(), "已停止");
                continue;
            }
            const std::string& src_s = std::get<0>(tasks[i]);
            const std::string& root = std::get<1>(tasks[i]);
            const std::string& rel = std::get<2>(tasks[i]);
            long long exp_size = std::get<3>(tasks[i]);
            long long exp_mtime = std::get<4>(tasks[i]);
            double tol = std::get<5>(tasks[i]);
            long long s_size = 0, s_mtime = 0;
            std::wstring src = to_wide(src_s);
            if (!file_meta(src, s_size, s_mtime)) {
                out[i] = std::make_tuple(2, std::string(), "目标文件已经不存在");
                g_batch_done.fetch_add(1);
                continue;
            }
            if (s_size != exp_size ||
                std::fabs((double)s_mtime - (double)exp_mtime) > std::max(tol, 1.0)) {
                out[i] = std::make_tuple(1, std::string(), "对比后文件已变化");
                g_batch_done.fetch_add(1);
                continue;
            }
            std::string vrel, err;
            if (!dispose_file(root, rel, stamp, vrel, err, true, naming, mode,
                              version_dir)) {
                out[i] = std::make_tuple(cancel_requested() ? 5 : 3, std::string(), err);
            } else {
                out[i] = std::make_tuple(0, vrel, std::string());
                g_batch_deleted.fetch_add(1);
                g_batch_versioned.fetch_add(1);
            }
            g_batch_done.fetch_add(1);
        }
    };
    std::vector<std::thread> ths;
    {
        py::gil_scoped_release release;
        for (int t = 0; t < nth; ++t) ths.emplace_back(run);
        for (auto& t : ths) t.join();
    }
    g_batch_phase.store(0);
    return out;
}

using OverwriteTask = std::tuple<std::string,std::string,std::string,std::string,
                                 long long,long long,long long,long long,double>;

// 覆盖前先把旧目标移入版本目录。验证两端后顺序改名（Windows 上并发改名会严重退化），
// 复制仍在下一步并发进行。
static std::vector<DeleteResult> prepare_overwrite_batch(
        const std::vector<OverwriteTask>& tasks, const std::string& stamp,
        const std::string& naming = "time_folder",
        const std::string& mode = "version",
        const std::string& version_dir = g_version_dir) {
    size_t n = tasks.size();
    std::vector<DeleteResult> out(n, std::make_tuple(3, std::string(), std::string("未执行")));
    if (!n) return out;
    g_batch_done.store(0);
    g_batch_total.store((long long)n);
    g_batch_phase.store(4);
    g_batch_copied.store(0); g_batch_bytes.store(0); g_batch_failed.store(0);
    g_batch_deleted.store(0); g_batch_versioned.store(0);
    {
        std::unordered_set<std::wstring> dirs;
        for (const auto& t : tasks) {
            if (mode == "version") {
                std::wstring v = version_target(std::get<2>(t), stamp,
                                                std::get<3>(t), 0, naming, version_dir);
                size_t q = v.find_last_of(L"\\/");
                if (q != std::wstring::npos) dirs.insert(v.substr(0, q));
            }
        }
        for (const auto& d : dirs) ensure_dir_w(d);
    }
    for (size_t i = 0; i < n; ++i) {
        if (cancel_requested()) {
            out[i] = std::make_tuple(5, std::string(), "已停止");
            continue;
        }
        const std::string& src_s = std::get<0>(tasks[i]);
        const std::string& dst_s = std::get<1>(tasks[i]);
        const std::string& root = std::get<2>(tasks[i]);
        const std::string& rel = std::get<3>(tasks[i]);
        long long exp_ss = std::get<4>(tasks[i]), exp_sm = std::get<5>(tasks[i]);
        long long exp_ds = std::get<6>(tasks[i]), exp_dm = std::get<7>(tasks[i]);
        double tol = std::get<8>(tasks[i]);
        long long ss = 0, sm = 0, ds = 0, dm = 0;
        if (!file_meta(to_wide(src_s), ss, sm) || ss != exp_ss || sm != exp_sm) {
            out[i] = std::make_tuple(1, std::string(), "对比后源文件已变化");
            g_batch_done.fetch_add(1);
            continue;
        }
        if (!file_meta(to_wide(dst_s), ds, dm) || ds != exp_ds ||
            std::fabs((double)dm - (double)exp_dm) > std::max(tol, 1.0)) {
            out[i] = std::make_tuple(2, std::string(), "对比后目标文件已变化");
            g_batch_done.fetch_add(1);
            continue;
        }
        std::string vrel, err;
        if (!dispose_file(root, rel, stamp, vrel, err, true, naming, mode,
                          version_dir)) {
            out[i] = std::make_tuple(cancel_requested() ? 5 : 3, std::string(), err);
        } else {
            out[i] = std::make_tuple(0, vrel, std::string());
            g_batch_versioned.fetch_add(1);
        }
        g_batch_done.fetch_add(1);
    }
    g_batch_phase.store(0);
    return out;
}

static std::string dated_rel_cpp(const std::string& rel, const std::string& day, int n) {
    size_t slash = rel.rfind('/');
    std::string head = slash == std::string::npos ? std::string() : rel.substr(0, slash + 1);
    std::string base = slash == std::string::npos ? rel : rel.substr(slash + 1);
    std::string suffix = n > 0 ? ("_" + std::to_string(n)) : std::string();
    size_t dot = base.rfind('.');
    if (dot != std::string::npos && dot != 0) {
        return head + base.substr(0, dot) + "_" + day + suffix + base.substr(dot);
    }
    return head + base + "_" + day + suffix;
}

using DatedTask = std::tuple<std::string,std::string,std::string,long long,long long,std::string>;
using DatedResult = std::tuple<int,std::string,long long,long long,std::string,std::string>;

// 备份日期副本：不碰右端原文件，把左端内容写到 `原名_YYYYMMDD.扩展名`。
// 同名且 size/mtime 与源一致视为已存在（不重复生成）；不同则继续加 _1、_2。
static std::vector<DatedResult> copy_dated_batch(
        const std::vector<DatedTask>& tasks, int workers, const std::string& tmp_tag) {
    size_t n = tasks.size();
    std::vector<DatedResult> out(n, std::make_tuple(3, std::string(), 0LL, 0LL,
                                                    std::string(), std::string("未执行")));
    if (!n) return out;
    g_batch_done.store(0);
    g_batch_total.store((long long)n);
    g_batch_phase.store(4);
    g_batch_copied.store(0); g_batch_bytes.store(0); g_batch_failed.store(0);
    g_batch_deleted.store(0); g_batch_versioned.store(0);
    {
        std::unordered_set<std::wstring> dirs;
        for (const auto& t : tasks) {
            std::wstring root = to_wide(std::get<1>(t));
            while (!root.empty() && (root.back() == L'\\' || root.back() == L'/')) root.pop_back();
            std::wstring dst = root + L"\\" + rel_to_wide(dated_rel_cpp(
                std::get<2>(t), std::get<5>(t), 0));
            size_t q = dst.find_last_of(L"\\/");
            if (q != std::wstring::npos) dirs.insert(dst.substr(0, q));
        }
        for (const auto& d : dirs) ensure_dir_w(d);
    }
    std::atomic<size_t> next{0};
    std::atomic<unsigned long long> seq{1};
    int nth = std::max(1, std::min((int)workers, (int)n));
    auto run = [&]() {
        for (;;) {
            size_t i = next.fetch_add(1);
            if (i >= n) break;
            if (cancel_requested()) {
                out[i] = std::make_tuple(5, std::string(), 0LL, 0LL, std::string(), "已停止");
                continue;
            }
            const std::string& src_s = std::get<0>(tasks[i]);
            const std::string& root = std::get<1>(tasks[i]);
            const std::string& rel = std::get<2>(tasks[i]);
            long long exp_size = std::get<3>(tasks[i]);
            long long exp_mtime = std::get<4>(tasks[i]);
            const std::string& day = std::get<5>(tasks[i]);
            std::wstring src = to_wide(src_s);
            long long ss = 0, sm = 0;
            if (!file_meta(src, ss, sm) || ss != exp_size || sm != exp_mtime) {
                out[i] = std::make_tuple(1, std::string(), 0LL, 0LL, std::string(),
                                         "对比后源文件已变化");
                g_batch_done.fetch_add(1);
                continue;
            }
            std::wstring root_w = to_wide(root);
            while (!root_w.empty() && (root_w.back() == L'\\' || root_w.back() == L'/'))
                root_w.pop_back();
            bool done = false;
            for (int k = 0; k < 1000; ++k) {
                std::string cand_rel = dated_rel_cpp(rel, day, k);
                std::wstring dst = root_w + L"\\" + rel_to_wide(cand_rel);
                long long ds = 0, dm = 0;
                if (file_meta(dst, ds, dm)) {
                    if (ds == exp_size && dm == exp_mtime) {
                        out[i] = std::make_tuple(6, cand_rel, ds, dm,
                                                 file_id_str(dst), "");
                        done = true;
                        break;
                    }
                    continue;
                }
                if (cancel_requested()) {
                    out[i] = std::make_tuple(5, std::string(), 0LL, 0LL, std::string(),
                                             "已停止");
                    done = true;
                    break;
                }
                std::wstring tmp;
                bool copied = false;
                for (int attempt = 0; attempt < 20 && !copied; ++attempt) {
                    unsigned long long id = seq.fetch_add(1);
                    tmp = dst + L"." + to_wide(tmp_tag) + L"-" +
                          std::to_wstring(GetCurrentProcessId()) + L"-" +
                          std::to_wstring(id);
                    if (GetFileAttributesW(tmp.c_str()) != INVALID_FILE_ATTRIBUTES) continue;
                    if (CopyFileExW(src.c_str(), tmp.c_str(), copy_progress_cb, nullptr,
                                    nullptr, COPY_FILE_FAIL_IF_EXISTS)) copied = true;
                    else {
                        DWORD e = GetLastError();
                        DeleteFileW(tmp.c_str());
                        if (cancel_requested()) {
                            out[i] = std::make_tuple(5, std::string(), 0LL, 0LL,
                                                     std::string(), "已停止");
                        } else {
                            out[i] = std::make_tuple(3, std::string(), 0LL, 0LL,
                                std::string(), "复制日期副本失败（错误码 " +
                                               std::to_string(e) + "）");
                        }
                        done = true;
                        break;
                    }
                }
                if (done) break;
                if (!copied) {
                    out[i] = std::make_tuple(3, std::string(), 0LL, 0LL, std::string(),
                                             "无法创建日期副本临时文件");
                    done = true;
                    break;
                }
                long long ts = 0, tm = 0;
                if (!file_meta(tmp, ts, tm) || ts != exp_size) {
                    DeleteFileW(tmp.c_str());
                    out[i] = std::make_tuple(4, cand_rel, 0LL, 0LL, std::string(),
                                             "日期副本字节数校验失败");
                    done = true;
                    break;
                }
                long long ss2 = 0, sm2 = 0;
                if (!file_meta(src, ss2, sm2) || ss2 != exp_size || sm2 != exp_mtime) {
                    DeleteFileW(tmp.c_str());
                    out[i] = std::make_tuple(1, cand_rel, 0LL, 0LL, std::string(),
                                             "复制过程中源文件已变化");
                    done = true;
                    break;
                }
                if (!MoveFileExW(tmp.c_str(), dst.c_str(), 0)) {
                    DWORD e = GetLastError();
                    DeleteFileW(tmp.c_str());
                    if (e == ERROR_ALREADY_EXISTS || e == ERROR_FILE_EXISTS) continue;
                    out[i] = std::make_tuple(3, cand_rel, 0LL, 0LL, std::string(),
                        "提交日期副本失败（错误码 " + std::to_string(e) + "）");
                    done = true;
                    break;
                }
                long long osz = 0, omt = 0;
                if (!file_meta(dst, osz, omt) || osz != exp_size) {
                    out[i] = std::make_tuple(4, cand_rel, 0LL, 0LL, std::string(),
                                             "写入日期副本后校验失败");
                    done = true;
                    break;
                }
                out[i] = std::make_tuple(0, cand_rel, osz, omt, file_id_str(dst), "");
                g_batch_copied.fetch_add(1);
                g_batch_bytes.fetch_add(osz);
                done = true;
                break;
            }
            if (!done) {
                out[i] = std::make_tuple(3, std::string(), 0LL, 0LL, std::string(),
                                         "日期副本重名太多");
            }
            g_batch_done.fetch_add(1);
        }
    };
    std::vector<std::thread> ths;
    {
        py::gil_scoped_release release;
        for (int t = 0; t < nth; ++t) ths.emplace_back(run);
        for (auto& t : ths) t.join();
    }
    g_batch_phase.store(0);
    return out;
}
#endif

PYBIND11_MODULE(sync_native, m) {
    m.doc() = "transfer sync native hot path (classification only)";
    m.def("classify_batch", &classify_batch, "classify + action for scanned files");
    m.attr("NO_SIZE") = NO_SIZE;
    m.attr("NO_TIME") = NO_TIME;
#ifdef _WIN32
    m.def("scan_local", &scan_local, "native local/UNC directory scan",
          py::arg("root"), py::arg("workers"), py::arg("version_dir"),
          py::arg("tmp_tag"), py::arg("part_suffix"),
          py::arg("out_path") = std::string(),
          py::arg("collect_limit") = (size_t)0,
          py::arg("scan_slot") = 0);
    m.def("scan_status", [](int slot) {
        slot = std::max(0, std::min(slot, 1));
        return std::make_tuple(g_scan_files[slot].load(), g_scan_bytes[slot].load());
    }, "current native scan progress (files, bytes)", py::arg("slot") = 0);
    m.def("copy_new_files", &copy_new_files,
          "batch copy new local files (no overwrite, no versioning)");
    m.def("sort_scan", &sort_scan, "external sort of scan binary",
          py::arg("in_path"), py::arg("out_path"),
          py::arg("run_limit") = (size_t)500000,
          py::arg("expected_count") = 0LL, py::arg("sort_slot") = 0);
    m.def("sort_status", [](int slot) {
        slot = std::max(0, std::min(slot, 1));
        return std::make_tuple(g_sort_done[slot].load(), g_sort_total[slot].load(),
                               g_sort_phase[slot].load());
    }, "current external sort progress (done,total,phase)", py::arg("slot") = 0);
    m.def("nonempty_dirs", &nonempty_dirs,
          "directories that contain at least one file below them");
    m.def("merge_plan", &merge_plan, "stream merge scan + SQLite baseline into plan files",
          py::arg("l_path"), py::arg("r_path"),
          py::arg("db_path"), py::arg("pair_id"), py::arg("has_base"),
          py::arg("diff_path"), py::arg("diff_index_path"),
          py::arg("equal_path"), py::arg("equal_index_path"),
          py::arg("gone_path"), py::arg("gone_index_path"),
          py::arg("action_table"),
          py::arg("filter_exts"), py::arg("filter_include"), py::arg("filter_exclude"),
          py::arg("pair_include"), py::arg("pair_exclude"),
          py::arg("min_size"), py::arg("max_size"),
          py::arg("min_age"), py::arg("max_age"), py::arg("filter_now"),
          py::arg("mode"), py::arg("tol"),
          py::arg("left_root"), py::arg("right_root"), py::arg("sqlite_dll"),
          py::arg("l_count"), py::arg("r_count"));
    m.def("write_equal_baseline", &write_equal_baseline,
          "bulk upsert dirty equal rows from compact plan file",
          py::arg("db_path"), py::arg("pair_id"), py::arg("equal_path"),
          py::arg("now_text"), py::arg("sqlite_dll"),
          py::arg("total_hint") = 0LL, py::arg("plain_insert") = false);
    m.def("copy_local_batch", &copy_local_batch,
          "batch local copy including overwrite + version move",
          py::arg("tasks"), py::arg("workers"), py::arg("tmp_tag"),
          py::arg("stamp"), py::arg("naming") = "time_folder",
          py::arg("mode") = "version",
          py::arg("version_dir") = g_version_dir);
    m.def("move_to_version_batch", &move_to_version_batch,
          "batch move local files into the version directory",
          py::arg("tasks"), py::arg("workers"), py::arg("stamp"),
          py::arg("naming") = "time_folder",
          py::arg("mode") = "version",
          py::arg("version_dir") = g_version_dir);
    m.def("prepare_overwrite_batch", &prepare_overwrite_batch,
          "validate both sides then move existing targets into version dir",
          py::arg("tasks"), py::arg("stamp"),
          py::arg("naming") = "time_folder",
          py::arg("mode") = "version",
          py::arg("version_dir") = g_version_dir);
    m.def("copy_dated_batch", &copy_dated_batch,
          "backup dated copies (leave right original untouched)",
          py::arg("tasks"), py::arg("workers"), py::arg("tmp_tag"));
    m.def("batch_status", []() {
        return std::make_tuple(g_batch_done.load(), g_batch_total.load(),
                               g_batch_phase.load(), g_batch_copied.load(),
                               g_batch_bytes.load(), g_batch_failed.load(),
                               g_batch_deleted.load(), g_batch_versioned.load());
    }, "batch execute progress (done,total,phase,copied,bytes,failed,deleted,versioned)");
    m.def("plan_status", []() {
        return std::make_tuple(g_plan_done.load(), g_plan_total.load(),
                               g_plan_phase.load());
    }, "stream plan progress (done, total, phase)");
    m.def("request_cancel", [](bool v) { g_cancel.store(v); });
    m.def("reset_cancel", []() { g_cancel.store(false); });
#endif
}
