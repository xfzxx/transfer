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
#include <mutex>
#include <string>
#include <thread>
#include <tuple>
#include <vector>
#ifdef _WIN32
#define NOMINMAX
#include <windows.h>
#endif

namespace py = pybind11;

static const long long NO_SIZE = -1;
static const long long NO_TIME = LLONG_MIN / 4;
static std::atomic<long long> g_scan_files{0};
static std::atomic<long long> g_scan_bytes{0};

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
           size_t collect_limit = 0) {
    std::vector<std::tuple<std::string, long long, long long>> files;
    std::vector<std::string> dirs;
    std::vector<std::tuple<std::string, std::string>> errors;
    long long reserved = 0, links = 0, file_count = 0;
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
                g_scan_files.fetch_add((long long)lfiles.size());
                g_scan_bytes.fetch_add(lbytes);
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
    int nth = std::max(1, std::min(workers, 8));
    g_scan_files.store(0);
    g_scan_bytes.store(0);
    std::vector<std::thread> ths;
    {
        // 原生扫描可能跑几秒到几分钟；释放 GIL，主线程才能刷新界面/响应停止按钮。
        py::gil_scoped_release release;
        for (int t = 0; t < nth; ++t) ths.emplace_back(worker);
        for (auto& t : ths) t.join();
    }
    if (out.is_open()) out.close();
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
          py::arg("collect_limit") = (size_t)0);
    m.def("scan_status", []() {
        return std::make_tuple(g_scan_files.load(), g_scan_bytes.load());
    }, "current native scan progress (files, bytes)");
    m.def("copy_new_files", &copy_new_files,
          "batch copy new local files (no overwrite, no versioning)");
#endif
}
