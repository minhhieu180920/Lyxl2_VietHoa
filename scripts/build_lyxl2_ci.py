# -*- coding: utf-8 -*-
"""
Build script for Lyxl2 (Linh Du Tiên Lữ 2 / Thính Du Giang Hồ) v368 (37.7)
Nạp toàn bộ từ điển chuẩn viet_dict.dat vào assets và
tích hợp VietnameseTranslator chuẩn ngữ cảnh Hán-Việt Tiên Hiệp tự nhiên.
Khắc phục triệt để văn convert thô, đảo ngữ và các đoạn văn dài.
"""

import os
import sys
import re
import shutil
import subprocess
import zipfile
import lzma
import struct

sys.stdout.reconfigure(encoding='utf-8')

import argparse

def find_java_tools():
    # 1. System PATH
    java = shutil.which("java")
    javac = shutil.which("javac")
    # 2. JAVA_HOME environment variable
    java_home = os.environ.get("JAVA_HOME")
    if java_home:
        cand_java = os.path.join(java_home, "bin", "java.exe" if os.name == "nt" else "java")
        cand_javac = os.path.join(java_home, "bin", "javac.exe" if os.name == "nt" else "javac")
        if not java and os.path.exists(cand_java):
            java = cand_java
        if not javac and os.path.exists(cand_javac):
            javac = cand_javac
    # 3. Adoptium on Windows fallback
    if os.name == "nt":
        for cand in [
            r"C:\Program Files\Eclipse Adoptium\jdk-17.0.20.8-hotspot\bin",
            r"C:\Program Files\Eclipse Adoptium\jdk-17.0.12.7-hotspot\bin",
            r"C:\Program Files\Java\jdk-17\bin",
            r"C:\Program Files\Java\jdk-21\bin",
        ]:
            if not java and os.path.exists(os.path.join(cand, "java.exe")):
                java = os.path.join(cand, "java.exe")
            if not javac and os.path.exists(os.path.join(cand, "javac.exe")):
                javac = os.path.join(cand, "javac.exe")
    return java or "java", javac or "javac"

JAVA_EXE, JAVAC_EXE = find_java_tools()
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(SCRIPT_DIR)

TOOLS_DIR = os.path.join(PROJECT_ROOT, "tools")
BAKSMALI_JAR = os.path.join(TOOLS_DIR, "baksmali-2.5.2.jar")
SMALI_JAR = os.path.join(TOOLS_DIR, "smali-2.5.2.jar")
R8_JAR = os.path.join(TOOLS_DIR, "r8.jar")
SIGNER_JAR = os.path.join(TOOLS_DIR, "uber-apk-signer.jar")

VIET_DICT_SRC = os.path.join(PROJECT_ROOT, "viet_dict_nvda.dat")
INPUT_APK = os.path.join(PROJECT_ROOT, "Lyxl2.apk")
OUTPUT_APK = os.path.join(PROJECT_ROOT, "Lyxl2_VietHoa.apk")
BUILD_DIR = os.path.join(PROJECT_ROOT, "lyxl_ci_build")

def init_paths_from_args():
    global INPUT_APK, OUTPUT_APK, VIET_DICT_SRC, TOOLS_DIR, BUILD_DIR
    global BAKSMALI_JAR, SMALI_JAR, R8_JAR, SIGNER_JAR, JAVA_EXE, JAVAC_EXE
    
    parser = argparse.ArgumentParser(description="Lyxl2 Automated CI Vietnamese Builder")
    parser.add_argument("--input", "-i", default=None, help="Path to original Lyxl2.apk")
    parser.add_argument("--output", "-o", default=None, help="Path to output Lyxl2_VietHoa.apk")
    parser.add_argument("--dict", "-d", default=None, help="Path to viet_dict_nvda.dat")
    parser.add_argument("--tools", "-t", default=None, help="Path to tools directory")
    parser.add_argument("--build-dir", "-b", default=None, help="Path to temporary build directory")
    args = parser.parse_args()

    if args.input:
        INPUT_APK = os.path.abspath(args.input)
    elif not os.path.exists(INPUT_APK) and os.path.exists(os.path.join(PROJECT_ROOT, "Lyxl2_new.apk")):
        INPUT_APK = os.path.join(PROJECT_ROOT, "Lyxl2_new.apk")

    if args.output:
        OUTPUT_APK = os.path.abspath(args.output)
    if args.dict:
        VIET_DICT_SRC = os.path.abspath(args.dict)
    if args.tools:
        TOOLS_DIR = os.path.abspath(args.tools)
        BAKSMALI_JAR = os.path.join(TOOLS_DIR, "baksmali-2.5.2.jar")
        SMALI_JAR = os.path.join(TOOLS_DIR, "smali-2.5.2.jar")
        R8_JAR = os.path.join(TOOLS_DIR, "r8.jar")
        SIGNER_JAR = os.path.join(TOOLS_DIR, "uber-apk-signer.jar")
    if args.build_dir:
        BUILD_DIR = os.path.abspath(args.build_dir)

def step1_extract_and_disassemble():
    print("[1/5] Trích xuất và dịch ngược classes.dex từ v366...")
    if os.path.exists(BUILD_DIR):
        shutil.rmtree(BUILD_DIR, ignore_errors=True)
    os.makedirs(BUILD_DIR, exist_ok=True)
    
    dex_path = os.path.join(BUILD_DIR, "classes.dex")
    with zipfile.ZipFile(INPUT_APK, 'r') as z:
        with open(dex_path, 'wb') as f:
            f.write(z.read('classes.dex'))
            
    smali_dir = os.path.join(BUILD_DIR, "smali")
    cmd = [JAVA_EXE, "-jar", BAKSMALI_JAR, "d", dex_path, "-o", smali_dir]
    res = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
    if res.returncode != 0:
        print("Lỗi Baksmali:", res.stderr)
        sys.exit(1)
    print("  -> Dịch ngược smali thành công.")
    return smali_dir

def step2_compile_vietnamese_translator():
    print("[2/5] Biên dịch VietnameseTranslator (Chuẩn Hán-Việt Tiên Hiệp tự nhiên, xử lý câu dài)...")
    src_dir = os.path.join(BUILD_DIR, "java_src")
    
    def write_java(rel_path, code):
        full = os.path.join(src_dir, rel_path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as f:
            f.write(code)

    # Android stubs
    write_java("android/content/pm/PackageManager.java", """package android.content.pm;
public abstract class PackageManager {
    public boolean canRequestPackageInstalls() { return true; }
}""")

    write_java("android/content/Context.java", """package android.content;
import android.content.pm.PackageManager;
import android.content.res.AssetManager;
import java.io.File;
public abstract class Context {
    public abstract AssetManager getAssets();
    public abstract File getCacheDir();
    public abstract File getFilesDir();
    public abstract File getExternalCacheDir();
    public abstract PackageManager getPackageManager();
    public abstract String getPackageName();
    public abstract void startActivity(Intent intent);
}""")

    write_java("android/content/res/AssetManager.java", """package android.content.res;
import java.io.InputStream;
import java.io.IOException;
public final class AssetManager {
    public InputStream open(String fileName) throws IOException { return null; }
}""")

    write_java("android/util/Log.java", """package android.util;
public final class Log {
    public static int i(String tag, String msg) { return 0; }
    public static int d(String tag, String msg) { return 0; }
    public static int w(String tag, String msg) { return 0; }
    public static int e(String tag, String msg) { return 0; }
}""")

    write_java("android/content/Intent.java", """package android.content;
import android.net.Uri;
public class Intent {
    public static final String ACTION_VIEW = "android.intent.action.VIEW";
    public static final int FLAG_ACTIVITY_NEW_TASK = 268435456;
    public static final int FLAG_GRANT_READ_URI_PERMISSION = 1;
    public Intent(String action) {}
    public Intent(String action, Uri uri) {}
    public Intent setFlags(int flags) { return this; }
    public Intent addFlags(int flags) { return this; }
    public Intent setData(Uri data) { return this; }
    public Intent setDataAndType(Uri data, String type) { return this; }
}""")

    write_java("android/net/Uri.java", """package android.net;
import java.io.File;
public abstract class Uri {
    public static Uri fromFile(File file) { return null; }
    public static Uri parse(String uriString) { return null; }
}""")

    write_java("android/app/Activity.java", """package android.app;
import android.content.Context;
import android.content.pm.PackageManager;
import android.content.res.AssetManager;
public class Activity extends Context {
    public AssetManager getAssets() { return null; }
    public java.io.File getCacheDir() { return null; }
    public java.io.File getFilesDir() { return null; }
    public java.io.File getExternalCacheDir() { return null; }
    public PackageManager getPackageManager() { return null; }
    public String getPackageName() { return null; }
    public void startActivity(android.content.Intent intent) {}
    public void runOnUiThread(Runnable action) {}
    public boolean isFinishing() { return false; }
}""")

    write_java("android/content/DialogInterface.java", """package android.content;
public interface DialogInterface {
    interface OnClickListener {
        void onClick(DialogInterface dialog, int which);
    }
    void dismiss();
}""")

    write_java("android/app/AlertDialog.java", """package android.app;
import android.content.Context;
import android.content.DialogInterface;
public class AlertDialog {
    public void show() {}
    public void dismiss() {}
    public static class Builder {
        public Builder(Context context) {}
        public Builder setTitle(CharSequence title) { return this; }
        public Builder setMessage(CharSequence message) { return this; }
        public Builder setCancelable(boolean cancelable) { return this; }
        public Builder setPositiveButton(CharSequence text, DialogInterface.OnClickListener listener) { return this; }
        public Builder setNegativeButton(CharSequence text, DialogInterface.OnClickListener listener) { return this; }
        public AlertDialog create() { return null; }
        public AlertDialog show() { return null; }
    }
}""")

    write_java("android/app/ProgressDialog.java", """package android.app;
import android.content.Context;
public class ProgressDialog extends AlertDialog {
    public static final int STYLE_HORIZONTAL = 1;
    public ProgressDialog(Context context) { super(); }
    public void setTitle(CharSequence title) {}
    public void setMessage(CharSequence message) {}
    public void setProgressStyle(int style) {}
    public void setIndeterminate(boolean indeterminate) {}
    public void setMax(int max) {}
    public void setProgress(int value) {}
    public void setCancelable(boolean flag) {}
}""")

    write_java("android/os/Build.java", """package android.os;
public class Build {
    public static class VERSION {
        public static final int SDK_INT = Integer.parseInt("29");
    }
}""")

    # Main VietnameseTranslator class with enhanced Xianxia standard & In-App Auto-Updater
    vt_code = """package alps.pysound;

import android.app.Activity;
import android.app.AlertDialog;
import android.app.ProgressDialog;
import android.content.Context;
import android.content.DialogInterface;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Build;
import android.util.Log;
import java.io.BufferedReader;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.RandomAccessFile;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.HashMap;
import java.util.concurrent.ConcurrentHashMap;

public class VietnameseTranslator {
    private static final String TAG = "VietnameseTranslator";
    private static volatile boolean sInitialized = false;
    private static volatile boolean sReady = false;
    private static volatile boolean sDownloading = false;
    private static volatile Activity sCurrentActivity = null;
    private static final ConcurrentHashMap<String, String> sCache = new ConcurrentHashMap<String, String>(8192);
    private static final HashMap<String, String> sDict = new HashMap<String, String>(400000, 0.75f);
    private static volatile int sMaxWordLen = 500;

    private static final String REPO_OWNER = "minhhieu180920";
    private static final String REPO_NAME = "Lyxl2_VietHoa";
    private static final String ETAG_URL = "https://raw.githubusercontent.com/" + REPO_OWNER + "/" + REPO_NAME + "/main/current_etag.txt";
    private static final String APK_DOWNLOAD_URL = "https://github.com/" + REPO_OWNER + "/" + REPO_NAME + "/releases/latest/download/Lyxl2_VietHoa.apk";
    private static final String UPDATE_APK_NAME = "Lyxl2_VietHoa_update.apk";
    private static final String UPDATE_ETAG_NAME = "Lyxl2_VietHoa_update.etag";

    public static synchronized void init(final Context context) {
        if (context instanceof Activity) {
            sCurrentActivity = (Activity) context;
        }
        if (sInitialized) return;
        sInitialized = true;
        if (context == null) return;

        new Thread(new Runnable() {
            @Override
            public void run() {
                try {
                    InputStream is = context.getAssets().open("viet_dict.dat");
                    BufferedReader reader = new BufferedReader(new InputStreamReader(is, "UTF-8"), 65536);
                    String line;
                    HashMap<String, String> map = new HashMap<String, String>(400000, 0.75f);
                    int maxLen = 1;

                    while ((line = reader.readLine()) != null) {
                        line = line.trim();
                        if (line.isEmpty() || line.startsWith("#")) continue;
                        int eq = line.indexOf('=');
                        if (eq <= 0) continue;
                        String key = line.substring(0, eq).trim();
                        String val = line.substring(eq + 1).trim();
                        if (!key.isEmpty()) {
                            map.put(key, val);
                            int klen = key.length();
                            if (klen > maxLen) {
                                maxLen = klen;
                            }
                        }
                    }
                    reader.close();

                    sDict.clear();
                    sDict.putAll(map);
                    sMaxWordLen = Math.min(maxLen, 500);
                    sReady = true;
                    Log.i(TAG, "Da nap xong tu dien Tiên Hiệp: " + map.size() + " tu, maxLen=" + sMaxWordLen);
                } catch (Exception e) {
                    Log.e(TAG, "Loi khi doc viet_dict.dat: " + e.getMessage());
                }

                if (context instanceof Activity) {
                    checkUpdate((Activity) context, false);
                }
            }
        }).start();
    }

    public static int onChineseUpdaterIntercepted(final String chineseApkPath, final Object activityObj) {
        Log.w(TAG, "Chan bo cai APK tieng Trung goc: " + chineseApkPath);
        if (chineseApkPath != null && !chineseApkPath.isEmpty()) {
            try {
                File cnFile = new File(chineseApkPath);
                if (cnFile.exists()) {
                    cnFile.delete();
                }
            } catch (Exception ignored) {}
        }
        final Activity act = (activityObj instanceof Activity) ? (Activity) activityObj : sCurrentActivity;
        if (act == null) return 0;
        new Thread(new Runnable() {
            @Override
            public void run() {
                checkUpdate(act, true);
            }
        }).start();
        return 0;
    }

    private static File getUpdateStorageDir(Activity activity) {
        File dir = activity.getCacheDir();
        if (dir == null) dir = activity.getFilesDir();
        if (dir != null && !dir.exists()) dir.mkdirs();
        return dir;
    }

    private static String readLocalAssetEtag(Activity activity) {
        try {
            InputStream is = activity.getAssets().open("current_etag.txt");
            BufferedReader r = new BufferedReader(new InputStreamReader(is, "UTF-8"));
            String line = r.readLine();
            r.close();
            if (line != null) return line.trim().replace((char)34 + "", "");
        } catch (Exception e) {
            Log.w(TAG, "Chua co current_etag.txt trong assets");
        }
        return "";
    }

    private static String readSmallTextFile(File f) {
        if (f == null || !f.exists()) return "";
        BufferedReader r = null;
        try {
            r = new BufferedReader(new InputStreamReader(new FileInputStream(f), "UTF-8"));
            String line = r.readLine();
            if (line != null) return line.trim().replace((char)34 + "", "");
        } catch (Exception ignored) {
        } finally {
            if (r != null) {
                try { r.close(); } catch (Exception ignored) {}
            }
        }
        return "";
    }

    private static void writeSmallTextFile(File f, String content) {
        FileOutputStream fos = null;
        try {
            fos = new FileOutputStream(f);
            fos.write(content.getBytes("UTF-8"));
            fos.flush();
        } catch (Exception ignored) {
        } finally {
            if (fos != null) {
                try { fos.close(); } catch (Exception ignored) {}
            }
        }
    }

    private static boolean isValidApkFile(File f) {
        if (f == null || !f.exists() || !f.isFile()) return false;
        long len = f.length();
        if (len < 100L * 1024L * 1024L) return false;
        RandomAccessFile raf = null;
        try {
            raf = new RandomAccessFile(f, "r");
            byte[] head = new byte[4];
            raf.readFully(head);
            if (head[0] != 0x50 || head[1] != 0x4B || head[2] != 0x03 || head[3] != 0x04) {
                return false;
            }
            long tailSize = Math.min(len, 65558L);
            byte[] tail = new byte[(int) tailSize];
            raf.seek(len - tailSize);
            raf.readFully(tail);
            for (int i = tail.length - 22; i >= 0; i--) {
                if (tail[i] == 0x50 && tail[i + 1] == 0x4B && tail[i + 2] == 0x05 && tail[i + 3] == 0x06) {
                    return true;
                }
            }
            return false;
        } catch (Exception e) {
            return false;
        } finally {
            if (raf != null) {
                try { raf.close(); } catch (Exception ignored) {}
            }
        }
    }

    private static void cleanupOldUpdateCache(Activity activity, String localEtag) {
        try {
            File extCache = activity.getExternalCacheDir();
            if (extCache != null) {
                File oldExt = new File(extCache, "Lyxl2_VietHoa.apk");
                if (oldExt.exists()) oldExt.delete();
            }
            File dir = getUpdateStorageDir(activity);
            if (dir != null && localEtag != null && !localEtag.isEmpty()) {
                File etagFile = new File(dir, UPDATE_ETAG_NAME);
                String cachedEtag = readSmallTextFile(etagFile);
                if (localEtag.equals(cachedEtag)) {
                    File apkFile = new File(dir, UPDATE_APK_NAME);
                    if (apkFile.exists()) apkFile.delete();
                    etagFile.delete();
                }
            }
        } catch (Exception ignored) {}
    }

    private static void checkUpdate(final Activity activity, final boolean fromIntercept) {
        try {
            final String localEtag = readLocalAssetEtag(activity);
            cleanupOldUpdateCache(activity, localEtag);

            URL url = new URL(ETAG_URL + "?t=" + System.currentTimeMillis());
            HttpURLConnection conn = (HttpURLConnection) url.openConnection();
            conn.setConnectTimeout(10000);
            conn.setReadTimeout(10000);
            conn.setRequestMethod("GET");
            conn.setUseCaches(false);
            conn.setRequestProperty("Cache-Control", "no-cache");
            if (conn.getResponseCode() != 200) {
                conn.disconnect();
                return;
            }

            BufferedReader reader = new BufferedReader(new InputStreamReader(conn.getInputStream(), "UTF-8"));
            String remoteLine = reader.readLine();
            reader.close();
            conn.disconnect();

            final String remoteEtag = (remoteLine == null) ? "" : remoteLine.trim().replace((char)34 + "", "");

            if (remoteEtag.isEmpty() || remoteEtag.equals(localEtag)) {
                Log.i(TAG, "Game la ban moi nhat: " + localEtag);
                if (fromIntercept) {
                    activity.runOnUiThread(new Runnable() {
                        @Override
                        public void run() {
                            try {
                                AlertDialog.Builder b = new AlertDialog.Builder(activity);
                                b.setTitle("Đang đóng gói bản Việt hóa mới");
                                b.setMessage("Máy chủ game gốc vừa ra phiên bản mới. Hệ thống GitHub đang tự động dịch và đóng gói bản Việt hóa (thường mất khoảng 5 - 15 phút)." + (char)10 + (char)10 + "Game đã tự động chặn cài gói tiếng Trung gốc để tránh lỗi xung đột chữ ký. Bạn vui lòng đợi ít phút rồi mở lại game để cập nhật nhé!");
                                b.setPositiveButton("Đã hiểu", null);
                                b.show();
                            } catch (Exception ignored) {}
                        }
                    });
                }
                return;
            }

            File dir = getUpdateStorageDir(activity);
            final File cachedApk = new File(dir, UPDATE_APK_NAME);
            final File cachedEtagFile = new File(dir, UPDATE_ETAG_NAME);
            final boolean alreadyDownloaded = remoteEtag.equals(readSmallTextFile(cachedEtagFile)) && isValidApkFile(cachedApk);

            activity.runOnUiThread(new Runnable() {
                @Override
                public void run() {
                    try {
                        if (sDownloading) return;
                        AlertDialog.Builder builder = new AlertDialog.Builder(activity);
                        builder.setTitle("Cập nhật Linh Du Tiên Lữ 2");
                        if (alreadyDownloaded) {
                            builder.setMessage("Bản cập nhật Việt hóa mới nhất đã tải sẵn trên máy!" + (char)10 + (char)10 + "Bấm 'Cài đặt ngay' để cập nhật mà không cần tải lại.");
                            builder.setCancelable(false);
                            builder.setPositiveButton("Cài đặt ngay", new DialogInterface.OnClickListener() {
                                @Override
                                public void onClick(DialogInterface dialog, int which) {
                                    promptOrRunInstall(activity, cachedApk);
                                }
                            });
                            builder.setNegativeButton("Để sau", null);
                        } else {
                            String msg = fromIntercept
                                ? ("Đã chặn gói cập nhật tiếng Trung gốc (tránh lỗi chữ ký) và tìm thấy bản Việt hóa mới nhất trên GitHub!" + (char)10 + (char)10 + "Bấm 'Tải & Cài đặt' để cập nhật bản Việt hóa chuẩn.")
                                : ("Đã có bản cập nhật Việt hóa mới!" + (char)10 + (char)10 + "Bạn có muốn tải về và cài đặt ngay không?");
                            builder.setMessage(msg);
                            builder.setCancelable(false);
                            builder.setPositiveButton(fromIntercept ? "Tải & Cài đặt" : "Xác nhận", new DialogInterface.OnClickListener() {
                                @Override
                                public void onClick(DialogInterface dialog, int which) {
                                    startDownloadAndInstall(activity, remoteEtag);
                                }
                            });
                            builder.setNegativeButton("Để sau", new DialogInterface.OnClickListener() {
                                @Override
                                public void onClick(DialogInterface dialog, int which) {
                                    dialog.dismiss();
                                }
                            });
                        }
                        builder.show();
                    } catch (Exception e) {
                        Log.e(TAG, "Loi khi hien hop thoai: " + e.getMessage());
                    }
                }
            });
        } catch (Exception e) {
            Log.e(TAG, "Loi kiem tra cap nhat: " + e.getMessage());
        }
    }

    private static void startDownloadAndInstall(final Activity activity, final String targetEtag) {
        if (sDownloading) return;
        sDownloading = true;

        final ProgressDialog progressDialog = new ProgressDialog(activity);
        progressDialog.setTitle("Đang tải cập nhật Việt hóa");
        progressDialog.setMessage("Đang kết nối máy chủ GitHub...");
        progressDialog.setProgressStyle(ProgressDialog.STYLE_HORIZONTAL);
        progressDialog.setIndeterminate(false);
        progressDialog.setMax(100);
        progressDialog.setCancelable(false);
        progressDialog.show();

        new Thread(new Runnable() {
            @Override
            public void run() {
                File partFile = null;
                HttpURLConnection conn = null;
                InputStream in = null;
                FileOutputStream out = null;
                try {
                    File dir = getUpdateStorageDir(activity);
                    if (dir == null) {
                        throw new Exception("Không truy cập được bộ nhớ đệm của ứng dụng.");
                    }
                    File finalApk = new File(dir, UPDATE_APK_NAME);
                    File etagFile = new File(dir, UPDATE_ETAG_NAME);
                    if (targetEtag != null && !targetEtag.isEmpty() && targetEtag.equals(readSmallTextFile(etagFile)) && isValidApkFile(finalApk)) {
                        sDownloading = false;
                        final File readyApk = finalApk;
                        activity.runOnUiThread(new Runnable() {
                            @Override
                            public void run() {
                                try { progressDialog.dismiss(); } catch (Exception ignored) {}
                                promptOrRunInstall(activity, readyApk);
                            }
                        });
                        return;
                    }

                    URL currentUrl = new URL(APK_DOWNLOAD_URL);
                    int redirects = 0;
                    while (redirects < 10) {
                        conn = (HttpURLConnection) currentUrl.openConnection();
                        conn.setInstanceFollowRedirects(false);
                        conn.setConnectTimeout(20000);
                        conn.setReadTimeout(45000);
                        conn.setUseCaches(false);
                        conn.setRequestProperty("User-Agent", "Mozilla/5.0 (Android) Lyxl2VietHoaUpdater/2.0");

                        int status = conn.getResponseCode();
                        if (status == HttpURLConnection.HTTP_MOVED_TEMP
                                || status == HttpURLConnection.HTTP_MOVED_PERM
                                || status == HttpURLConnection.HTTP_SEE_OTHER
                                || status == 307
                                || status == 308) {
                            String loc = conn.getHeaderField("Location");
                            conn.disconnect();
                            if (loc == null || loc.isEmpty()) {
                                throw new Exception("Thiếu đường dẫn chuyển hướng khi tải APK.");
                            }
                            currentUrl = new URL(currentUrl, loc);
                            redirects++;
                            continue;
                        }
                        if (status != 200) {
                            conn.disconnect();
                            throw new Exception("Máy chủ trả về mã lỗi HTTP " + status);
                        }
                        break;
                    }

                    long totalLen = -1L;
                    String clHeader = conn.getHeaderField("Content-Length");
                    if (clHeader != null && !clHeader.trim().isEmpty()) {
                        try { totalLen = Long.parseLong(clHeader.trim()); } catch (Exception ignored) {}
                    }
                    if (totalLen <= 0) {
                        totalLen = (long) conn.getContentLength();
                    }

                    partFile = new File(dir, UPDATE_APK_NAME + ".part");
                    if (partFile.exists()) partFile.delete();
                    if (finalApk.exists()) finalApk.delete();

                    in = conn.getInputStream();
                    out = new FileOutputStream(partFile);
                    byte[] buf = new byte[65536];
                    int read;
                    long totalRead = 0L;
                    int lastProgress = -1;
                    final long expectedLen = totalLen;

                    while ((read = in.read(buf)) != -1) {
                        out.write(buf, 0, read);
                        totalRead += read;
                        if (expectedLen > 0) {
                            final int progress = (int) ((totalRead * 100L) / expectedLen);
                            if (progress != lastProgress) {
                                lastProgress = progress;
                                final long mbRead = totalRead / (1024L * 1024L);
                                final long mbTotal = expectedLen / (1024L * 1024L);
                                activity.runOnUiThread(new Runnable() {
                                    @Override
                                    public void run() {
                                        try {
                                            progressDialog.setProgress(progress);
                                            progressDialog.setMessage("Đang tải bản Việt hóa: " + mbRead + " / " + mbTotal + " MB (" + progress + "%)");
                                        } catch (Exception ignored) {}
                                    }
                                });
                            }
                        }
                    }
                    out.flush();
                    out.close();
                    out = null;
                    in.close();
                    in = null;
                    conn.disconnect();
                    conn = null;

                    if (expectedLen > 0 && totalRead != expectedLen) {
                        throw new Exception("Tải chưa đủ dung lượng (" + (totalRead / 1048576L) + "/" + (expectedLen / 1048576L) + " MB). Mạng bị ngắt giữa chừng, vui lòng bấm Tải lại.");
                    }
                    if (!isValidApkFile(partFile)) {
                        throw new Exception("Tập tin APK tải về bị lỗi hoặc không toàn vẹn. Vui lòng thử tải lại.");
                    }

                    if (finalApk.exists()) finalApk.delete();
                    if (!partFile.renameTo(finalApk)) {
                        throw new Exception("Không thể lưu tập tin cập nhật vào bộ nhớ đệm.");
                    }
                    try { finalApk.setReadable(true, false); } catch (Exception ignored) {}
                    if (targetEtag != null && !targetEtag.isEmpty()) {
                        writeSmallTextFile(etagFile, targetEtag);
                    }

                    sDownloading = false;
                    final File readyApk = finalApk;
                    activity.runOnUiThread(new Runnable() {
                        @Override
                        public void run() {
                            try { progressDialog.dismiss(); } catch (Exception ignored) {}
                            promptOrRunInstall(activity, readyApk);
                        }
                    });
                } catch (final Exception e) {
                    sDownloading = false;
                    if (partFile != null && partFile.exists()) {
                        try { partFile.delete(); } catch (Exception ignored) {}
                    }
                    Log.e(TAG, "Loi khi tai APK: " + e.getMessage());
                    activity.runOnUiThread(new Runnable() {
                        @Override
                        public void run() {
                            try { progressDialog.dismiss(); } catch (Exception ignored) {}
                            AlertDialog.Builder errBuilder = new AlertDialog.Builder(activity);
                            errBuilder.setTitle("Lỗi tải bản cập nhật");
                            errBuilder.setMessage("Không thể tải hoàn tất bản cập nhật: " + e.getMessage());
                            errBuilder.setPositiveButton("Thử tải lại", new DialogInterface.OnClickListener() {
                                @Override
                                public void onClick(DialogInterface dialog, int which) {
                                    startDownloadAndInstall(activity, targetEtag);
                                }
                            });
                            errBuilder.setNegativeButton("Đóng", null);
                            errBuilder.show();
                        }
                    });
                } finally {
                    if (out != null) { try { out.close(); } catch (Exception ignored) {} }
                    if (in != null) { try { in.close(); } catch (Exception ignored) {} }
                    if (conn != null) { try { conn.disconnect(); } catch (Exception ignored) {} }
                }
            }
        }).start();
    }

    private static boolean hasInstallPermission(Activity activity) {
        if (Build.VERSION.SDK_INT < 26) return true;
        try {
            PackageManager pm = activity.getPackageManager();
            if (pm != null) {
                return pm.canRequestPackageInstalls();
            }
        } catch (Throwable t) {
            Log.w(TAG, "Khong kiem tra duoc canRequestPackageInstalls: " + t.getMessage());
        }
        return true;
    }

    private static void openInstallPermissionSettings(final Activity activity, final File apkFile) {
        try {
            Intent permIntent = new Intent("android.settings.MANAGE_UNKNOWN_APP_SOURCES", Uri.parse("package:" + activity.getPackageName()));
            permIntent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            activity.startActivity(permIntent);
        } catch (Exception e) {
            try {
                Intent fallback = new Intent("android.settings.MANAGE_UNKNOWN_APP_SOURCES");
                fallback.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                activity.startActivity(fallback);
            } catch (Exception ignored) {}
        }
        showReadyToInstallDialog(activity, apkFile, "Sau khi bạn bật công tắc 'Cho phép từ nguồn này' cho game, hãy bấm 'Cài đặt ngay' bên dưới (không cần tải lại):");
    }

    private static void showReadyToInstallDialog(final Activity activity, final File apkFile, String message) {
        try {
            AlertDialog.Builder b = new AlertDialog.Builder(activity);
            b.setTitle("Cài đặt bản cập nhật Việt hóa");
            b.setMessage(message);
            b.setCancelable(false);
            b.setPositiveButton("Cài đặt ngay", new DialogInterface.OnClickListener() {
                @Override
                public void onClick(DialogInterface dialog, int which) {
                    promptOrRunInstall(activity, apkFile);
                }
            });
            b.setNegativeButton("Để sau", null);
            b.show();
        } catch (Exception e) {
            Log.e(TAG, "Loi hien hop thoai cai dat: " + e.getMessage());
        }
    }

    private static void promptOrRunInstall(final Activity activity, final File apkFile) {
        if (!isValidApkFile(apkFile)) {
            startDownloadAndInstall(activity, "");
            return;
        }
        if (!hasInstallPermission(activity)) {
            AlertDialog.Builder b = new AlertDialog.Builder(activity);
            b.setTitle("Cần cấp quyền cài đặt cập nhật");
            b.setMessage("Đã tải xong bản Việt hóa mới! Để Android cho phép cài đặt từ trong game, bạn hãy bấm 'Mở cài đặt', bật 'Cho phép từ nguồn này', rồi bấm Quay lại để cài đặt ngay.");
            b.setCancelable(false);
            b.setPositiveButton("Mở cài đặt", new DialogInterface.OnClickListener() {
                @Override
                public void onClick(DialogInterface dialog, int which) {
                    openInstallPermissionSettings(activity, apkFile);
                }
            });
            b.setNegativeButton("Để sau", null);
            b.show();
            return;
        }
        installApk(activity, apkFile);
    }

    private static void installApk(final Activity activity, final File apkFile) {
        try {
            try { apkFile.setReadable(true, false); } catch (Exception ignored) {}
            String authority = activity.getPackageName() + ".ApolloFileprovider";
            Uri apkUri = null;
            Throwable lastErr = null;
            try {
                Class<?> fpClass = Class.forName("android.support.v4.content.FileProvider");
                java.lang.reflect.Method getUriMethod = fpClass.getMethod("getUriForFile", Context.class, String.class, File.class);
                apkUri = (Uri) getUriMethod.invoke(null, activity, authority, apkFile);
            } catch (Throwable t) {
                lastErr = t;
                try {
                    Class<?> fpClass = Class.forName("androidx.core.content.FileProvider");
                    java.lang.reflect.Method getUriMethod = fpClass.getMethod("getUriForFile", Context.class, String.class, File.class);
                    apkUri = (Uri) getUriMethod.invoke(null, activity, authority, apkFile);
                } catch (Throwable t2) {
                    lastErr = t2;
                    if (Build.VERSION.SDK_INT < 24) {
                        apkUri = Uri.fromFile(apkFile);
                    }
                }
            }

            if (apkUri == null) {
                String detail = (lastErr != null && lastErr.getCause() != null) ? lastErr.getCause().getMessage() : (lastErr != null ? lastErr.getMessage() : "Không tạo được URI cài đặt");
                throw new Exception(detail);
            }

            Intent intent = new Intent(Intent.ACTION_VIEW);
            intent.setDataAndType(apkUri, "application/vnd.android.package-archive");
            intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_ACTIVITY_NEW_TASK);
            activity.startActivity(intent);

            showReadyToInstallDialog(activity, apkFile, "Đang mở trình cài đặt của Android. Hãy bấm 'Cập nhật' (hoặc 'Cài đặt')." + (char)10 + (char)10 + "Lưu ý: Nếu Google Play Protect hỏi hoặc chặn, hãy bấm 'Chi tiết thêm -> Vẫn cài đặt'. Nếu bạn lỡ bấm thoát màn hình cài đặt, chạm 'Cài đặt ngay' để mở lại mà không cần tải lại.");
        } catch (final Exception e) {
            Log.e(TAG, "Loi khi goi trinh cai dat Android: " + e.getMessage());
            try {
                AlertDialog.Builder err = new AlertDialog.Builder(activity);
                err.setTitle("Không mở được trình cài đặt");
                err.setMessage("Chi tiết lỗi: " + e.getMessage() + (char)10 + (char)10 + "Bạn có thể bấm 'Thử lại' hoặc kiểm tra quyền 'Cài đặt ứng dụng không xác định' của game trong Cài đặt máy.");
                err.setPositiveButton("Thử lại", new DialogInterface.OnClickListener() {
                    @Override
                    public void onClick(DialogInterface dialog, int which) {
                        promptOrRunInstall(activity, apkFile);
                    }
                });
                err.setNegativeButton("Đóng", null);
                err.show();
            } catch (Exception ignored) {}
        }
    }

    private static boolean isLatinOrDigitOrSymbol(char c) {
        if ((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z')) return true;
        if (c >= '0' && c <= '9') return true;
        if (c >= 0x00C0 && c <= 0x024F) return true;
        if (c >= 0x1EA0 && c <= 0x1EF9) return true;
        if (c == '%' || c == '+' || c == '-' || c == '/' || c == '#' || c == '@' || c == '.' || c == '_' || c == '*') return true;
        return false;
    }

    public static String translate(String text) {
        if (text == null || text.isEmpty()) return text;

        // 1. Loại bỏ các thẻ Unity RichText XML để màn hình đọc thoại / TTS không đọc rác
        if (text.indexOf('<') >= 0 && text.indexOf('>') >= 0) {
            text = text.replaceAll("<[^>]+>", "");
        }

        // 2. Chuẩn hóa cử chỉ điều hướng
        if (text.contains("单指上滑")) text = text.replace("单指上滑", "Vuốt lên");
        if (text.contains("单指下滑")) text = text.replace("单指下滑", "Vuốt xuống");
        if (text.contains("单指左滑")) text = text.replace("单指左滑", "Vuốt sang trái");
        if (text.contains("单指右滑")) text = text.replace("单指右滑", "Vuốt sang phải");
        if (text.contains("单指双击")) text = text.replace("单指双击", "Chạm đúp");
        if (text.contains("单指长按")) text = text.replace("单指长按", "Nhấn giữ");
        if (text.contains("单指单击")) text = text.replace("单指单击", "Chạm");
        if (text.contains("双指双击")) text = text.replace("双指双击", "Chạm đúp hai ngón");
        if (text.contains("双指长按")) text = text.replace("双指长按", "Nhấn giữ hai ngón");
        if (text.contains("向上滑动")) text = text.replace("向上滑动", "Vuốt lên");
        if (text.contains("向下滑动")) text = text.replace("向下滑动", "Vuốt xuống");
        if (text.contains("向左滑动")) text = text.replace("向左滑动", "Vuốt sang trái");
        if (text.contains("向右滑动")) text = text.replace("向右滑动", "Vuốt sang phải");
        if (text.contains("上滑")) text = text.replace("上滑", "Vuốt lên");
        if (text.contains("下滑")) text = text.replace("下滑", "Vuốt xuống");
        if (text.contains("左滑")) text = text.replace("左滑", "Vuốt sang trái");
        if (text.contains("右滑")) text = text.replace("右滑", "Vuốt sang phải");
        if (text.contains("滑动")) text = text.replace("滑动", "Vuốt");
        if (text.contains("双击")) text = text.replace("双击", "Chạm đúp");
        if (text.contains("长按")) text = text.replace("长按", "Nhấn giữ");
        if (text.contains("点击")) text = text.replace("点击", "Chạm");
        if (text.contains("单击")) text = text.replace("单击", "Chạm");

        String cached = sCache.get(text);
        if (cached != null) return cached;

        if (!sReady) {
            int waitMs = 0;
            while (!sReady && waitMs < 2000) {
                try { Thread.sleep(50); } catch (Exception ignored) {}
                waitMs += 50;
            }
            if (!sReady) return text;
        }

        // 3. Khớp trực tiếp toàn bộ văn bản trong từ điển
        String direct = sDict.get(text);
        if (direct != null && !direct.isEmpty()) {
            sCache.put(text, direct);
            Log.i(TAG, "VT: [" + text + "] -> [" + direct + "]");
            return direct;
        }

        // Đảo ngữ thành phần giao diện trợ năng: [Tên] + 按钮 -> Nút [Tên]
        if (text.endsWith("按钮") && text.length() > 2) {
            String sub = text.substring(0, text.length() - 2).trim();
            String res = "Nút " + translate(sub);
            sCache.put(text, res);
            Log.i(TAG, "VT: [" + text + "] -> [" + res + "]");
            return res;
        }
        if (text.endsWith("列表") && text.length() > 2) {
            String sub = text.substring(0, text.length() - 2).trim();
            String res = "Danh sách " + translate(sub);
            sCache.put(text, res);
            Log.i(TAG, "VT: [" + text + "] -> [" + res + "]");
            return res;
        }
        if (text.endsWith("输入框") && text.length() > 3) {
            String sub = text.substring(0, text.length() - 3).trim();
            String res = "Ô nhập " + translate(sub);
            sCache.put(text, res);
            Log.i(TAG, "VT: [" + text + "] -> [" + res + "]");
            return res;
        }
        if (text.endsWith("选择框") && text.length() > 3) {
            String sub = text.substring(0, text.length() - 3).trim();
            String res = "Hộp chọn " + translate(sub);
            sCache.put(text, res);
            Log.i(TAG, "VT: [" + text + "] -> [" + res + "]");
            return res;
        }

        // 4. Nếu có xuống dòng nhiều dòng, dịch từng dòng
        if (text.indexOf((char) 10) >= 0) {
            String[] lines = text.split("\\n");
            StringBuilder sbL = new StringBuilder(text.length() * 2);
            for (int li = 0; li < lines.length; li++) {
                if (li > 0) sbL.append((char) 10);
                String l = lines[li].trim();
                if (!l.isEmpty()) {
                    sbL.append(translate(l));
                }
            }
            String resL = sbL.toString();
            sCache.put(text, resL);
            return resL;
        }

        // 5. Tách định dạng Lời thoại (Nhân vật : Câu thoại)
        int colon = text.indexOf('\uff1a');
        if (colon < 0) colon = text.indexOf(':');
        if (colon > 0 && colon < text.length() - 1) {
            String rolePart = text.substring(0, colon).trim();
            String diaPart = text.substring(colon + 1).trim();
            String roleTrans = sDict.get(rolePart);
            if (roleTrans == null) roleTrans = translate(rolePart);
            String diaTrans = sDict.get(diaPart);
            if (diaTrans == null) diaTrans = translate(diaPart);
            String res = roleTrans + ": " + diaTrans;
            sCache.put(text, res);
            return res;
        }

        // 6. Xử lý câu phức hợp có dấu chấm ngắt câu (。！？；)
        if (text.indexOf('\u3002') >= 0 || text.indexOf('\uff01') >= 0 || text.indexOf('\uff1f') >= 0 || text.indexOf('\uff1b') >= 0) {
            StringBuilder sbSent = new StringBuilder(text.length() * 2);
            int startIdx = 0;
            int tlen = text.length();
            for (int si = 0; si < tlen; si++) {
                char sc = text.charAt(si);
                if (sc == '\u3002' || sc == '\uff01' || sc == '\uff1f' || sc == '\uff1b') {
                    String sent = text.substring(startIdx, si).trim();
                    if (!sent.isEmpty()) {
                        String transSent = sDict.get(sent);
                        if (transSent == null) transSent = translate(sent);
                        if (transSent.endsWith(",")) transSent = transSent.substring(0, transSent.length() - 1).trim();
                        if (transSent.endsWith(", ")) transSent = transSent.substring(0, transSent.length() - 2).trim();
                        sbSent.append(transSent);
                    }
                    if (sc == '\u3002') sbSent.append(". ");
                    else if (sc == '\uff01') sbSent.append("! ");
                    else if (sc == '\uff1f') sbSent.append("? ");
                    else if (sc == '\uff1b') sbSent.append("; ");
                    startIdx = si + 1;
                }
            }
            if (startIdx < tlen) {
                String rem = text.substring(startIdx).trim();
                if (!rem.isEmpty()) {
                    String transRem = sDict.get(rem);
                    if (transRem == null) transRem = translate(rem);
                    if (transRem.endsWith(",")) transRem = transRem.substring(0, transRem.length() - 1).trim();
                    if (transRem.endsWith(", ")) transRem = transRem.substring(0, transRem.length() - 2).trim();
                    sbSent.append(transRem);
                }
            }
            String resSent = sbSent.toString().trim().replaceAll("([.!?])\\\\s*,\\\\s*", "$1 ");
            if (resSent.endsWith(",")) resSent = resSent.substring(0, resSent.length() - 1).trim();
            sCache.put(text, resSent);
            return resSent;
        }

        // 7. Xử lý phân đoạn dấu phẩy (，、)
        if (text.indexOf('\uff0c') >= 0 || text.indexOf('\u3001') >= 0) {
            StringBuilder sbCl = new StringBuilder(text.length() * 2);
            int startIdx = 0;
            int tlen = text.length();
            boolean appendedAny = false;
            for (int ci = 0; ci < tlen; ci++) {
                char cc = text.charAt(ci);
                if (cc == '\uff0c' || cc == '\u3001') {
                    String cl = text.substring(startIdx, ci).trim();
                    if (!cl.isEmpty()) {
                        String clTrans = sDict.get(cl);
                        if (clTrans == null) clTrans = translate(cl);
                        if (clTrans != null && !clTrans.isEmpty()) {
                            if (appendedAny) sbCl.append(", ");
                            sbCl.append(clTrans);
                            appendedAny = true;
                        }
                    }
                    startIdx = ci + 1;
                }
            }
            if (startIdx < tlen) {
                String rem = text.substring(startIdx).trim();
                if (!rem.isEmpty()) {
                    String remTrans = sDict.get(rem);
                    if (remTrans == null) remTrans = translate(rem);
                    if (remTrans != null && !remTrans.isEmpty()) {
                        if (appendedAny) sbCl.append(", ");
                        sbCl.append(remTrans);
                    }
                }
            }
            String resCl = sbCl.toString().trim();
            if (resCl.endsWith(",")) resCl = resCl.substring(0, resCl.length() - 1).trim();
            sCache.put(text, resCl);
            return resCl;
        }

        // 8. Chuẩn hóa tỷ lệ phần trăm và trạng thái chiến đấu
        if (text.contains("受到伤害减少")) text = text.replace("受到伤害减少", "giảm sát thương phải chịu ");
        if (text.contains("受到伤害降低")) text = text.replace("受到伤害降低", "giảm sát thương phải chịu ");
        if (text.contains("受到伤害提升")) text = text.replace("受到伤害提升", "tăng sát thương phải chịu ");
        if (text.contains("受到伤害增加")) text = text.replace("受到伤害增加", "tăng sát thương phải chịu ");
        if (text.contains("造成伤害提升")) text = text.replace("造成伤害提升", "tăng sát thương gây ra ");
        if (text.contains("造成伤害降低")) text = text.replace("造成伤害降低", "giảm sát thương gây ra ");
        if (text.contains("不可被复活")) text = text.replace("不可被复活", "không thể hồi sinh");
        if (text.contains("不可复活")) text = text.replace("不可复活", "không thể hồi sinh");
        if (text.contains("死亡后复活")) text = text.replace("死亡后复活", "hồi sinh sau khi tử vong");
        if (text.contains("无法使用任何指令")) text = text.replace("无法使用任何指令", "không thể thao tác lệnh");
        if (text.contains("无法行动")) text = text.replace("无法行动", "không thể hành động");
        if (text.contains("不能被攻击")) text = text.replace("不能被攻击", "không thể bị tấn công");
        if (text.contains("免疫负面状态")) text = text.replace("免疫负面状态", "miễn nhiễm trạng thái bất lợi");
        if (text.contains("每回合末")) text = text.replace("每回合末", "cuối mỗi hiệp ");
        if (text.contains("每回合恢复")) text = text.replace("每回合恢复", "mỗi hiệp hồi phục ");
        if (text.contains("每回合减少")) text = text.replace("每回合减少", "mỗi hiệp giảm ");
        if (text.contains("每回合")) text = text.replace("每回合", "mỗi hiệp ");
        if (text.contains("百分之百")) text = text.replace("百分之百", "100%");
        if (text.contains("百分之九十")) text = text.replace("百分之九十", "90%");
        if (text.contains("百分之八十")) text = text.replace("百分之八十", "80%");
        if (text.contains("百分之七十")) text = text.replace("百分之七十", "70%");
        if (text.contains("百分之六十")) text = text.replace("百分之六十", "60%");
        if (text.contains("百分之五十")) text = text.replace("百分之五十", "50%");
        if (text.contains("百分之四十")) text = text.replace("百分之四十", "40%");
        if (text.contains("百分之三十")) text = text.replace("百分之三十", "30%");
        if (text.contains("百分之二十")) text = text.replace("百分之二十", "20%");
        if (text.contains("百分之十五")) text = text.replace("百分之十五", "15%");
        if (text.contains("百分之十")) text = text.replace("百分之十", "10%");
        if (text.contains("百分之五")) text = text.replace("百分之五", "5%");

        // 9. Lượng từ và ngữ pháp Tiên Hiệp tự nhiên
        if (text.contains("一头")) text = text.replace("一头", "một con ");
        if (text.contains("一只")) text = text.replace("一只", "một con ");
        if (text.contains("一匹")) text = text.replace("一匹", "một con ");
        if (text.contains("一柄")) text = text.replace("一柄", "một thanh ");
        if (text.contains("一把")) text = text.replace("一把", "một thanh ");
        if (text.contains("一块")) text = text.replace("一块", "một mảnh ");
        if (text.contains("一封")) text = text.replace("一封", "một bức ");
        if (text.contains("修仙之人")) text = text.replace("修仙之人", "người tu tiên");
        if (text.contains("好不容易才")) text = text.replace("好不容易才", "vất vả lắm mới ");
        if (text.contains("好不容易")) text = text.replace("好不容易", "vất vả lắm ");
        if (text.contains("忙的一锅粥")) text = text.replace("忙的一锅粥", "bận tối mắt tối mũi");
        if (text.contains("繁文缛节")) text = text.replace("繁文缛节", "lễ tiết phiền toái");
        if (text.contains("童叟无欺")) text = text.replace("童叟无欺", "uy tín hàng đầu");
        if (text.contains("义不容辞")) text = text.replace("义不容辞", "không thể chối từ");
        if (text.contains("幸不辱命")) text = text.replace("幸不辱命", "may mắn hoàn thành sứ mệnh");
        if (text.contains("打不过你")) text = text.replace("打不过你", "đánh không lại ngươi");
        if (text.contains("打不过")) text = text.replace("打不过", "đánh không lại");
        if (text.contains("你赢了")) text = text.replace("你赢了", "ngươi thắng rồi");
        if (text.contains("你输了")) text = text.replace("你输了", "ngươi thua rồi");
        if (text.contains("实力也不过如此")) text = text.replace("实力也不过如此", "thực lực chẳng qua cũng chỉ đến thế");
        if (text.contains("不过如此")) text = text.replace("不过如此", "chẳng qua cũng chỉ đến thế");
        if (text.contains("平局")) text = text.replace("平局", "hòa");
        if (text.contains("举手之劳")) text = text.replace("举手之劳", "tiện tay mà thôi");
        if (text.contains("无暇分身")) text = text.replace("无暇分身", "không thể phân thân");

        StringBuilder sb = new StringBuilder(text.length() * 2);
        int i = 0;
        int n = text.length();
        boolean lastWasWord = false;

        while (i < n) {
            char c = text.charAt(i);

            // Dấu câu tiếng Trung
            if (c == '\u3002') { sb.append(". "); lastWasWord = false; i++; continue; }
            if (c == '\uff0c' || c == '\u3001') { sb.append(", "); lastWasWord = false; i++; continue; }
            if (c == '\uff01') { sb.append("! "); lastWasWord = false; i++; continue; }
            if (c == '\uff1f') { sb.append("? "); lastWasWord = false; i++; continue; }
            if (c == '\uff1a') { sb.append(": "); lastWasWord = false; i++; continue; }
            if (c == '\uff1b') { sb.append("; "); lastWasWord = false; i++; continue; }
            if (c == '\u201c' || c == '\u201d') { sb.append('"'); lastWasWord = false; i++; continue; }
            if (c == '\u2018' || c == '\u2019') { sb.append((char) 39); lastWasWord = false; i++; continue; }
            if (c == '\uff08') { sb.append(" ("); lastWasWord = false; i++; continue; }
            if (c == '\uff09') { sb.append(") "); lastWasWord = false; i++; continue; }
            if (c == '\u3010') { sb.append(" ["); lastWasWord = false; i++; continue; }
            if (c == '\u3011') { sb.append("] "); lastWasWord = false; i++; continue; }
            if (c == '\u300a') { sb.append(" <"); lastWasWord = false; i++; continue; }
            if (c == '\u300b') { sb.append("> "); lastWasWord = false; i++; continue; }
            if (c == '\u2026') { sb.append("... "); lastWasWord = false; i++; continue; }
            if (c == '\u2014') { sb.append("- "); lastWasWord = false; i++; continue; }

            // Giữ nguyên Latin, số, ký tự đặc biệt
            if (isLatinOrDigitOrSymbol(c)) {
                if (lastWasWord) sb.append(' ');
                int start = i;
                while (i < n && isLatinOrDigitOrSymbol(text.charAt(i))) {
                    i++;
                }
                sb.append(text.substring(start, i));
                lastWasWord = true;
                continue;
            }

            // FMM matching
            int maxLen = Math.min(sMaxWordLen, n - i);
            boolean matched = false;
            for (int len = maxLen; len >= 1; len--) {
                String sub = text.substring(i, i + len);
                String trans = sDict.get(sub);
                if (trans != null) {
                    if (!trans.isEmpty()) {
                        if (lastWasWord) sb.append(' ');
                        sb.append(trans);
                        lastWasWord = true;
                    }
                    i += len;
                    matched = true;
                    break;
                }
            }

            if (!matched) {
                if (Character.isWhitespace(c)) {
                    if (lastWasWord) {
                        sb.append(' ');
                        lastWasWord = false;
                    }
                } else {
                    sb.append(c);
                    lastWasWord = false;
                }
                i++;
            }
        }

        String finalStr = sb.toString().trim().replaceAll("\\\\s+", " ");
        // Khử triệt để văn convert thô & chuẩn hóa Tiên Hiệp tự nhiên
        if (finalStr.contains("phía chính phủ trò chơi")) finalStr = finalStr.replace("phía chính phủ trò chơi", "Ban điều hành game");
        if (finalStr.contains("chính phủ trò chơi")) finalStr = finalStr.replace("chính phủ trò chơi", "Ban điều hành game");
        if (finalStr.contains("phía chính phủ")) finalStr = finalStr.replace("phía chính phủ", "Ban điều hành");
        if (finalStr.contains("bản địa tập tin")) finalStr = finalStr.replace("bản địa tập tin", "tập tin trên máy");
        if (finalStr.contains("văn kiện xuất hiện sai lầm")) finalStr = finalStr.replace("văn kiện xuất hiện sai lầm", "tập tin xảy ra lỗi");
        if (finalStr.contains("văn kiện")) finalStr = finalStr.replace("văn kiện", "tập tin");
        if (finalStr.contains("xuất hiện sai lầm")) finalStr = finalStr.replace("xuất hiện sai lầm", "xảy ra lỗi");
        if (finalStr.contains("không cách nào")) finalStr = finalStr.replace("không cách nào", "không thể");
        if (finalStr.contains("đổi mới")) finalStr = finalStr.replace("đổi mới", "cập nhật");
        if (finalStr.contains("mời đi đến")) finalStr = finalStr.replace("mời đi đến", "vui lòng đến");
        if (finalStr.contains("đón đỡ")) finalStr = finalStr.replace("đón đỡ", "đỡ đòn");
        if (finalStr.contains("trúng đích")) finalStr = finalStr.replace("trúng đích", "chính xác");
        if (finalStr.contains("sư môn nhiệm vụ")) finalStr = finalStr.replace("sư môn nhiệm vụ", "nhiệm vụ Sư môn");
        if (finalStr.contains("chủ tuyến nhiệm vụ")) finalStr = finalStr.replace("chủ tuyến nhiệm vụ", "nhiệm vụ cốt truyện");
        if (finalStr.contains("chi tuyến nhiệm vụ")) finalStr = finalStr.replace("chi tuyến nhiệm vụ", "nhiệm vụ phụ");
        if (finalStr.contains("hàng ngày nhiệm vụ")) finalStr = finalStr.replace("hàng ngày nhiệm vụ", "nhiệm vụ hằng ngày");
        if (finalStr.contains("bang phái nhiệm vụ")) finalStr = finalStr.replace("bang phái nhiệm vụ", "nhiệm vụ Bang");
        if (finalStr.contains("cao cấp đan dược")) finalStr = finalStr.replace("cao cấp đan dược", "đan dược cao cấp");
        if (finalStr.contains("sơ cấp đan dược")) finalStr = finalStr.replace("sơ cấp đan dược", "đan dược sơ cấp");
        if (finalStr.contains("trung cấp đan dược")) finalStr = finalStr.replace("trung cấp đan dược", "đan dược trung cấp");
        if (finalStr.contains("cực phẩm đan dược")) finalStr = finalStr.replace("cực phẩm đan dược", "đan dược cực phẩm");
        if (finalStr.contains("cao cấp trang bị")) finalStr = finalStr.replace("cao cấp trang bị", "trang bị cao cấp");
        if (finalStr.contains("sơ cấp trang bị")) finalStr = finalStr.replace("sơ cấp trang bị", "trang bị sơ cấp");
        if (finalStr.contains("truyền thuyết trang bị")) finalStr = finalStr.replace("truyền thuyết trang bị", "trang bị truyền thuyết");
        if (finalStr.contains("chiến đấu qua trình bên trong")) finalStr = finalStr.replace("chiến đấu qua trình bên trong", "Trong quá trình chiến đấu");
        if (finalStr.contains("mỗi lần hợp")) finalStr = finalStr.replace("mỗi lần hợp", "mỗi hiệp");
        if (finalStr.contains("khôi phục tự thân")) finalStr = finalStr.replace("khôi phục tự thân", "hồi phục cho bản thân");
        if (finalStr.contains("chân khí giá trị")) finalStr = finalStr.replace("chân khí giá trị", "chân khí");
        if (finalStr.contains("khí huyết giá trị")) finalStr = finalStr.replace("khí huyết giá trị", "khí huyết");
        if (finalStr.contains("máu khí")) finalStr = finalStr.replace("máu khí", "khí huyết");
        if (finalStr.contains("nhận sát thương thường có")) finalStr = finalStr.replace("nhận sát thương thường có", "Khi chịu sát thương có");
        if (finalStr.contains("làm sát thương biến thành")) finalStr = finalStr.replace("làm sát thương biến thành", "khiến sát thương giảm về");
        if (finalStr.contains("thú cưng lúc công kích")) finalStr = finalStr.replace("thú cưng lúc công kích", "Khi linh thú tấn công");
        if (finalStr.contains("hấp thụ đối phương chỗ mất máu lượng")) finalStr = finalStr.replace("hấp thụ đối phương chỗ mất máu lượng", "hút lượng máu tổn thất của địch");
        if (finalStr.contains("tự thân HP")) finalStr = finalStr.replace("tự thân HP", "cho bản thân");
        if (finalStr.contains("nhất định chí mạng")) finalStr = finalStr.replace("nhất định chí mạng", "chắc chắn bạo kích");
        if (finalStr.contains("sau khi chết hiệp mạt đầy máu khí phục sinh")) finalStr = finalStr.replace("sau khi chết hiệp mạt đầy máu khí phục sinh", "Sau khi tử vong, cuối hiệp hồi sinh đầy khí huyết");
        if (finalStr.contains("sự kiện thời gian bên trong tính gộp lại nạp tiền thỏa mãn dưới đây hạn mức")) finalStr = finalStr.replace("sự kiện thời gian bên trong tính gộp lại nạp tiền thỏa mãn dưới đây hạn mức", "Trong thời gian hoạt động, tích lũy nạp đạt các mức sau");
        if (finalStr.contains("hiện tại cảnh giới đã đạt máy chủ tối đa")) finalStr = finalStr.replace("hiện tại cảnh giới đã đạt máy chủ tối đa", "Cảnh giới hiện tại đã đạt giới hạn máy chủ");
        if (finalStr.contains("hiện tại cấp độ đã đạt máy chủ tối đa")) finalStr = finalStr.replace("hiện tại cấp độ đã đạt máy chủ tối đa", "Cấp độ hiện tại đã đạt giới hạn máy chủ");
        if (finalStr.contains("đã vượt qua tăng lên cảnh giới công đức")) finalStr = finalStr.replace("đã vượt qua tăng lên cảnh giới công đức", "đã vượt mức công đức đột phá cảnh giới");
        if (finalStr.contains("đã vượt qua nâng cấp kinh nghiệm")) finalStr = finalStr.replace("đã vượt qua nâng cấp kinh nghiệm", "đã vượt mức kinh nghiệm thăng cấp");
        if (finalStr.contains("tấn công tăng lên")) finalStr = finalStr.replace("tấn công tăng lên", "tấn công tăng");
        if (finalStr.contains("phòng thủ tăng lên")) finalStr = finalStr.replace("phòng thủ tăng lên", "phòng thủ tăng");
        if (finalStr.contains("thú cưng")) finalStr = finalStr.replace("thú cưng", "linh thú");
        if (finalStr.contains("phần trăm ba mươi")) finalStr = finalStr.replace("phần trăm ba mươi", "30%");
        if (finalStr.contains("phần trăm hai mươi")) finalStr = finalStr.replace("phần trăm hai mươi", "20%");
        if (finalStr.contains("phần trăm mười")) finalStr = finalStr.replace("phần trăm mười", "10%");
        if (finalStr.contains("phần trăm bốn mươi")) finalStr = finalStr.replace("phần trăm bốn mươi", "40%");
        if (finalStr.contains("phần trăm năm mươi")) finalStr = finalStr.replace("phần trăm năm mươi", "50%");
        if (finalStr.contains("phần trăm sáu mươi")) finalStr = finalStr.replace("phần trăm sáu mươi", "60%");
        if (finalStr.contains("phần trăm bảy mươi")) finalStr = finalStr.replace("phần trăm bảy mươi", "70%");
        if (finalStr.contains("phần trăm tám mươi")) finalStr = finalStr.replace("phần trăm tám mươi", "80%");
        if (finalStr.contains("phần trăm chín mươi")) finalStr = finalStr.replace("phần trăm chín mươi", "90%");
        if (finalStr.contains("phần trăm một trăm")) finalStr = finalStr.replace("phần trăm một trăm", "100%");
        if (finalStr.contains("bày sạp")) finalStr = finalStr.replace("bày sạp", "mở sạp");
        if (finalStr.contains("dạo sạp")) finalStr = finalStr.replace("dạo sạp", "xem sạp");
        if (finalStr.contains("nhất phím thăng cấp")) finalStr = finalStr.replace("nhất phím thăng cấp", "tăng cấp nhanh");
        if (finalStr.contains("nhất phím")) finalStr = finalStr.replace("nhất phím", "nhanh");
        if (finalStr.endsWith(",")) finalStr = finalStr.substring(0, finalStr.length() - 1).trim();
        if (sCache.size() > 8000) sCache.clear();
        sCache.put(text, finalStr);
        Log.i(TAG, "VT: [" + text + "] -> [" + finalStr + "]");
        return finalStr;
    }
}
"""
    write_java("alps/pysound/VietnameseTranslator.java", vt_code)
    
    # Compile with javac
    java_files = []
    for r, d, fs in os.walk(src_dir):
        for f in fs:
            if f.endswith(".java"):
                java_files.append(os.path.join(r, f))
    res = subprocess.run([JAVAC_EXE, "-encoding", "UTF-8", "-source", "8", "-target", "8"] + java_files, capture_output=True, text=True, errors="replace")
    if res.returncode != 0:
        print("Lỗi javac:", res.stderr)
        sys.exit(1)

    # Convert to dex via D8
    class_files = []
    for r, d, fs in os.walk(os.path.join(src_dir, "alps")):
        for f in fs:
            if f.endswith(".class"):
                class_files.append(os.path.join(r, f))
    dex_jar = os.path.join(BUILD_DIR, "vt.jar")
    res = subprocess.run([JAVA_EXE, "-cp", R8_JAR, "com.android.tools.r8.D8", "--output", dex_jar] + class_files, capture_output=True, text=True, errors="replace")
    if res.returncode != 0:
        print("Lỗi D8:", res.stderr)
        sys.exit(1)
        
    # Baksmali to smali
    smali_out = os.path.join(BUILD_DIR, "vt_smali")
    res = subprocess.run([JAVA_EXE, "-jar", BAKSMALI_JAR, "d", dex_jar, "-o", smali_out], capture_output=True, text=True, errors="replace")
    if res.returncode != 0:
        print("Lỗi Baksmali:", res.stderr)
        sys.exit(1)

    # Copy smali files to main smali directory
    target_pysound = os.path.join(BUILD_DIR, "smali", "alps", "pysound")
    source_pysound = os.path.join(smali_out, "alps", "pysound")
    for f in os.listdir(source_pysound):
        shutil.copy2(os.path.join(source_pysound, f), os.path.join(target_pysound, f))
    print("  -> Đã tích hợp lớp VietnameseTranslator.smali thành công.")

def step3_patch_smali(smali_dir):
    print("[3/5] Can thiệp SoundHelper và Tts...")
    pysound_dir = os.path.join(smali_dir, "alps", "pysound")
    
    # 1. Patch SoundHelper.smali
    soundhelper_path = os.path.join(pysound_dir, "SoundHelper.smali")
    with open(soundhelper_path, "r", encoding="utf-8") as f:
        sh_content = f.read()

    # Hook SoundHelper.init(Activity) -> VietnameseTranslator.init(context)
    init_target = "invoke-direct {v0, p0}, Lalps/pysound/SoundHelper;->privateInit(Landroid/app/Activity;)V"
    init_replacement = """invoke-direct {v0, p0}, Lalps/pysound/SoundHelper;->privateInit(Landroid/app/Activity;)V

    invoke-static {p0}, Lalps/pysound/VietnameseTranslator;->init(Landroid/content/Context;)V"""
    sh_content = sh_content.replace(init_target, init_replacement)
        
    # Hook ttsPlay(Ljava/lang/String;)V
    old_call = "invoke-virtual {v0, p0}, Lalps/pysound/Tts;->ttsPlay(Ljava/lang/String;)V"
    hooked_call = """invoke-static {p0}, Lalps/pysound/VietnameseTranslator;->translate(Ljava/lang/String;)Ljava/lang/String;
    move-result-object p0

    invoke-virtual {v0, p0}, Lalps/pysound/Tts;->ttsPlay(Ljava/lang/String;)V"""
    sh_content = sh_content.replace(old_call, hooked_call)
    
    # Hook ttsPlay(Ljava/lang/String;I)V
    old_call2 = "invoke-virtual {p1, p0}, Lalps/pysound/Tts;->ttsPlay(Ljava/lang/String;)V"
    hooked_call2 = """invoke-static {p0}, Lalps/pysound/VietnameseTranslator;->translate(Ljava/lang/String;)Ljava/lang/String;
    move-result-object p0

    invoke-virtual {p1, p0}, Lalps/pysound/Tts;->ttsPlay(Ljava/lang/String;)V"""
    sh_content = sh_content.replace(old_call2, hooked_call2)
    
    # Hook ttsPlayStopOld(Ljava/lang/String;)V
    old_call3 = "invoke-virtual {v0, p0}, Lalps/pysound/Tts;->ttsPlayStopOld(Ljava/lang/String;)V"
    hooked_call3 = """invoke-static {p0}, Lalps/pysound/VietnameseTranslator;->translate(Ljava/lang/String;)Ljava/lang/String;
    move-result-object p0

    invoke-virtual {v0, p0}, Lalps/pysound/Tts;->ttsPlayStopOld(Ljava/lang/String;)V"""
    sh_content = sh_content.replace(old_call3, hooked_call3)
    
    # Hook ttsPlayStopOld(Ljava/lang/String;I)V
    old_call4 = "invoke-virtual {p1, p0}, Lalps/pysound/Tts;->ttsPlayStopOld(Ljava/lang/String;)V"
    hooked_call4 = """invoke-static {p0}, Lalps/pysound/VietnameseTranslator;->translate(Ljava/lang/String;)Ljava/lang/String;
    move-result-object p0

    invoke-virtual {p1, p0}, Lalps/pysound/Tts;->ttsPlayStopOld(Ljava/lang/String;)V"""
    sh_content = sh_content.replace(old_call4, hooked_call4)
    
    # Make isChinese always return true
    sh_content = re.sub(
        r'\.method public static isChinese\(I\)Z[\s\S]*?\.end method',
        """.method public static isChinese(I)Z
    .registers 2
    const/4 v0, 0x1
    return v0
.end method""",
        sh_content
    )
    
    with open(soundhelper_path, "w", encoding="utf-8") as f:
        f.write(sh_content)
    print("  -> Đã hook SoundHelper.init và SoundHelper.ttsPlay.")
    
    # 2. Patch Tts.smali
    tts_path = os.path.join(pysound_dir, "Tts.smali")
    with open(tts_path, "r", encoding="utf-8") as f:
        tts_content = f.read()
        
    tts_content = re.sub(
        r'\.method public isChinese\(\)Z[\s\S]*?\.end method',
        """.method public isChinese()Z
    .registers 2
    const/4 v0, 0x1
    return v0
.end method""",
        tts_content
    )
    
    tts_content = tts_content.replace(
        "sput-boolean v3, Lalps/pysound/Tts;->bIsAndroidLocalLanguageChinese:Z",
        """const/4 v3, 0x1
    sput-boolean v3, Lalps/pysound/Tts;->bIsAndroidLocalLanguageChinese:Z"""
    )

    # Hook Tts.ttsPlay and Tts.ttsPlayStopOld directly
    tts_content = tts_content.replace(
        ".method public ttsPlay(Ljava/lang/String;)V\n    .registers 5",
        """.method public ttsPlay(Ljava/lang/String;)V
    .registers 5
    invoke-static {p1}, Lalps/pysound/VietnameseTranslator;->translate(Ljava/lang/String;)Ljava/lang/String;
    move-result-object p1"""
    )
    tts_content = tts_content.replace(
        ".method public ttsPlayStopOld(Ljava/lang/String;)V\n    .registers 5",
        """.method public ttsPlayStopOld(Ljava/lang/String;)V
    .registers 5
    invoke-static {p1}, Lalps/pysound/VietnameseTranslator;->translate(Ljava/lang/String;)Ljava/lang/String;
    move-result-object p1"""
    )
    
    with open(tts_path, "w", encoding="utf-8") as f:
        f.write(tts_content)
        
    # 3. Patch Tts inner classes to prevent muting
    for fname in os.listdir(pysound_dir):
        if fname.endswith("4.smali") or fname.endswith("3.smali"):
            fpath = os.path.join(pysound_dir, fname)
            with open(fpath, "r", encoding="utf-8") as f:
                content = f.read()
            content = content.replace("if-ne v4, v1, :cond_c0", "nop")
            content = content.replace("if-ne v4, v1, :cond_bb", "nop")
            with open(fpath, "w", encoding="utf-8") as f:
                f.write(content)

    # 4. Patch MainActivity.smali for native UI controls
    main_activity_path = os.path.join(smali_dir, "com", "shouchuang", "pyqp", "MainActivity.smali")
    if os.path.exists(main_activity_path):
        with open(main_activity_path, "r", encoding="utf-8") as f:
            ma_content = f.read()
        ma_content = ma_content.replace(
            ".method public static createBtn(IIIILjava/lang/String;ILjava/lang/String;)V\n    .registers 17",
            """.method public static createBtn(IIIILjava/lang/String;ILjava/lang/String;)V
    .registers 17
    invoke-static {p4}, Lalps/pysound/VietnameseTranslator;->translate(Ljava/lang/String;)Ljava/lang/String;
    move-result-object p4"""
        )
        ma_content = ma_content.replace(
            ".method public static createCheckBox(IIIILjava/lang/String;ZILjava/lang/String;)V\n    .registers 19",
            """.method public static createCheckBox(IIIILjava/lang/String;ZILjava/lang/String;)V
    .registers 19
    invoke-static {p4}, Lalps/pysound/VietnameseTranslator;->translate(Ljava/lang/String;)Ljava/lang/String;
    move-result-object p4"""
        )
        ma_content = ma_content.replace(
            ".method public static createInputField(IIIILjava/lang/String;ZILjava/lang/String;)V\n    .registers 18",
            """.method public static createInputField(IIIILjava/lang/String;ZILjava/lang/String;)V
    .registers 18
    invoke-static {p4}, Lalps/pysound/VietnameseTranslator;->translate(Ljava/lang/String;)Ljava/lang/String;
    move-result-object p4"""
        )
        ma_content = ma_content.replace(
            ".method public static createRadio(IIIILjava/lang/String;IILjava/lang/String;)V\n    .registers 18",
            """.method public static createRadio(IIIILjava/lang/String;IILjava/lang/String;)V
    .registers 18
    invoke-static {p4}, Lalps/pysound/VietnameseTranslator;->translate(Ljava/lang/String;)Ljava/lang/String;
    move-result-object p4"""
        )
        ma_content = ma_content.replace(
            ".method public static startUiInputText(Ljava/lang/String;Ljava/lang/String;Ljava/lang/String;ZII)V\n    .registers 15",
            """.method public static startUiInputText(Ljava/lang/String;Ljava/lang/String;Ljava/lang/String;ZII)V
    .registers 15
    invoke-static {p0}, Lalps/pysound/VietnameseTranslator;->translate(Ljava/lang/String;)Ljava/lang/String;
    move-result-object p0
    invoke-static {p1}, Lalps/pysound/VietnameseTranslator;->translate(Ljava/lang/String;)Ljava/lang/String;
    move-result-object p1"""
        )
        with open(main_activity_path, "w", encoding="utf-8") as f:
            f.write(ma_content)
        print("  -> Đã hook MainActivity native UI controls.")

    # 5. Chặn bộ cài APK tiếng Trung gốc (CuIIPSMobile) và chuyển hướng sang bộ cập nhật Việt hóa
    cu_path = os.path.join(smali_dir, "com", "tencent", "gcloud", "dolphin", "CuIIPSMobile.smali")
    if os.path.exists(cu_path):
        with open(cu_path, "r", encoding="utf-8") as f:
            cu_content = f.read()
        cu_content = re.sub(
            r'\.method public installAPK\(Ljava/lang/String;Ljava/lang/Object;\)I[\s\S]*?\.end method',
            """.method public installAPK(Ljava/lang/String;Ljava/lang/Object;)I
    .registers 4
    invoke-static {p1, p2}, Lalps/pysound/VietnameseTranslator;->onChineseUpdaterIntercepted(Ljava/lang/String;Ljava/lang/Object;)I
    move-result v0
    return v0
.end method""",
            cu_content
        )
        cu_content = re.sub(
            r'\.method public install\(Ljava/lang/String;\)Ljava/lang/String;[\s\S]*?\.end method',
            """.method public install(Ljava/lang/String;)Ljava/lang/String;
    .registers 4
    const/4 v0, 0x0
    invoke-static {p1, v0}, Lalps/pysound/VietnameseTranslator;->onChineseUpdaterIntercepted(Ljava/lang/String;Ljava/lang/Object;)I
    const-string v0, ""
    return-object v0
.end method""",
            cu_content
        )
        cu_content = re.sub(
            r'\.method public slientInstall\(Ljava/lang/String;\)Z[\s\S]*?\.end method',
            """.method public slientInstall(Ljava/lang/String;)Z
    .registers 4
    const/4 v0, 0x0
    invoke-static {p1, v0}, Lalps/pysound/VietnameseTranslator;->onChineseUpdaterIntercepted(Ljava/lang/String;Ljava/lang/Object;)I
    const/4 v0, 0x0
    return v0
.end method""",
            cu_content
        )
        with open(cu_path, "w", encoding="utf-8") as f:
            f.write(cu_content)
        print("  -> Đã chặn CuIIPSMobile.installAPK (bộ cài tiếng Trung gốc) sang bộ cập nhật Việt hóa.")

    print("  -> Đã hoàn tất can thiệp smali.")

def step4_assemble_dex(smali_dir):
    print("[4/5] Đóng gói lại classes.dex...")
    new_dex = os.path.join(BUILD_DIR, "classes.dex")
    cmd = [JAVA_EXE, "-jar", SMALI_JAR, "a", smali_dir, "-o", new_dex]
    res = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
    if res.returncode != 0:
        print("Lỗi Smali:", res.stderr)
        sys.exit(1)
    print("  -> Đóng gói classes.dex thành công.")
    return new_dex

def build_xianxia_game_dict():
    print("  -> Đang biên dịch bảng từ điển chuẩn Tiên Hiệp & Game (Loại bỏ triệt để văn convert thô)...")
    dict_map = {}
    with open(VIET_DICT_SRC, 'r', encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            eq = line.find('=')
            if eq > 0:
                k = line[:eq].strip()
                v = line[eq+1:].strip()
                v_low = v.lower()
                if 'phía chính phủ trò chơi' in v_low: v = v.replace('phía chính phủ trò chơi', 'Ban điều hành game')
                if 'chính phủ trò chơi' in v_low: v = v.replace('chính phủ trò chơi', 'Ban điều hành game')
                if 'phía chính phủ' in v_low: v = v.replace('phía chính phủ', 'Ban điều hành')
                if 'chính phủ' in v_low and k not in ['政府']: v = v.replace('chính phủ', 'Ban điều hành')
                if 'bản địa tập tin' in v_low: v = v.replace('bản địa tập tin', 'tập tin trên máy')
                if 'văn kiện xuất hiện sai lầm' in v_low: v = v.replace('văn kiện xuất hiện sai lầm', 'tập tin xảy ra lỗi')
                if 'không cách nào' in v_low: v = v.replace('không cách nào', 'không thể')
                if 'đổi mới' in v_low: v = v.replace('đổi mới', 'cập nhật')
                if 'tiến hành cập nhật' in v_low: v = v.replace('tiến hành cập nhật', 'cập nhật')
                if 'tiến hành đổi mới' in v_low: v = v.replace('tiến hành đổi mới', 'cập nhật')
                if 'văn kiện' in v_low: v = v.replace('văn kiện', 'tập tin')
                if 'xuất hiện sai lầm' in v_low: v = v.replace('xuất hiện sai lầm', 'xảy ra lỗi')
                if 'mời đi đến' in v_low: v = v.replace('mời đi đến', 'vui lòng đến')
                if 'tổn thương' in v_low and k in ['伤害', '受到的伤害', '造成的伤害', '物理伤害', '法术伤害']:
                    v = v.replace('tổn thương', 'sát thương')
                if 'trúng đích' in v_low: v = v.replace('trúng đích', 'chính xác')
                if 'đón đỡ' in v_low: v = v.replace('đón đỡ', 'đỡ đòn')
                if 'thế hoà' in v_low: v = 'hòa'
                if 'ba lô' in v_low: v = v.replace('ba lô', 'túi đồ')
                if 'răng khách' in v_low: v = 'Nha khách'
                if k == '无暇' and v == 'hoàn mỹ': continue
                if k:
                    dict_map[k] = v

    # 1. Khắc phục triệt để các từ ngữ bị convert thành văn phong chính trị / thô thiển
    dict_map.update({
        '官方': 'Ban điều hành',
        '游戏官方': 'Ban điều hành game',
        '官方QQ群': 'Nhóm QQ chính thức',
        '官方群': 'Nhóm chính thức',
        '官方微信': 'WeChat chính thức',
        '官方网站': 'Trang chủ chính thức',
        '官网': 'Trang chủ chính thức',
        '官方公告': 'Thông báo chính thức',
        '官方邮箱': 'Hòm thư chính thức',
        '更新': 'cập nhật',
        '更新包': 'gói cập nhật',
        '下载更新包': 'tải gói cập nhật',
        '下载更新': 'tải bản cập nhật',
        '正在下载更新': 'đang tải bản cập nhật',
        '更新公告': 'thông báo cập nhật',
        '检查更新': 'kiểm tra cập nhật',
        '正在检查更新': 'đang kiểm tra cập nhật',
        '正在更新': 'đang cập nhật',
        '更新完成': 'cập nhật hoàn tất',
        '更新成功': 'cập nhật thành công',
        '更新失败': 'cập nhật thất bại',
        '无法进行更新': 'không thể cập nhật',
        '无法更新': 'không thể cập nhật',
        '进行更新': 'cập nhật',
        '下载安装完整版': 'tải và cài đặt bản đầy đủ',
        '已经是最新版': 'Đã là phiên bản mới nhất',
        '已经是最新版本': 'Đã là phiên bản mới nhất',
        '最新版本': 'Phiên bản mới nhất',
        '最新版': 'Phiên bản mới nhất',
        '当前版本': 'Phiên bản hiện tại',
        '当前程序版本': 'Phiên bản chương trình hiện tại',
        '最新程序版本': 'Phiên bản chương trình mới nhất',
        '开始游戏按钮': 'Nút Bắt đầu game',
        '选择服务器按钮': 'Nút Chọn máy chủ',
        '下载': 'tải về',
        '安装': 'cài đặt',
        '安装失败': 'cài đặt thất bại',
        '安装成功': 'cài đặt thành công',
        '无法': 'không thể',
        '进行': '',
        '正在': 'đang ',
        '出现错误': 'xảy ra lỗi',
        '网络': 'mạng',
        '网络连接': 'kết nối mạng',
        '网络异常': 'kết nối mạng bất thường',
        '无法连接服务器': 'không thể kết nối máy chủ',
        '正在连接服务器': 'đang kết nối máy chủ',
        '服务器维护中': 'máy chủ đang bảo trì',
        '群': 'nhóm',
        '背包': 'túi đồ',
        '背包已满': 'túi đồ đã đầy',
        '已满': 'đã đầy',
        '已达上限': 'đã đạt giới hạn',
        '次数已达上限': 'hết số lượt quy định',
        '确定': 'xác nhận',
        '取消': 'hủy',
        '关闭': 'đóng',
        '提示': 'thông báo',
        '设置': 'cài đặt',
        '充值': 'nạp tiền',
        '角色': 'nhân vật',
        '选择角色': 'chọn nhân vật',
        '创建角色': 'tạo nhân vật',
        '账号登录': 'đăng nhập tài khoản',
        '密码输入': 'nhập mật khẩu',
        '进入游戏': 'vào game',
        '正在进入游戏': 'đang vào game',
        '退出游戏': 'thoát game',
        '开始游戏': 'bắt đầu game',
        '返回游戏': 'quay lại game',
        '返回主城': 'về thành chính',
        '返回宗门': 'về tông môn',
        'com或官方QQ群下载安装完整版': 'hoặc Nhóm QQ chính thức tải và cài đặt bản đầy đủ',
        '仙石加入官方QQ群': 'Tiên thạch gia nhập Nhóm QQ chính thức',
        '上半屏下滑退出游戏': 'Vuốt xuống nửa màn hình trên để thoát game'
    })

    # 2. Toàn bộ 86 Tên nhân vật (NPC Roles) chuẩn Tiên Hiệp
    role_translations = {
        '东部妖族大长老•占罗星': 'Đại trưởng lão Yêu tộc phía đông - Chiêm La Tinh',
        '主事大人•陆奇峰': 'Chủ sự đại nhân - Lục Kỳ Phong',
        '九头金鹏王': 'Cửu Đầu Kim Bằng Vương',
        '交易行老板•贾贵': 'Chủ tiệm Giao dịch - Giả Quý',
        '仙兽使者•贝贝': 'Sứ giả Tiên thú - Bối Bối',
        '仙盟代表•罗浩然': 'Đại diện Tiên Minh - La Hạo Nhiên',
        '休门使者': 'Sứ giả Hưu Môn',
        '伤门使者': 'Sứ giả Thương Môn',
        '凌云界精灵•小双': 'Tinh linh Lăng Vân Giới - Tiểu Song',
        '凌云界精灵•小天': 'Tinh linh Lăng Vân Giới - Tiểu Thiên',
        '凶兽•雪牛': 'Hung thú - Tuyết Ngưu',
        '原生雪鬼': 'Tuyết Quỷ nguyên sinh',
        '四臂妖狼': 'Tứ Tý Yêu Lang',
        '回天营主事•陆奇峰': 'Chủ sự Hồi Thiên Doanh - Lục Kỳ Phong',
        '地火凶兽': 'Địa Hỏa hung thú',
        '地火龙蛇兽': 'Địa Hỏa Long Xà Thú',
        '天一居士': 'Thiên Nhất cư sĩ',
        '妖族大长老•占罗星': 'Đại trưởng lão Yêu tộc - Chiêm La Tinh',
        '妖族少女•猗与': 'Thiếu nữ Yêu tộc - Y Dữ',
        '妖族智者•普风': 'Trí giả Yêu tộc - Phổ Phong',
        '妖狐王•心月': 'Yêu Hồ Vương - Tâm Nguyệt',
        '妖狼王•蚀孤': 'Yêu Lang Vương - Thực Cô',
        '孙俱行': 'Tôn Câu Hành',
        '家园管家': 'Quản gia gia viên',
        '帮派师爷': 'Sư gia bang phái',
        '开门使者': 'Sứ giả Khai Môn',
        '惊门使者': 'Sứ giả Kinh Môn',
        '捣乱的灰熊': 'Gấu xám quấy rối',
        '斋航仙子': 'Trai Hàng tiên tử',
        '斋航仙子•妃暄': 'Trai Hàng tiên tử - Phi Huyên',
        '无尘洞大宗师•孙俱行': 'Đại tông sư Vô Trần Động - Tôn Câu Hành',
        '无尘洞弟子': 'Đệ tử Vô Trần Động',
        '无尘洞管事': 'Quản sự Vô Trần Động',
        '景门使者': 'Sứ giả Cảnh Môn',
        '月华林主人•百叶飘踪': 'Chủ nhân Nguyệt Hoa Lâm - Bách Diệp Phiêu Tung',
        '杜门使者': 'Sứ giả Đỗ Môn',
        '死门使者': 'Sứ giả Tử Môn',
        '活动使者•纳兰巧烟': 'Sứ giả sự kiện - Nạp Lan Xảo Yên',
        '潮音湖仙主•洛珈岚': 'Tiên chủ Triều Âm Hồ - Lạc Già Lam',
        '潮音湖驻守弟子': 'Đệ tử trú thủ Triều Âm Hồ',
        '火云山侠王•摩诃千仞': 'Hiệp vương Hỏa Vân Sơn - Ma Ha Thiên Nhận',
        '牙客': 'Nha khách',
        '猎魔队长': 'Đội trưởng săn ma',
        '猎魔队长•薛凯': 'Đội trưởng săn ma - Tiết Khải',
        '玉虚山长•苍冥子': 'Sơn trưởng Ngọc Hư - Thương Minh Tử',
        '生门使者': 'Sứ giả Sinh Môn',
        '神将•孟章': 'Thần tướng - Mạnh Chương',
        '神将•监兵': 'Thần tướng - Giám Binh',
        '神将•陵光': 'Thần tướng - Lăng Quang',
        '神算子': 'Thần toán tử',
        '福利总管': 'Tổng quản phúc lợi',
        '科举考官•孔元通': 'Khảo quan khoa cử - Khổng Nguyên Thông',
        '系统精灵': 'Tinh linh hệ thống',
        '红娘': 'Hồng Nương',
        '练功房总管': 'Tổng quản phòng luyện công',
        '结拜使者': 'Sứ giả kết bái',
        '腾蛇化身': 'Hóa thân Đằng Xà',
        '药商•许回春': 'Thương nhân dược liệu - Hứa Hồi Xuân',
        '药膳房总管': 'Tổng quản phòng dược thiện',
        '试练化身·无尘': 'Hóa thân thí luyện - Vô Trần',
        '试练化身·月华': 'Hóa thân thí luyện - Nguyệt Hoa',
        '试练化身·潮音': 'Hóa thân thí luyện - Triều Âm',
        '试练化身·火云': 'Hóa thân thí luyện - Hỏa Vân',
        '试练化身·玉虚': 'Hóa thân thí luyện - Ngọc Hư',
        '赏金使者': 'Sứ giả tiền thưởng',
        '赤雀子': 'Xích Tước Tử',
        '路人少女': 'Thiếu nữ qua đường',
        '采药少女': 'Thiếu nữ hái thuốc',
        '门派首席弟子': 'Đệ tử thủ tịch môn phái',
        '雪原鬼族族长': 'Tộc trưởng Quỷ tộc Tuyết Nguyên',
        '雪鬼': 'Tuyết Quỷ',
        '鬼将•旱魃': 'Quỷ tướng - Hạn Bạt',
        '鬼族族长•海莲': 'Tộc trưởng Quỷ tộc - Hải Liên',
        '魔兽': 'Ma thú',
        '魔兽头领•蛮牛': 'Thủ lĩnh ma thú - Man Ngưu',
        '魔化野兽': 'Dã thú ma hóa',
        '魔将•天孤星': 'Ma tướng - Thiên Cô Tinh',
        '魔将血魂': 'Ma tướng Huyết Hồn',
        '魔族之主•陵回': 'Chủ Ma tộc - Lăng Hồi',
        '魔族说客': 'Thuyết khách Ma tộc',
        '魔族长老•任阔远': 'Trưởng lão Ma tộc - Nhậm Khoát Viễn',
        '魔族长老•天伤星': 'Trưởng lão Ma tộc - Thiên Thương Tinh',
        '魔族长老•天残星': 'Trưởng lão Ma tộc - Thiên Tàn Tinh',
        '魔族长老•桑道成': 'Trưởng lão Ma tộc - Tang Đạo Thành',
        '魔神魁首•巫祖': 'Ma thần Khôi thủ - Vu Tổ',
        '魔道长老•桑道成': 'Trưởng lão Ma đạo - Tang Đạo Thành'
    }
    dict_map.update(role_translations)

    # 3. Địa danh, Môn phái, Chủng tộc, Thuật ngữ cốt truyện
    dict_map.update({
        '无瑕城': 'Vô Hà Thành',
        '仙盟话事堂': 'Tiên Minh Thoại Sự Đường',
        '话事堂': 'Thoại Sự Đường',
        '回天营': 'Hồi Thiên Doanh',
        '无尘洞': 'Vô Trần Động',
        '月华林': 'Nguyệt Hoa Lâm',
        '潮音湖': 'Triều Âm Hồ',
        '火云山': 'Hỏa Vân Sơn',
        '烈焰谷': 'Liệt Diễm Cốc',
        '落雪冰原': 'Lạc Tuyết Băng Nguyên',
        '玉虚山': 'Ngọc Hư Sơn',
        '望月岛': 'Vọng Nguyệt Đảo',
        '惊鸿岭': 'Kinh Hồng Lĩnh',
        '迷情境': 'Mê Tình Cảnh',
        '极阴鬼地': 'Cực Âm Quỷ Địa',
        '冰镜': 'Băng Kính',
        '仙盟': 'Tiên Minh',
        '魔族': 'Ma tộc',
        '妖族': 'Yêu tộc',
        '鬼族': 'Quỷ tộc',
        '人族': 'Nhân tộc',
        '魔道': 'Ma đạo',
        '寒蝉玉笛': 'Hàn Thiềm Ngọc Địch',
        '化阴陶土笛': 'Hóa Âm Đào Thổ Địch',
        '百炼妖丹': 'Bách Luyện Yêu Đan',
        '星辰碎片': 'mảnh vỡ tinh thần',
        '星辰石': 'Tinh Thần Thạch',
        '舒血草': 'Thư Huyết Thảo',
        '脱凡丹': 'Thoát Phàm Đan',
        '吸星盘': 'Hấp Tinh Bàn',
        '月华结晶': 'kết tinh Nguyệt Hoa',
        '地烈火焰': 'Địa Liệt Hỏa Diễm',
        '星兵残影': 'tàn ảnh Tinh Binh',
        '出入令牌': 'lệnh bài ra vào',
        '污染的星辰石': 'Tinh Thần Thạch bị ô nhiễm',
        '远古妖丹胚胎': 'phôi thai yêu đan viễn cổ',
        '四臂妖狼': 'Tứ Tý Yêu Lang',
        '地火龙蛇兽': 'Địa Hỏa Long Xà Thú',
        '地火凶兽': 'Địa Hỏa hung thú',
        '九头金鹏王': 'Cửu Đầu Kim Bằng Vương',
        '狂化野猪': 'heo rừng cuồng hóa',
        '狂化山猪': 'heo rừng cuồng hóa',
        '捣乱的灰熊': 'gấu xám quấy rối',
        '火焰巨剑': 'Hỏa Diễm Cự Kiếm',
        '巨剑': 'Cự Kiếm',
        '制符': 'chế phù',
        '炼丹': 'luyện đan',
        '炼气': 'luyện khí',
        '炼器': 'luyện khí',
        '剑气': 'kiếm khí',
        '刀气': 'đao khí',
        '脱凡': 'thoát phàm',
        '脱凡丹': 'Thoát Phàm Đan',
        '筑基': 'trúc cơ',
        '金丹': 'kim đan',
        '元婴': 'nguyên anh',
        '化神': 'hóa thần',
        '出窍': 'xuất khiếu',
        '出窍期': 'kỳ Xuất Khiếu',
        '出窍期修士': 'tu sĩ kỳ Xuất Khiếu',
        '分神': 'phân thần',
        '炼虚': 'luyện hư',
        '合体': 'hợp thể',
        '洞虚': 'động hư',
        '大乘': 'đại thừa',
        '渡劫': 'độ kiếp',
        '飞升': 'phi thăng',
        '掌柜': 'trưởng quỹ',
        '黄药师': 'Hoàng Dược Sư',
        '李老板': 'Lý Lão Bản',
        '药师': 'dược sư',
        '老板': 'lão bản',
        '乾坤袋': 'túi càn khôn',
        '储物袋': 'túi trữ vật',
        '灵石': 'linh thạch',
        '仙晶': 'tiên tinh',
        '灵晶': 'linh tinh',
        '仙石': 'tiên thạch',
        '法宝': 'pháp bảo',
        '灵宝': 'linh bảo',
        '仙宝': 'tiên bảo',
        '神兵': 'thần binh',
        '仙器': 'tiên khí',
        '神器': 'thần khí',
        '灵器': 'linh khí',
        '法器': 'pháp khí',
        '宝物': 'bảo vật',
        '道友': 'đạo hữu',
        '仙友': 'tiên hữu',
        '宗门': 'tông môn',
        '师尊': 'sư tôn',
        '徒儿': 'đồ nhi',
        '丹田': 'đan điền',
        '经脉': 'kinh mạch',
        '神识': 'thần thức',
        '功法': 'công pháp',
        '心法': 'tâm pháp',
        '身法': 'thân pháp',
        '灵根': 'linh căn',
        '天灵根': 'thiên linh căn',
        '天劫': 'thiên kiếp',
        '雷劫': 'lôi kiếp',
        '洞府': 'động phủ',
        '灵兽': 'linh thú',
        '神兽': 'thần thú',
        '妖兽': 'yêu thú',
        '御剑': 'ngự kiếm',
        '御剑飞行': 'ngự kiếm phi hành',
        '阵法': 'trận pháp',
        '禁制': 'cấm chế',
        '傀儡': 'khôi lỗi',
        '符箓': 'phù lục',
        '鼎炉': 'đỉnh lô',
        '炉鼎': 'lô đỉnh',
        '丹炉': 'lò luyện đan'
    })

    # 4. Thành ngữ, khẩu ngữ, quán ngữ Tiên Hiệp & hội thoại
    dict_map.update({
        '举手之劳': 'tiện tay mà thôi',
        '无暇分身': 'không thể phân thân',
        '大名鼎鼎': 'danh tiếng lẫy lừng',
        '所为何事': 'có việc gì',
        '赏金任务': 'nhiệm vụ tiền thưởng',
        '赏金猎人': 'thợ săn tiền thưởng',
        '抓紧时间': 'tranh thủ thời gian',
        '活地图': 'bản đồ sống',
        '不好意思': 'thật ngại quá',
        '童叟无欺': 'uy tín hàng đầu',
        '义不容辞': 'không thể chối từ',
        '幸不辱命': 'may mắn hoàn thành sứ mệnh',
        '繁文缛节': 'lễ tiết phiền toái',
        '忙的一锅粥': 'bận tối mắt tối mũi',
        '大伤元气': 'nguyên khí đại thương',
        '雷霆一击': 'đòn sấm sét',
        '搭把手': 'giúp một tay',
        '山雨欲来': 'gió giục mây vần',
        '风华正茂': 'phong hoa chính mậu',
        '重情重义': 'trọng tình trọng nghĩa',
        '将计就计': 'tương kế tựu kế',
        '自以为是': 'tự cho là đúng',
        '破罐破摔': 'đập nồi chìm thuyền',
        '心灰意冷': 'nản lòng thoái chí',
        '大相径庭': 'hoàn toàn khác biệt',
        '神不知鬼不觉': 'thần không biết quỷ không hay',
        '面生': 'lạ mặt',
        '迷路了': 'bị lạc đường',
        '怎么走': 'đi như thế nào',
        '十几年了': 'mười mấy năm rồi',
        '在下是': 'Tại hạ là',
        '有要事': 'có việc quan trọng',
        '魔族无小事': 'việc Ma tộc không thể xem nhẹ',
        '再谨慎都是应该的': 'cẩn thận hơn nữa cũng là nên làm',
        '打不过你': 'đánh không lại ngươi',
        '打不过': 'đánh không lại',
        '你赢了': 'ngươi thắng rồi',
        '你输了': 'ngươi thua rồi',
        '实力也不过如此': 'thực lực chẳng qua cũng chỉ đến thế',
        '不过如此': 'chẳng qua cũng chỉ đến thế',
        '平局': 'hòa',
        '请选择操作': 'Vui lòng chọn thao tác',
        '请选择': 'Vui lòng chọn',
        '是否确定': 'Có xác nhận',
        '确定要': 'xác nhận muốn ',
        '我看你': 'ta thấy ngươi',
        '你看下': 'ngươi xem qua',
        '我这就去': 'ta đi ngay đây',
        '我现在就去': 'ta đi ngay bây giờ',
        '我现在就': 'ta bây giờ ',
        '这就去办': 'đi làm ngay đây',
        '快去破解其他阵眼吧': 'Mau đi phá giải mắt trận khác đi!',
        '等一下再过来吧': 'Đợi một lát rồi quay lại nhé',
        '吃了熊心豹子胆': 'ăn gan hùm mật gấu',
        '硬着头皮': 'cắn răng chịu đựng',
        '暗中调查': 'âm thầm điều tra',
        '事关重大': 'chuyện này hệ trọng',
        '人各有志': 'mỗi người một chí',
        '无可奉告': 'không có gì để nói',
        '休得无礼': 'chớ có vô lễ',
        '放肆': 'phóng túng',
        '大胆': 'to gan',
        '好自为之': 'tự giải quyết cho tốt',
        '后会有期': 'hẹn ngày tái ngộ',
        '多谢少侠': 'đa tạ thiếu hiệp',
        '少侠客气': 'thiếu hiệp khách sáo rồi'
    })

    # 5. Tự động sinh hàng nghìn cụm từ đảo ngữ Tiên Hiệp ([Phẩm cấp] [Danh từ] -> [Danh từ] [Phẩm cấp])
    qualifiers = {
        '初级': 'sơ cấp', '中级': 'trung cấp', '高级': 'cao cấp', '顶级': 'đỉnh cấp', '特级': 'đặc cấp',
        '下品': 'hạ phẩm', '中品': 'trung phẩm', '上品': 'thượng phẩm', '极品': 'cực phẩm',
        '绝品': 'tuyệt phẩm', '神品': 'thần phẩm', '圣品': 'thánh phẩm', '仙品': 'tiên phẩm',
        '一阶': 'nhất giai', '二阶': 'nhị giai', '三阶': 'tam giai', '四阶': 'tứ giai',
        '五阶': 'ngũ giai', '六阶': 'lục giai', '七阶': 'thất giai', '八阶': 'bát giai', '九阶': 'cửu giai',
        '一品': 'nhất phẩm', '二品': 'nhị phẩm', '三品': 'tam phẩm', '四品': 'tứ phẩm',
        '五品': 'ngũ phẩm', '六品': 'lục phẩm', '七品': 'thất phẩm', '八品': 'bát phẩm', '九品': 'cửu phẩm',
        '黄阶': 'Hoàng giai', '玄阶': 'Huyền giai', '地阶': 'Địa giai', '天阶': 'Thiên giai', '神阶': 'Thần giai',
        '白色': 'trắng', '绿色': 'lục', '蓝色': 'lam', '紫色': 'tím', '橙色': 'cam', '金色': 'hoàng kim', '红色': 'đỏ'
    }

    nouns = {
        '功法': 'công pháp', '心法': 'tâm pháp', '身法': 'thân pháp', '剑法': 'kiếm pháp', '刀法': 'đao pháp',
        '枪法': 'thương pháp', '拳法': 'quyền pháp', '掌法': 'chưởng pháp', '指法': 'chỉ pháp', '腿法': 'cước pháp',
        '阵法': 'trận pháp', '遁法': 'độn pháp', '秘术': 'bí thuật', '神通': 'thần thông',
        '丹药': 'đan dược', '灵药': 'linh dược', '仙药': 'tiên dược', '灵草': 'linh thảo', '仙草': 'tiên thảo',
        '灵石': 'linh thạch', '仙晶': 'tiên tinh', '灵晶': 'linh tinh', '仙石': 'tiên thạch',
        '法宝': 'pháp bảo', '灵宝': 'linh bảo', '仙宝': 'tiên bảo', '神兵': 'thần binh', '仙器': 'tiên khí',
        '神器': 'thần khí', '灵器': 'linh khí', '法器': 'pháp khí', '宝物': 'bảo vật',
        '符箓': 'phù lục', '灵符': 'linh phù', '仙符': 'tiên phù',
        '装备': 'trang bị', '武器': 'vũ khí', '防具': 'phòng cụ', '衣服': 'y phục', '铠甲': 'giáp',
        '头盔': 'mũ', '鞋子': 'giày', '项链': 'dây chuyền', '戒指': 'nhẫn', '腰带': 'đai lưng',
        '护腕': 'hộ uyển', '灵兽': 'linh thú', '神兽': 'thần thú', '妖兽': 'yêu thú', '仙兽': 'tiên thú',
        '坐骑': 'tọa kỵ', '傀儡': 'khôi lỗi', '鼎炉': 'đỉnh lô', '炉鼎': 'lô đỉnh', '丹炉': 'lò luyện đan'
    }

    for q_zh, q_vn in qualifiers.items():
        for n_zh, n_vn in nouns.items():
            dict_map[q_zh + n_zh] = f'{n_vn} {q_vn}'

    # 6. Đảo ngữ chỉ số thuộc tính & chiến đấu
    dict_map.update({
        '物理攻击': 'tấn công vật lý',
        '法术攻击': 'tấn công phép',
        '物理防御': 'phòng thủ vật lý',
        '法术防御': 'phòng thủ phép',
        '攻击力': 'tấn công',
        '防御力': 'phòng thủ',
        '生命值': 'sinh lực',
        '法力值': 'pháp lực',
        '真气值': 'chân khí',
        '移动速度': 'tốc độ di chuyển',
        '攻击速度': 'tốc độ đánh',
        '施法速度': 'tốc độ niệm phép',
        '暴击率': 'tỷ lệ chí mạng',
        '暴击伤害': 'sát thương chí mạng',
        '闪避率': 'tỷ lệ né tránh',
        '命中率': 'tỷ lệ chính xác',
        '格挡率': 'tỷ lệ đỡ đòn',
        '破防率': 'tỷ lệ phá phòng',
        '吸血率': 'tỷ lệ hút máu',
        '反伤率': 'tỷ lệ phản thương',
        '冷却时间': 'thời gian hồi chiêu',
        '冷却缩减': 'giảm hồi chiêu'
    })

    # 7. Thao tác một chạm (一键)
    dict_map.update({
        '一键领取': 'nhận nhanh',
        '一键出售': 'bán nhanh',
        '一键强化': 'cường hóa nhanh',
        '一键装备': 'mặc nhanh',
        '一键穿戴': 'mặc nhanh',
        '一键卸下': 'tháo nhanh',
        '一键脱下': 'tháo nhanh',
        '一键整理': 'sắp xếp nhanh',
        '一键分解': 'phân giải nhanh',
        '一键合成': 'hợp thành nhanh',
        '一键升级': 'nâng cấp nhanh',
        '一键学习': 'học nhanh',
        '一键施水': 'tưới nước nhanh',
        '一键施水成功': 'tưới nước nhanh thành công',
        '一键吞噬': 'nuốt nhanh',
        '一键分配': 'phân phối nhanh',
        '一键扫荡': 'quét nhanh',
        '一键完成': 'hoàn thành nhanh'
    })

    # 8. Điều kiện tài nguyên thiếu hụt & giới hạn
    dict_map.update({
        '灵石不足': 'không đủ linh thạch',
        '仙石不足': 'không đủ tiên thạch',
        '仙晶不足': 'không đủ tiên tinh',
        '铜币不足': 'không đủ tiền đồng',
        '金币不足': 'không đủ vàng',
        '银两不足': 'không đủ bạc',
        '修为不足': 'không đủ tu vi',
        '境界不足': 'chưa đủ cảnh giới',
        '等级不足': 'chưa đủ cấp',
        '材料不足': 'thiếu nguyên liệu',
        '真气不足': 'không đủ chân khí',
        '法力不足': 'không đủ pháp lực',
        '气血不足': 'không đủ khí huyết',
        '体力不足': 'không đủ thể lực',
        '精力不足': 'không đủ tinh lực',
        '次数不足': 'hết lượt'
    })

    # 9. Đảo ngữ hành vi [Đối tượng] + [Hành động] -> [Hành động] + [Đối tượng]
    dict_map.update({
        '角色选择': 'chọn nhân vật',
        '角色创建': 'tạo nhân vật',
        '账号登录': 'đăng nhập tài khoản',
        '密码输入': 'nhập mật khẩu',
        '背包整理': 'sắp xếp túi đồ',
        '装备强化': 'cường hóa trang bị',
        '装备精炼': 'tinh luyện trang bị',
        '装备镶嵌': 'khảm nạm trang bị',
        '装备分解': 'phân giải trang bị',
        '法宝升级': 'nâng cấp pháp bảo',
        '灵兽培养': 'bồi dưỡng linh thú',
        '仙府升级': 'nâng cấp tiên phủ',
        '宗门建设': 'xây dựng tông môn',
        '丹药炼制': 'luyện chế đan dược',
        '符箓制作': 'chế tác phù lục'
    })

    # 10. Trích xuất toàn bộ Buff từ Buff.bytes và chuyển dịch chuẩn xác
    try:
        with zipfile.ZipFile(INPUT_APK, 'r') as z:
            if 'assets/Tables/Buff.bytes' in z.namelist():
                raw_buff = lzma.decompress(z.read('assets/Tables/Buff.bytes'))
                buff_descs = {
                    '坚盾': 'Kiên Thuẫn',
                    '寒冰屏障': 'Hàn Băng Bình Chướng',
                    '复苏之雨': 'Phục Tô Chi Vũ',
                    '木灵气息': 'Mộc Linh Khí Tức',
                    '崩裂': 'Băng Liệt',
                    '隐身': 'Ẩn Thân',
                    '金木封印': 'Kim Mộc Phong Ấn',
                    '水火封印': 'Thủy Hỏa Phong Ấn',
                    '封印': 'Phong Ấn',
                    '混乱': 'Hỗn Loạn',
                    '昏睡': 'Hôn Thụy',
                    '束魂夺魄': 'Thúc Hồn Đoạt Phách',
                    '休息': 'Nghỉ ngơi',
                    '明镜止水': 'Minh Kính Chỉ Thủy',
                    '增灵诀': 'Tăng Linh Quyết',
                    '降灵咒': 'Hàng Linh Chú',
                    '坚盾诀': 'Kiên Thuẫn Quyết',
                    '破盾咒': 'Phá Thuẫn Chú',
                    '强力诀': 'Cường Lực Quyết',
                    '虚弱咒': 'Hư Nhược Chú',
                    '乘风诀': 'Thừa Phong Quyết',
                    '流沙咒': 'Lưu Sa Chú',
                    '妙手仁心': 'Diệu Thủ Nhân Tâm',
                    '讳疾忌医': 'Húy Tật Kỵ Y',
                    '慈航在心': 'Từ Hàng Tại Tâm',
                    '头昏眼花': 'Đầu Hôn Nhãn Hoa',
                    '蕴灵诀': 'Uẩn Linh Quyết',
                    '绝灵咒': 'Tuyệt Linh Chú',
                    '固元诀': 'Cố Nguyên Quyết',
                    '败血咒': 'Bại Huyết Chú',
                    '高级保命': 'Bảo Mệnh Cao Cấp',
                    '保命': 'Bảo Mệnh',
                    '高级神佑复生': 'Thần Hựu Phục Sinh Cao Cấp',
                    '神佑复生': 'Thần Hựu Phục Sinh',
                    '高级反击': 'Phản Kích Cao Cấp',
                    '反击': 'Phản Kích',
                    '高级吸血': 'Hút Máu Cao Cấp',
                    '吸血': 'Hút Máu',
                    '高级连击': 'Liên Kích Cao Cấp',
                    '连击': 'Liên Kích',
                    '高级必杀': 'Tất Sát Cao Cấp',
                    '必杀': 'Tất Sát',
                    '凤之魂': 'Phượng Chi Hồn',
                    '经纬尽失': 'Kinh Vĩ Tận Thất',
                    '追魂': 'Truy Hồn',
                    '神照': 'Thần Chiếu',
                    '业障缠身': 'Nghiệp Chướng Quấn Thân',
                    '生命绽放': 'Sinh Mệnh Trở Nở',
                    '百折不挠': 'Bách Chiết Bất Nao',
                    '满月': 'Mãn Nguyệt',
                    '暴走': 'Bạo Tẩu',
                    '草毒': 'Thảo Độc',
                    '蚁毒': 'Cực Độc Kiến',
                    '火毒': 'Hỏa Độc',
                    '枯木逢春': 'Khô Mộc Phùng Xuân',
                    '晕眩': 'Choáng Váng',
                    '灼伤': 'Thiêu Đốt',
                    '冰冻': 'Băng Đóng',
                    '破甲': 'Phá Giáp',
                    '狂暴': 'Cuồng Bạo',
                    '护盾': 'Hộ Thuẫn',
                    '复活': 'Hồi Sinh',
                    '不会被封印或混乱': 'Không bị phong ấn hoặc hỗn loạn',
                    '不会被暴击': 'Không bị bạo kích',
                    '不可使用所有技能、防御、道具、召唤': 'Cấm dùng toàn bộ kỹ năng, phòng thủ, đạo cụ, triệu hoán',
                    '不可使用金系和木系技能': 'Cấm dùng kỹ năng hệ Kim và hệ Mộc',
                    '不可使用门派技能': 'Cấm dùng kỹ năng Môn Phái',
                    '不可被复活': 'Không thể hồi sinh',
                    '不能使用水系和火系技能': 'Cấm dùng kỹ năng hệ Thủy và hệ Hỏa',
                    '不能被攻击': 'Không thể bị tấn công',
                    '不能被攻击、不可使用普攻以外的技能': 'Không thể bị tấn công, cấm dùng kỹ năng ngoài đòn đánh thường',
                    '伤害减免': 'Miễn giảm sát thương',
                    '伤害提升': 'Tăng sát thương',
                    '使用普攻优先随机攻击友方': 'Đánh thường ưu tiên ngẫu nhiên tấn công đồng đội',
                    '使用普通物理攻击时，百分之五十五概率对目标连续攻击2次；拥有此技能则对敌的所有伤害结果减少百分之十': 'Khi đánh thường vật lý, có 55% xác suất liên kích mục tiêu 2 lần; mang kỹ năng này giảm 10% tổng sát thương lên kẻ địch',
                    '使用普通物理攻击时，百分之四十五概率对目标连续攻击2次；拥有此技能则对敌的所有伤害结果减少百分之十五': 'Khi đánh thường vật lý, có 45% xác suất liên kích mục tiêu 2 lần; mang kỹ năng này giảm 15% tổng sát thương lên kẻ địch',
                    '使用治疗技能效果提高百分之三十': 'Hiệu quả kỹ năng trị liệu tăng 30%',
                    '使用治疗技能效果降低百分之三十': 'Hiệu quả kỹ năng trị liệu giảm 30%',
                    '使用治疗技能效果降低百分之四十五': 'Hiệu quả kỹ năng trị liệu giảm 45%',
                    '使用治疗技能效果降低百分之百': 'Hiệu quả kỹ năng trị liệu giảm 100%',
                    '使用火系技能作用目标+1': 'Kỹ năng hệ Hỏa tăng thêm 1 mục tiêu tác dụng',
                    '免疫伤害': 'Miễn nhiễm sát thương',
                    '免疫伤害，无法行动': 'Miễn nhiễm sát thương, không thể hành động',
                    '免疫负面状态': 'Miễn nhiễm trạng thái bất lợi',
                    '减少150攻击': 'Giảm 150 điểm tấn công',
                    '减少150防御': 'Giảm 150 điểm phòng thủ',
                    '减少百分之10速度': 'Giảm 10% tốc độ',
                    '减少百分之20速度': 'Giảm 20% tốc độ',
                    '减少百分之二十速度': 'Giảm 20% tốc độ',
                    '减少百分之五灵力': 'Giảm 5% linh lực',
                    '减少百分之十灵力': 'Giảm 10% linh lực',
                    '减少被治疗效果百分之三十': 'Giảm 30% hiệu quả trị liệu nhận vào',
                    '减少被治疗效果百分之四十五': 'Giảm 45% hiệu quả trị liệu nhận vào',
                    '受到伤害减少百分之三十': 'Giảm 30% sát thương phải chịu',
                    '受到伤害提升10%': 'Tăng 10% sát thương phải chịu',
                    '受到伤害提升15%': 'Tăng 15% sát thương phải chịu',
                    '受到伤害提升20%': 'Tăng 20% sát thương phải chịu',
                    '受到伤害时有15%概率使伤害变为1': 'Khi chịu sát thương, có 15% xác suất khiến sát thương giảm về 1',
                    '受到伤害时有8%概率使伤害变为1': 'Khi chịu sát thương, có 8% xác suất khiến sát thương giảm về 1',
                    '受到伤害逐渐降低': 'Sát thương phải chịu giảm dần theo thời gian',
                    '受到伤害降低10%': 'Giảm 10% sát thương phải chịu',
                    '受到伤害降低20%': 'Giảm 20% sát thương phải chịu',
                    '受到伤害降低30%': 'Giảm 30% sát thương phải chịu',
                    '受到伤害降低40%': 'Giảm 40% sát thương phải chịu',
                    '受到伤害降低50%': 'Giảm 50% sát thương phải chịu',
                    '受到伤害降低60%': 'Giảm 60% sát thương phải chịu',
                    '受到伤害降低70%': 'Giảm 70% sát thương phải chịu',
                    '受到伤害降低80%': 'Giảm 80% sát thương phải chịu',
                    '受到伤害降低95%': 'Giảm 95% sát thương phải chịu',
                    '受到伤害降低百分之九十': 'Giảm 90% sát thương phải chịu',
                    '受到土系技能攻击时必定将所收伤害的50%转回恢复自身血气': 'Khi chịu kỹ năng hệ Thổ tấn công, 100% chuyển hóa 50% sát thương thành hồi phục khí huyết bản thân',
                    '受到土系技能攻击时有百分之二十概率将所受伤害转为恢复自身血气': 'Khi chịu kỹ năng hệ Thổ tấn công, có 20% xác suất chuyển hóa sát thương thành hồi phục khí huyết bản thân',
                    '受到土系技能攻击时有百分之二十概率将所受伤害转为恢复自身血气，但是木系抗性减少30': 'Khi chịu kỹ năng hệ Thổ tấn công có 20% xác suất chuyển hóa sát thương thành hồi phục khí huyết, nhưng kháng hệ Mộc giảm 30 điểm',
                    '受到木系技能攻击时有百分之二十概率将所受伤害转为恢复自身血气，': 'Khi chịu kỹ năng hệ Mộc tấn công, có 20% xác suất chuyển hóa sát thương thành hồi phục khí huyết bản thân',
                    '受到木系技能攻击时有百分之二十概率将所受伤害转为恢复自身血气，但是金系抗性减少30': 'Khi chịu kỹ năng hệ Mộc tấn công có 20% xác suất chuyển hóa sát thương thành hồi phục khí huyết, nhưng kháng hệ Kim giảm 30 điểm',
                    '受到水系技能攻击时必定将所收伤害的50%转回恢复自身血气': 'Khi chịu kỹ năng hệ Thủy tấn công, 100% chuyển hóa 50% sát thương thành hồi phục khí huyết bản thân',
                    '受到水系技能攻击时有百分之二十概率将所受伤害转为恢复自身血气': 'Khi chịu kỹ năng hệ Thủy tấn công, có 20% xác suất chuyển hóa sát thương thành hồi phục khí huyết bản thân',
                    '受到水系技能攻击时有百分之二十概率将所受伤害转为恢复自身血气，但是土系抗性减少30': 'Khi chịu kỹ năng hệ Thủy tấn công có 20% xác suất chuyển hóa sát thương thành hồi phục khí huyết, nhưng kháng hệ Thổ giảm 30 điểm',
                    '受到治疗提升': 'Tăng lượng trị liệu nhận vào',
                    '受到治疗降低': 'Giảm lượng trị liệu nhận vào',
                    '受到治疗降低，不可复活': 'Giảm lượng trị liệu nhận vào, không thể hồi sinh',
                    '受到火系技能攻击时有百分之二十概率将所受伤害转为恢复自身血气': 'Khi chịu kỹ năng hệ Hỏa tấn công, có 20% xác suất chuyển hóa sát thương thành hồi phục khí huyết bản thân',
                    '受到火系技能攻击时有百分之二十概率将所受伤害转为恢复自身血气，但是水系抗性减少30': 'Khi chịu kỹ năng hệ Hỏa tấn công có 20% xác suất chuyển hóa sát thương thành hồi phục khí huyết, nhưng kháng hệ Thủy giảm 30 điểm',
                    '受到金系技能攻击时有百分之二十概率将所受伤害转为恢复自身血气，': 'Khi chịu kỹ năng hệ Kim tấn công, có 20% xác suất chuyển hóa sát thương thành hồi phục khí huyết bản thân',
                    '受到金系技能攻击时有百分之二十概率将所受伤害转为恢复自身血气，但是火系抗性减少30': 'Khi chịu kỹ năng hệ Kim tấn công có 20% xác suất chuyển hóa sát thương thành hồi phục khí huyết, nhưng kháng hệ Hỏa giảm 30 điểm',
                    '受攻击时使用普通攻击反击对方': 'Khi bị tấn công, dùng đòn đánh thường để phản kích đối phương',
                    '受攻击时，百分之二十概率使用普通攻击反击对方': 'Khi bị tấn công, có 20% xác suất dùng đòn đánh thường để phản kích đối phương',
                    '受攻击时，百分之四十概率使用普通攻击反击对方': 'Khi bị tấn công, có 40% xác suất dùng đòn đánh thường để phản kích đối phương',
                    '只能使用道具或召唤宠物': 'Chỉ có thể dùng đạo cụ hoặc triệu hoán linh thú',
                    '吸收扔来的雪球': 'Hấp thu cầu tuyết ném tới',
                    '命中降低': 'Giảm độ chính xác',
                    '增加120五行抗性和150五行强化': 'Tăng 120 điểm kháng Ngũ Hành và 150 điểm Cường hóa Ngũ Hành',
                    '增加150点攻击': 'Tăng 150 điểm tấn công',
                    '增加150点防御': 'Tăng 150 điểm phòng thủ',
                    '增加80五行抗性和100五行强化': 'Tăng 80 điểm kháng Ngũ Hành và 100 điểm Cường hóa Ngũ Hành',
                    '增加水强和火强': 'Tăng Cường hóa Thủy và Cường hóa Hỏa',
                    '增加百分之10被治疗效果': 'Tăng 10% hiệu quả trị liệu nhận vào',
                    '增加百分之10速度': 'Tăng 10% tốc độ',
                    '增加百分之20速度': 'Tăng 20% tốc độ',
                    '增加百分之20闪避': 'Tăng 20% né tránh',
                    '增加百分之十灵力': 'Tăng 10% linh lực',
                    '增加被治疗效果百分之三十': 'Tăng 30% hiệu quả trị liệu nhận vào',
                    '增加金强和木强': 'Tăng Cường hóa Kim và Cường hóa Mộc',
                    '增加防御': 'Tăng phòng thủ',
                    '增加防御和攻击': 'Tăng phòng thủ và tấn công',
                    '增强部分招式效果': 'Cường hóa hiệu quả một số chiêu thức',
                    '宠物攻击时，吸取对方所掉血量的百分之三十恢复自身血量': 'Linh thú tấn công hút 30% lượng máu tổn thất của địch để hồi máu bản thân',
                    '宠物攻击时，吸取对方所掉血量的百分之二十恢复自身血量': 'Linh thú tấn công hút 20% lượng máu tổn thất của địch để hồi máu bản thân',
                    '宠物死亡时有百分之二十五概率复活并恢复一点血气值': 'Linh thú tử vong có 25% xác suất hồi sinh và hồi 1 điểm khí huyết',
                    '宠物死亡时有百分之二十概率复活并恢复百分之五十血气值': 'Linh thú tử vong có 20% xác suất hồi sinh và hồi phục 50% khí huyết',
                    '宠物死亡时有百分之二十概率复活并恢复百分之百血气值': 'Linh thú tử vong có 20% xác suất hồi sinh và hồi phục 100% khí huyết',
                    '宠物死亡时有百分之四十概率复活并恢复一点血气值': 'Linh thú tử vong có 40% xác suất hồi sinh và hồi 1 điểm khí huyết',
                    '当前血量降低百分之五十': 'Giảm 50% lượng máu hiện tại',
                    '必定暴击': '100% bạo kích',
                    '恢复15%生命上限血气': 'Hồi phục khí huyết tương đương 15% giới hạn sinh mệnh',
                    '恢复5%生命上限血气': 'Hồi phục khí huyết tương đương 5% giới hạn sinh mệnh',
                    '战斗过程中每回合恢复自身2%的真气值': 'Trong chiến đấu, mỗi hiệp hồi phục 2% chân khí bản thân',
                    '战斗过程中每回合恢复自身2%的血气值': 'Trong chiến đấu, mỗi hiệp hồi phục 2% khí huyết bản thân',
                    '战斗过程中每回合恢复自身4%的真气值': 'Trong chiến đấu, mỗi hiệp hồi phục 4% chân khí bản thân',
                    '战斗过程中每回合恢复自身4%的血气值': 'Trong chiến đấu, mỗi hiệp hồi phục 4% khí huyết bản thân',
                    '扣除当前生命值百分之二十血气': 'Khấu trừ 20% khí huyết theo sinh mệnh hiện tại',
                    '持续受到伤害': 'Liên tục chịu sát thương theo thời gian',
                    '提升百分之十封印抵抗': 'Tăng 10% kháng phong ấn',
                    '攻击提升1000，防御提升1000，必定暴击': 'Tấn công tăng 1000, phòng thủ tăng 1000, 100% bạo kích',
                    '攻击提升500，防御降低400': 'Tấn công tăng 500, phòng thủ giảm 400',
                    '攻击降低100': 'Tấn công giảm 100',
                    '无法使用任何技能': 'Cấm dùng toàn bộ kỹ năng',
                    '无法使用任何指令': 'Không thể thao tác lệnh',
                    '无法行动': 'Không thể hành động',
                    '普通物理攻击时，如果目标被击杀，则随机追击敌方下一个目标；追击的伤害结果为正常伤害的百分之百': 'Khi đánh thường vật lý nếu kết liễu mục tiêu sẽ ngẫu nhiên truy kích mục tiêu kế tiếp của địch; sát thương truy kích bằng 100% sát thương thường',
                    '普通物理攻击时，如果目标被击杀，则随机追击敌方下一个目标；追击的伤害结果为正常的百分之五十': 'Khi đánh thường vật lý nếu kết liễu mục tiêu sẽ ngẫu nhiên truy kích mục tiếp của địch; sát thương truy kích bằng 50% sát thương thường',
                    '死亡可以自动复活，恢复20%生命': 'Tử vong tự động hồi sinh, hồi phục 20% sinh mệnh',
                    '死亡可以自动复活，恢复40%生命': 'Tử vong tự động hồi sinh, hồi phục 40% sinh mệnh',
                    '死亡后回合末满血气复活': 'Sau khi tử vong, cuối hiệp hồi sinh đầy ắp khí huyết',
                    '死亡后复活': 'Hồi sinh sau khi tử vong',
                    '死亡后复活1血气': 'Hồi sinh sau khi tử vong với 1 điểm khí huyết',
                    '死亡时立即半血复活': 'Khi tử vong lập tức hồi sinh với nửa bình máu',
                    '每回合减少一定血气、防御和被治疗效果': 'Mỗi hiệp giảm lượng nhất định khí huyết, phòng thủ và hiệu quả trị liệu nhận vào',
                    '每回合减少百分之七血气上限': 'Mỗi hiệp giảm 7% giới hạn khí huyết',
                    '每回合减少百分之十五当前真气值': 'Mỗi hiệp giảm 15% chân khí hiện tại',
                    '每回合恢复一定真气': 'Mỗi hiệp hồi phục lượng nhất định chân khí',
                    '每回合恢复一定真气值': 'Mỗi hiệp hồi phục lượng nhất định chân khí',
                    '每回合恢复一定血气': 'Mỗi hiệp hồi phục lượng nhất định khí huyết',
                    '每回合恢复一定血气值': 'Mỗi hiệp hồi phục lượng nhất định khí huyết',
                    '每回合末减少一定血气': 'Cuối mỗi hiệp giảm lượng nhất định khí huyết',
                    '每回合末减少一定血气，水土技能真气消耗提升30%': 'Cuối mỗi hiệp giảm lượng nhất định khí huyết, tiêu hao chân khí kỹ năng hệ Thủy - Thổ tăng 30%',
                    '每回合末减少一定血气，金木技能伤害治疗效果降低15%': 'Cuối mỗi hiệp giảm lượng nhất định khí huyết, sát thương và trị liệu kỹ năng hệ Kim - Mộc giảm 15%',
                    '水系和火系命中降低': 'Độ chính xác hệ Thủy và hệ Hỏa giảm',
                    '速度降低': 'Tốc độ giảm',
                    '速度降低20%': 'Tốc độ giảm 20%',
                    '造成伤害加倍': 'Tăng gấp đôi sát thương gây ra',
                    '造成伤害或治疗效果提升10%': 'Sát thương gây ra hoặc hiệu quả trị liệu tăng 10%',
                    '造成伤害提升10%': 'Sát thương gây ra tăng 10%',
                    '造成伤害提升20%': 'Sát thương gây ra tăng 20%',
                    '造成伤害降低10%': 'Sát thương gây ra giảm 10%',
                    '造成伤害降低20%': 'Sát thương gây ra giảm 20%',
                    '造成治疗、伤害、封印成功率提升20%': 'Hiệu quả trị liệu, sát thương và tỷ lệ phong ấn thành công tăng 20%',
                    '金系和木系闪避提升': 'Né tránh hệ Kim và hệ Mộc tăng',
                    '闪避降低百分之二十': 'Né tránh giảm 20%',
                    '防御减少200点': 'Phòng thủ giảm 200 điểm',
                    '防御提升500，攻击降低400': 'Phòng thủ tăng 500, tấn công giảm 400',
                    '防御降低': 'Phòng thủ giảm',
                    '防御降低10%': 'Phòng thủ giảm 10%',
                    '防御降低100': 'Phòng thủ giảm 100',
                    '防御降低100%': 'Phòng thủ giảm 100%',
                    '随机选择技能目标': 'Ngẫu nhiên chọn mục tiêu kỹ năng'
                }
                dict_map.update(buff_descs)
    except Exception as e:
        print("Lưu ý khi đọc Buff.bytes:", e)

    # 11. Trích xuất toàn bộ Lời thoại NPC (NpcDialogue.bytes) và nạp câu thoại hoàn chỉnh
    story_dialogues = {
        '好大口气，也不怕把舌头闪了，本来我还打算少造杀孽，只杀大长老一人，竟然你们都知道了，那就把这些老顽固都杀了。': 'Khẩu khí lớn thật, không sợ trẹo lưỡi sao! Vốn dĩ ta còn định ít tạo sát nghiệp, chỉ lấy mạng một mình đại trưởng lão. Nhưng nếu các ngươi đã biết hết rồi thì đem lũ già cố chấp này chém sạch không tha!',
        '多谢阁下援手，我将当众揭露四臂妖狼罪行，并说服族人加入仙盟，请阁下前往望月岛启动秘法，召唤远古妖丹胚胎，此妖丹只要得到南方地烈火焰的百炼之后，就可真正成丹，化解一切妖力，应该可以令洛仙主苏醒。': 'Đa tạ các hạ ra tay tương trợ! Ta sẽ vạch trần tội trạng của Tứ Tý Yêu Lang trước toàn thể tộc nhân, đồng thời thuyết phục mọi người gia nhập Tiên Minh. Xin mời các hạ tới Vọng Nguyệt Đảo khởi động bí pháp, triệu hoán phôi thai yêu đan viễn cổ. Yêu đan này chỉ cần được ngọn Địa Liệt Hỏa Diễm ở phương nam tôi luyện trăm lần là có thể thực sự thành đan, hóa giải mọi yêu lực, ắt có thể khiến Lạc tiên chủ tỉnh lại.',
        '这就是远古妖丹胚胎啊，看起来没什么出奇的，不管了，还是先带回去给孙前辈。': 'Đây chính là phôi thai yêu đan viễn cổ sao? Trông cũng chẳng có gì đặc biệt. Kệ đi, cứ mang về cho Tôn tiền bối trước đã.',
        '孙前辈，望月岛东部妖族大长老给了我一颗远古妖丹胚胎，他说用南方地烈火焰百炼成丹后让洛仙主服下，应能使其苏醒。': 'Tôn tiền bối, đại trưởng lão Yêu tộc phía đông Vọng Nguyệt Đảo đã trao cho vãn bối một phôi thai yêu đan viễn cổ. Ngài ấy bảo dùng ngọn Địa Liệt Hỏa Diễm ở phương nam luyện đan trăm lần rồi cho Lạc tiên chủ dùng, ắt có thể khiến ngài ấy tỉnh lại.',
        '我有一件事需要你去做，但是你目前实力不够，你先好好磨练下，提升实力后再来找我。': 'Ta có một việc cần ngươi làm, nhưng hiện tại thực lực của ngươi chưa đủ. Hãy đi rèn luyện cho tốt, nâng cao thực lực rồi hẵng quay lại tìm ta.',
        '我有一件事需要你去做。魔道拉拢妖族的同时，也在挑动南方的鬼族和凶兽。此刻距离预估的摩诃师弟苏醒时间虽然不会太久，但被挑动的凶兽恐怕会在师弟苏醒之前就大闹南方。你要去寻找地烈火焰，不妨先去南方山区的火云山，找到陵光神将，协助抵抗凶兽。': 'Ta có một việc cần ngươi làm. Ma đạo khi lôi kéo Yêu tộc thì đồng thời cũng đang xúi giục Quỷ tộc và hung thú ở phương nam. Lúc này khoảng cách tới thời điểm Ma Ha sư đệ dự kiến tỉnh lại tuy không còn xa, song lũ hung thú bị kích động e rằng sẽ đại náo phương nam trước khi sư đệ thức tỉnh. Ngươi muốn tìm Địa Liệt Hỏa Diễm, chi bằng trước tiên hãy tới Hỏa Vân Sơn vùng núi phía nam, tìm Lăng Quang thần tướng để hiệp trợ chống cự hung thú.',
        '恐怕要让你失望了，只有摩诃千仞祖师才知道如何启动并控制烈焰谷中的地裂火焰。不过好在祖师不久之后就会醒来，如果道友不着急的话，不妨稍等一段时日。': 'E rằng phải khiến đạo hữu thất vọng rồi. Chỉ có Ma Ha Thiên Nhận tổ sư mới biết cách khởi động và khống chế Địa Liệt Hỏa Diễm trong Liệt Diễm Cốc. Song may mắn là chẳng bao lâu nữa tổ sư sẽ tỉnh lại, nếu đạo hữu không gấp thì xin đợi thêm ít ngày.',
        '不着急的，正好孙前辈也让我在祖师苏醒之前协助你们抵抗凶兽，理所应该留在此处的。': 'Không gấp đâu ạ. Vừa khéo Tôn tiền bối cũng dặn vãn bối trước khi tổ sư tỉnh lại phải hỗ trợ chư vị chống cự hung thú, vãn bối ở lại nơi này là lẽ đương nhiên.',
        '魔道对凶兽的狂暴化催动已经成功，魔化凶兽•九头金鹏王率领众多飞禽凶兽，正以惊鸿岭为中心四处攻击人族！听说你在回天营待过，那么就麻烦你先协助筹备物资、治疗伤病成员吧。': 'Ma đạo đã thúc đẩy cuồng bạo hóa hung thú thành công, Ma Hóa Hung Thú Cửu Đầu Kim Bằng Vương đang thống lĩnh vô số phi cầm hung thú lấy Kinh Hồng Lĩnh làm trung tâm tứ phía tấn công Nhân tộc! Nghe nói đạo hữu từng ở Hồi Thiên Doanh, vậy phiền đạo hữu trước mắt hỗ trợ chuẩn bị quân nhu, cứu chữa thương binh trong đội.',
        '有这些药材也暂时足够了，现在有新的情况，我们发现有大量飞禽凶兽不断聚集，我怀疑是九头金鹏王那边的指使，所以我们打算突围而出，前去九头金鹏王的巢穴击杀它，不知道友可否帮忙击杀飞禽凶兽，一起向九头金鹏王巢穴突进？': 'Có số dược liệu này cũng tạm thời đủ rồi. Hiện giờ có tình hình mới: chúng tôi phát hiện lượng lớn hung thú phi cầm liên tục tụ tập, tôi ngờ là do Cửu Đầu Kim Bằng Vương sai khiến. Do đó chúng tôi dự định đột phá vòng vây xông thẳng tới sào huyệt tiêu diệt nó. Chẳng hay đạo hữu có thể hiệp trợ diệt trừ phi cầm, cùng tiến đánh sào huyệt Cửu Đầu Kim Bằng Vương được không?',
        '然而我担心魔道之人始终不曾现身，凶兽不过是他们消耗我们仙盟力量的牺牲品罢了。': 'Thế nhưng tôi lo lắng người của Ma đạo từ đầu đến cuối vẫn chưa hề lộ diện, lũ hung thú này chẳng qua chỉ là vật hi sinh để bọn chúng tiêu hao thực lực Tiên Minh chúng ta mà thôi.',
        '也是，反正都到这里了，前面就是投靠魔族的妖狼王•蚀孤和魔道悍将天孤星，还有九头金鹏王也在此，上吧，我帮你掩护，阻止这些飞禽攻击你，你前去斩杀了他们就解除这次危机了。': 'Cũng phải, dù sao đã tới được đây rồi! Phía trước chính là Yêu Lang Vương Thực Cô đã đầu phục Ma tộc cùng ma đạo hãn tướng Thiên Cô Tinh, Cửu Đầu Kim Bằng Vương cũng ở nơi này. Xông lên đi, tôi yểm hộ ngăn chặn đám phi cầm tấn công, đạo hữu mau tới chém chết bọn chúng là hóa giải được kiếp nạn này rồi!',
        '居然是你这小贼！不仅杀死我的爱将四臂妖狼，还破坏了望月岛计划！今日我定要杀了你解我心头之恨！': 'Lại là tên tiểu tặc nhà ngươi! Không chỉ giết ái tướng Tứ Tý Yêu Lang của ta, mà còn phá hỏng kế hoạch Vọng Nguyệt Đảo! Hôm nay ta quyết lấy mạng ngươi để rửa mối hận trong lòng!',
        '我们在惊鸿岭被大量飞禽围攻，在我们奋力击杀了一波又一波的飞禽后，终于突进到九头金鹏王的巢穴，但是当我击杀了妖狼王和天孤星后，九头金鹏王竟然不见了，我怀疑他有什么更重要的事情要亲自出马，不然不会放弃这次围歼我们的大好机会！': 'Chúng con tại Kinh Hồng Lĩnh bị vô số phi cầm vây công, sau khi dốc sức chém hết đợt này đến đợt khác mới xông vào được sào huyệt Cửu Đầu Kim Bằng Vương. Thế nhưng sau khi con chém chết Yêu Lang Vương cùng Thiên Cô Tinh, Cửu Đầu Kim Bằng Vương lại biến mất tăm! Con nghi ngờ nó có mưu đồ quan trọng hơn cần đích thân xuất mã, bằng không sẽ chẳng đời nào bỏ lỡ cơ hội ngàn vàng tiêu diệt chúng con như thế!',
        '我刚收到消息，在惊鸿岭深处发现了一块未被污染的星辰石，我正派人去运送过来，九头金鹏王有可能收到消息提前赶过去破坏了，我现在脱不开身，不知道友是否可以替我前去保护星辰石。': 'Ta vừa nhận được tin báo, ở sâu trong Kinh Hồng Lĩnh phát hiện một khối Tinh Thần Thạch chưa hề bị ô nhiễm, ta đang phái người tới vận chuyển về. Cửu Đầu Kim Bằng Vương có khả năng đã bắt được phong thanh nên chạy tới phá hoại trước rồi. Hiện ta không dứt ra được, chẳng hay đạo hữu có thể thay ta tới bảo vệ Tinh Thần Thạch không?',
        '我这有一张祖师传下来的灵符，你只需将其贴到星辰石上，自可保护其不被破坏。': 'Ta có một đạo linh phù do tổ sư truyền lại, đạo hữu chỉ việc dán lên Tinh Thần Thạch, tự nhiên sẽ bảo vệ được nó không bị phá hủy.',
        '你这次做的很好，保住了星辰石，这下我们仙盟恢复速度又会大大加快了，而且摩诃千仞祖师也已经苏醒了！': 'Lần này đạo hữu lập công lớn, bảo vệ được Tinh Thần Thạch, từ đây tốc độ hồi phục của Tiên Minh chúng ta sẽ tăng nhanh rõ rệt, hơn nữa Ma Ha Thiên Nhận tổ sư cũng đã tỉnh lại rồi!',
        '祖师刚苏醒，精神还未恢复，现在正在休息，我看你连番大战也累了，这几天先好好休息下，我会告诉祖师你已回来了。': 'Tổ sư vừa mới tỉnh lại, tinh thần chưa khôi phục, hiện đang nghỉ ngơi. Ta thấy đạo hữu trải qua liên tiếp đại chiến cũng đã mệt mỏi, mấy ngày này hãy nghỉ ngơi cho lại sức, ta sẽ bẩm báo với tổ sư là đạo hữu đã trở về.',
        '这次妖族加入仙盟一事我已听陵光神将说起，多亏了道友多方奔走，才换来如今妖族支持仙盟，并贡献了上古妖丹胚胎，我替人族谢谢道友了。': 'Chuyện Yêu tộc gia nhập Tiên Minh lần này ta đã nghe Lăng Quang thần tướng bẩm báo. Đều nhờ công đạo hữu bôn ba khắp chốn, mới đổi lại được việc Yêu tộc ủng hộ Tiên Minh và dâng hiến phôi thai thượng cổ yêu đan. Ta thay mặt Nhân tộc cảm tạ đạo hữu!',
        '不敢当，这些都是晚辈应该做的，很多事都是靠着仙盟各位道友一起努力的结果，可不止我一个人的功劳。': 'Vãn bối không dám nhận! Đây đều là bổn phận vãn bối nên làm, mọi việc đều nhờ các vị đạo hữu trong Tiên Minh đồng tâm hiệp lực, tuyệt đối không phải công lao của riêng một mình vãn bối.',
        '但是那地烈火焰炽热无比，修为不足的话，根本无法靠近，更别说炼药了，道友还需先提高自身实力才行。': 'Thế nhưng ngọn Địa Liệt Hỏa Diễm kia nóng rực vô cùng, tu vi không đủ thì căn bản chẳng thể tới gần, huống chi là luyện dược. Đạo hữu vẫn cần phải nâng cao thực lực bản thân trước đã.',
        '我看你实力也够了，我这便传授你地烈火焰的启动控制之法，你即刻前往烈焰谷，我也想尽快唤醒洛仙主，好让这位仙盟第一妙手，进一步治疗苍冥子，全面恢复高层战力。': 'Ta thấy thực lực của ngươi đã đủ rồi, ta lập tức truyền thụ cho ngươi pháp môn khởi động và khống chế Địa Liệt Hỏa Diễm, ngươi hãy tức tốc tới Liệt Diễm Cốc! Ta cũng muốn sớm ngày đánh thức Lạc tiên chủ, để vị đệ nhất thần y của Tiên Minh này tiếp tục chữa trị cho Thương Minh Tử, khôi phục toàn diện chiến lực cao tầng.',
        '目前谷中的地裂火焰带上，聚集了大量地火凶兽，其中还隐约透露着魔道气息，一场大战恐怕在所难免，还望道友多加小心。': 'Hiện tại trên dải Địa Liệt Hỏa Diễm trong cốc tụ tập vô số Địa Hỏa hung thú, trong đó còn thoang thoảng khí tức Ma đạo, e rằng một trận đại chiến là khó tránh khỏi, mong đạo hữu hết sức cẩn trọng.',
        '多谢你的提醒，不过无论如何还是要尽快寻找到地烈火焰炼制丹药，好早日唤醒洛仙主。': 'Đa tạ lời nhắc nhở của đạo hữu! Dù thế nào đi nữa cũng phải nhanh chóng tìm thấy Địa Liệt Hỏa Diễm để luyện chế đan dược, sớm ngày đánh thức Lạc tiên chủ.',
        '地烈火焰炽热无比，寻常物品无法受其高温，道友你需要先去猎杀地火凶兽，收集其血液，如此才能在炼药时保证药材不被地烈火焰焚化。': 'Địa Liệt Hỏa Diễm nóng bỏng vô cùng, vật phẩm tầm thường không tài nào chịu nổi nhiệt độ này. Đạo hữu cần phải săn giết Địa Hỏa hung thú để thu thập máu của chúng, có vậy khi luyện dược mới bảo đảm dược liệu không bị lửa thiêu rụi thành tro.',
        '是的，仙盟那边传来消息，说魔族那边有2位长老前来烈焰谷，让我们注意安全。': 'Đúng vậy, phía Tiên Minh truyền tin báo rằng bên Ma tộc có hai vị trưởng lão đã tới Liệt Diễm Cốc, bảo chúng ta chú ý an toàn.',
        '不会，丹药一事乃仙盟最高机密，只有区区几人可知，断不会泄漏出去，可能是另有情况。': 'Không thể nào! Việc đan dược là cơ mật tối cao của Tiên Minh, chỉ có số ít người biết được, tuyệt đối không bị tiết lộ ra ngoài, e rằng có biến cố khác.',
        '咦，魔族的人怎么在驱逐地火凶兽，还只捉不杀？不行，我得回去告诉赤雀子，或许他知道原因。': 'Ủa, người của Ma tộc sao lại xua đuổi Địa Hỏa hung thú, hơn nữa chỉ bắt sống chứ không giết? Không xong, ta phải quay về báo cho Xích Tước Tử, có lẽ huynh ấy biết nguyên do.',
        '我在烈焰谷深处发现魔族的地飞星、地走星有意驱逐捕捉地火凶兽，我看他们已经捕捉了大量凶兽了，而且都是只捉不杀，不知是什么原因。': 'Tại hạ phát hiện ở sâu trong Liệt Diễm Cốc có Địa Phi Tinh và Địa Tẩu Tinh của Ma tộc đang cố ý xua đuổi và bắt giữ Địa Hỏa hung thú. Xem chừng bọn chúng đã bắt được lượng lớn thú dữ, mà lại chỉ bắt sống chứ không giết, không rõ là vì cớ gì.',
        '看来情势确实有些危急，那魔道长老桑道成善于控制死灵兽，他们多半想通过献祭地火凶兽来复活昔日被摩诃千仞祖师所斩杀的凶兽至尊•地火龙蛇兽！': 'Xem ra tình thế quả thực vô cùng nguy cấp! Ma đạo trưởng lão Tang Đạo Thành rất giỏi điều khiển tử linh thú, bọn chúng phần lớn muốn thông qua việc hiến tế Địa Hỏa hung thú để hồi sinh hung thú chí tôn Địa Hỏa Long Xà Thú từng bị Ma Ha Thiên Nhận tổ sư chém chết năm xưa!',
        '很有可能，在没有凌云界照耀的大陆上，人族的恢复速度远远比不上魔道，星辰石正是这种情况下，人族在恢复时间上赶超魔道的关键，而被污染的星辰石则不能被人族所用，因为他会让生灵失去理智而魔化。': 'Rất có khả năng! Trên đại lục không có ánh sáng Lăng Vân Giới chiếu rọi, tốc độ hồi phục của Nhân tộc kém xa Ma đạo. Tinh Thần Thạch chính là mấu chốt để Nhân tộc bắt kịp thời gian hồi phục của Ma đạo trong tình huống này, mà Tinh Thần Thạch bị ô nhiễm thì Nhân tộc không thể sử dụng, bởi vì nó sẽ khiến sinh linh mất đi lý trí mà hóa ma.',
        '嗯，这是肯定的，不过你之前伤还没好利索，又奔波了这么久，还是先把身体恢复了再来找我，我才好给你安排任务。': 'Ừ, điều này là chắc chắn. Tuy nhiên thương tích trước đây của ngươi vẫn chưa lành hẳn, lại bôn ba lâu như vậy, chi bằng hãy hồi phục sức khỏe rồi hẵng quay lại tìm ta, lúc đó ta mới an tâm giao nhiệm vụ cho ngươi.',
        '还多亏了各位师兄的悉心照料，我才能恢复得如此之快，孙前辈，你看我现在身体已经好了，实力也增强了，可有什么任务交予我去做？': 'Cũng nhờ các vị sư huynh dốc lòng chăm sóc, vãn bối mới hồi phục nhanh đến thế. Tôn tiền bối, ngài xem hiện tại cơ thể vãn bối đã khỏe mạnh, thực lực cũng tăng tiến, có nhiệm vụ gì giao cho vãn bối làm không?',
        '孟章前辈，晚辈受孙俱行前辈所托，前来月华林寻找曾受过林中主人恩情的妖族，以求破解洛仙主身上的妖法。': 'Mạnh Chương tiền bối, vãn bối nhận ủy thác của tiền bối Tôn Câu Hành, tới Nguyệt Hoa Lâm tìm Yêu tộc từng chịu ân tình của chủ nhân trong rừng, nhằm tìm cách hóa giải yêu pháp trên người Lạc tiên chủ.',
        '唉，此法可能行不通。实不相瞒，昔日得益于百叶师兄的妖族们，有不少因为局势变化显得摇摆不定。': 'Than ôi, cách này sợ là không thông. Thực không dám giấu, các Yêu tộc năm xưa chịu ơn Bách Diệp sư huynh, nay không ít kẻ vì thời thế đổi thay mà tỏ ra dao động bất định.',
        '或许你可以去找望月岛的妖族智者•普风，它是目前仍和人族交好的妖族，说不定它有什么好主意。': 'Có lẽ ngươi có thể tới tìm trí giả Yêu tộc Phổ Phong ở Vọng Nguyệt Đảo, ông ấy là Yêu tộc hiện vẫn còn giao hảo cùng Nhân tộc, nói không chừng sẽ có diệu kế.',
        '在下前来望月岛，是想寻找可以破解洛仙主身上所受法术的妖族，不知阁下是否能够指点一二？': 'Tại hạ tới Vọng Nguyệt Đảo là muốn tìm Yêu tộc có thể hóa giải pháp thuật trên người Lạc tiên chủ, chẳng hay các hạ có thể chỉ điểm đôi điều?',
        '唉，阁下有所不知，洛仙主之所以被我们妖族中人施法，不仅是因为那场大战，更是因为月华林和潮音湖关于妖族的看法大相径庭。望月岛乃是最大的妖族聚集地，而月华林与潮音湖与其相邻，斩除为祸之妖类、教化向善之妖类，自然也成为两派责任。': 'Than ôi, các hạ có điều chưa biết. Lạc tiên chủ sở dĩ trúng phải yêu thuật của người Yêu tộc chúng ta, không chỉ vì trận đại chiến kia, mà còn vì quan điểm đối với Yêu tộc giữa Nguyệt Hoa Lâm và Triều Âm Hồ hoàn toàn khác biệt. Vọng Nguyệt Đảo là nơi tụ tập Yêu tộc lớn nhất, mà Nguyệt Hoa Lâm cùng Triều Âm Hồ lại giáp ranh nơi này, việc trừ diệt yêu tà tác oai tác quái, cảm hóa yêu loại hướng thiện tự nhiên trở thành trách nhiệm của hai phái.',
        '我听智者的意思是，需要月华林和潮音湖双方和解了，此事才能得以解决。可是他们似乎对我避而不见，智者可有办法？': 'Vãn bối nghe ý của trí giả, cần phải có sự hòa giải giữa Nguyệt Hoa Lâm và Triều Âm Hồ thì việc này mới giải quyết được. Nhưng dường như bọn họ tránh né không muốn gặp vãn bối, trí giả có cách nào chăng?',
        '在下正是此意。不过潮音湖弟子因为对月华林的敌视，除了接受孟章神将领导，拒绝和一切月华林成员沟通。': 'Tại hạ chính là ý này. Song đệ tử Triều Âm Hồ vì lòng thù địch với Nguyệt Hoa Lâm, ngoại trừ tiếp nhận sự chỉ huy của thần tướng Mạnh Chương, còn lại đều cự tuyệt tiếp xúc với bất kỳ thành viên nào của Nguyệt Hoa Lâm.',
        '道友别激动，我是孟章神将派来协助你们收集月华结晶的，这里是令牌，几位请明鉴。': 'Đạo hữu chớ kích động! Tại hạ do thần tướng Mạnh Chương phái tới hiệp trợ chư vị thu thập kết tinh Nguyệt Hoa, đây là lệnh bài, xin các vị minh giám.',
        '不错，这令牌确实是孟章神将的，唉，我们竟然要帮月华林做事，真是憋屈。当年要不是月华林林主太傻太天真，被妖狐所蒙骗，导致洛仙主和她共同落入了狼、狐两族的圈套，我们洛仙主怎么会落得重伤昏迷！算了，这些说与你听又有何用，竟然是孟章神将让你来收集月华结晶的，我这就给你。': 'Không sai, lệnh bài này đúng là của thần tướng Mạnh Chương. Than ôi, chúng ta lại phải giúp việc cho Nguyệt Hoa Lâm, thật là uất ức! Năm xưa nếu không phải Lâm chủ Nguyệt Hoa Lâm quá ngây thơ khờ dại, bị yêu hồ lừa gạt dẫn đến việc Lạc tiên chủ cùng nàng ấy rơi vào cạm bẫy của hai tộc Lang, Hồ, thì Lạc tiên chủ của chúng ta sao đến nỗi trọng thương hôn mê! Thôi, nói với ngươi chuyện này phỏng có ích gì. Đã là Mạnh Chương thần tướng bảo ngươi tới lấy kết tinh Nguyệt Hoa, ta đưa cho ngươi ngay đây.',
        '（内心独白）没想到此事竟有如此内情，而且潮音湖弟子也并非集体仇视月华林，看来此事应当有解，我先回去找孟章神将商议。': '(Độc thoại nội tâm) Không ngờ chuyện này lại có ẩn tình như vậy, hơn nữa đệ tử Triều Âm Hồ cũng không hẳn ai nấy đều thù hằn Nguyệt Hoa Lâm. Xem ra việc này ắt có lối thoát, ta về bàn bạc cùng Mạnh Chương thần tướng trước đã.',
        '孟章前辈，情况我大致了解了，对于妖族的看法，潮音湖弟子也不全是一味仇恨。': 'Mạnh Chương tiền bối, tình hình vãn bối đã hiểu đại khái rồi. Đối với Yêu tộc, đệ tử Triều Âm Hồ cũng không phải ai nấy đều một mực thù hận.',
        '我认为空等无益，望月岛的妖族中也绝对不会都是忘恩负义之人，所以我决定先潜入望月岛探查一番。': 'Vãn bối cho rằng cứ ngồi chờ suông cũng vô ích. Yêu tộc ở Vọng Nguyệt Đảo tuyệt đối không phải ai ai cũng là phường vong ân phụ nghĩa, do đó vãn bối quyết định lẻn vào Vọng Nguyệt Đảo thám thính một phen.',
        '既然如此，那你就去望月岛看看吧，不过目前你实力还不够，等你能保证自身的安全后，我才让你过去，你现在先去提升实力吧。': 'Đã như vậy, ngươi hãy tới Vọng Nguyệt Đảo xem sao. Tuy nhiên hiện tại thực lực của ngươi còn chưa đủ, đợi khi ngươi tự bảo đảm được an toàn cho bản thân thì ta mới để ngươi qua, giờ hãy đi nâng cao thực lực trước đi.',
        '此处就是聚集着大量昔日心向仙盟和人族的妖族部落的望月岛东部了。听闻近来狼、狐二族以及魔族的说客频繁出入其中，试图拉拢此地妖族，看来得多加小心，不被他们发现才是。不过小爷我别的不说，隐匿之术还是颇为在行的~还是先去拜见他们的大长老•占罗星吧。': 'Nơi đây chính là phía đông Vọng Nguyệt Đảo, nơi tụ tập đông đảo các bộ lạc Yêu tộc năm xưa từng một lòng hướng về Tiên Minh và Nhân tộc. Nghe đồn dạo gần đây thuyết khách của hai tộc Lang, Hồ cùng Ma tộc thường xuyên ra vào chốn này hòng lôi kéo Yêu tộc nơi đây, xem ra phải hết sức cẩn thận, không để bọn chúng phát hiện mới được. Cơ mà tiểu gia ta chuyện khác không dám chắc, chứ thuật ẩn nấp thì khá là thành thạo đấy nhé~ Cứ đi bái kiến đại trưởng lão Chiêm La Tinh của bọn họ trước đã.',
        '阁下可是东部妖族大长老？在下受孟章神将之命，前来望月岛东部探查，便先来拜访您老。': 'Các hạ có phải là Đại trưởng lão Yêu tộc phía đông? Tại hạ nhận lệnh Mạnh Chương thần tướng tới phía đông Vọng Nguyệt Đảo dò thám, nên trước tiên ghé qua bái kiến ngài.',
        '多谢大长老。在下听说大长老一直对林中主人心怀旧恩，也倾向于仙盟，为何如今不肯向我们仙盟伸出援手？': 'Đa tạ đại trưởng lão. Tại hạ nghe nói đại trưởng lão xưa nay vẫn luôn ghi nhớ ơn sâu của Lâm chủ trong rừng, cũng có lòng hướng về Tiên Minh, vì cớ gì lúc này lại không chịu ra tay tương trợ Tiên Minh chúng ta?',
        '阁下有所不知，一切皆因形势所迫，为了保护我们妖族，实在无法与魔族一方公开对抗。': 'Các hạ có điều chưa biết, tất cả đều do tình thế ép buộc. Vì để bảo vệ toàn thể Yêu tộc, chúng ta thực sự không thể công khai đối đầu với thế lực Ma tộc.',
        '唉，你们的难处我也大概知晓一些，不过还请大长老坚持自己的心之所向，不要向魔道低头。': 'Than ôi, nỗi khổ tâm của chư vị tại hạ cũng hiểu đôi phần. Song vẫn mong đại trưởng lão kiên định với sơ tâm của mình, quyết không cúi đầu trước Ma đạo.',
        '多谢大长老对我们仙盟的支持，时候不早了，我还得去探查一番魔族行踪，就先告辞了。': 'Đa tạ đại trưởng lão đã ủng hộ Tiên Minh chúng ta! Thời gian không còn sớm, tại hạ còn phải đi dò la tung tích Ma tộc, xin cáo từ trước.',
        '人族竟敢出现在此地，真是吃了熊心豹子胆了！兄弟们，一起好好教训教训他！': 'Nhân tộc mà cũng dám bén mảng tới chốn này, đúng là ăn gan hùm mật gấu rồi! Huynh đệ, cùng nhau dạy cho hắn một bài học ra trò!',
        '可恶，四臂妖狼竟然投靠了魔族，还想击杀妖族大长老嫁祸给仙盟，让妖族和仙盟决裂，实在太阴毒了，不行，我得先去通知妖族大长老。': 'Đáng hận thật, Tứ Tý Yêu Lang lại dám đầu quân cho Ma tộc, còn mưu toan ám sát đại trưởng lão Yêu tộc rồi đổ tội cho Tiên Minh, khiến Yêu tộc đoạn tuyệt với Tiên Minh! Quả thực quá đỗi thâm độc! Không được, ta phải đi báo cho đại trưởng lão Yêu tộc ngay.',
        '正是，我探查时被魔族说客发现了，迫不得已现身击杀了他们，并在他们身上发现了一封密信，原来他们已经说服了四臂妖狼投靠魔族，并准备击杀大长老嫁祸给仙盟，这是我搜到的信。': 'Chính là vậy! Khi tại hạ thám thính thì bị thuyết khách Ma tộc phát giác, buộc lòng phải hiện thân chém chết bọn chúng, đồng thời tìm thấy một phong mật thư trên người chúng. Hóa ra bọn chúng đã thuyết phục được Tứ Tý Yêu Lang quy thuận Ma tộc, chuẩn bị giết đại trưởng lão để vu oan cho Tiên Minh. Đây là bức thư tại hạ lục soát được.',
        '什么，四臂妖狼竟然投靠了魔族，此事事关重大，我先找人暗中调查一下，麻烦阁下帮我把这消息告诉猗与，他就在望月岛中，这是我的信物，他看到就会相信你。': 'Cái gì! Tứ Tý Yêu Lang lại dám quy thuận Ma tộc sao! Việc này hệ trọng khôn lường, ta phải cho người âm thầm điều tra ngay. Phiền các hạ đem tin này báo cho Y Dữ, nàng ấy đang ở trong Vọng Nguyệt Đảo, đây là tín vật của ta, nàng ấy thấy vật này ắt sẽ tin ngươi.',
        '我是长老派来找你的，他让我告诉你四臂妖狼有可能投靠了魔族，并准备击杀长老，这是长老给我的信物。': 'Ta do đại trưởng lão phái tới tìm cô nương, ngài bảo ta báo tin Tứ Tý Yêu Lang nhiều khả năng đã quy thuận Ma tộc và đang mưu toan ám hại ngài. Đây là tín vật đại trưởng lão trao cho ta.',
        '多谢阁下提醒，我已查清楚，四臂妖狼确实已经投靠魔族，还好阁下提前告知，不然这次真有可能被他们阴谋得逞。': 'Đa tạ các hạ đã nhắc nhở! Ta đã điều tra rõ ràng, Tứ Tý Yêu Lang đúng là đã quy thuận Ma tộc. May nhờ các hạ báo trước, bằng không lần này suýt chút nữa đã để quỷ kế của chúng thành công rồi.',
        '我已将调查结果通知其他长老，并暗中将其他族人排查一遍，目前只剩四臂妖狼还没击杀，不知阁下是否可以替我出手缉拿四臂妖狼，好让我借此机会让族人相信仙盟中人，打消族人戒心。': 'Ta đã thông báo kết quả điều tra cho các trưởng lão khác, đồng thời bí mật rà soát lại toàn bộ tộc nhân, hiện chỉ còn Tứ Tý Yêu Lang là chưa bị trừ khử. Chẳng hay các hạ có thể thay ta ra tay bắt sống Tứ Tý Yêu Lang, nhân cơ hội này giúp tộc nhân tin tưởng người của Tiên Minh, tiêu trừ lòng đề phòng chăng?',
        '哼，你这妖狼果然狼子野心，竟暗中投靠魔族，还妄想杀害长老，如果你还有良心，就束手就擒，不然别怪我不客气。': 'Hừ, con yêu lang nhà ngươi quả nhiên dã tâm lang sói! Dám âm thầm quy thuận Ma tộc, còn mưu sát trưởng lão. Nếu ngươi còn chút lương tri thì hãy mau chịu trói, bằng không đừng trách ta hạ thủ vô tình!',

        '这是哪？我不是在战场和魔族、妖族厮杀吗，怎么会出现在这里？': 'Đây là nơi nào? Ta không phải đang chém giết với Ma tộc và Yêu tộc trên chiến trường sao, sao lại xuất hiện ở đây?',
        '少爷，你终于醒了！你已经在回天营昏睡了1年了，我们都怕你一睡不醒。': 'Thiếu gia, người rốt cuộc đã tỉnh rồi! Người đã hôn mê ở Hồi Thiên Doanh suốt 1 năm qua, chúng ta đều sợ người ngủ mãi không tỉnh.',
        '小姐，你终于醒了！你已经在回天营昏睡了1年了，我们都怕你一睡不醒。': 'Tiểu thư, người rốt cuộc đã tỉnh rồi! Người đã hôn mê ở Hồi Thiên Doanh suốt 1 năm qua, chúng ta đều sợ người ngủ mãi không tỉnh.',
        '什么？我昏睡一年多？那战斗最后怎么样了？我们击退魔族了吗？': 'Cái gì? Ta hôn mê hơn một năm sao? Trận chiến đó kết cục thế nào rồi? Chúng ta đã đánh lui Ma tộc chưa?',
        '唉，形势还是十分紧张，我也不是太清楚，具体的你还是去问回天营的主事吧。': 'Than ôi, tình hình vẫn vô cùng căng thẳng, ta cũng không rõ lắm, cụ thể ngươi hãy đi hỏi chủ sự của Hồi Thiên Doanh đi.',
        '好吧，那我先去找回天营主事问问情况。': 'Được rồi, vậy ta đi tìm chủ sự Hồi Thiên Doanh hỏi thăm tình hình trước.',
        '末将参见主事大人。': 'Mạt tướng bái kiến Chủ sự đại nhân.',
        '修仙之人不必有这么多繁文缛节，更何况这里忙的一锅粥，就免礼吧。': 'Người tu tiên không cần câu nệ những lễ tiết phiền toái này, huống hồ nơi này bận tối mắt tối mũi, miễn lễ đi.',
        '修仙之人，无需在意这些繁文缛节。更何况如今营地里忙的一锅粥，这些礼数就免了吧。': 'Người tu tiên không cần câu nệ những lễ tiết phiền toái này. Huống hồ hiện tại trong doanh trại bận tối mắt tối mũi, các lễ nghi này xin miễn cho.',
        '是，大人。': 'Rõ, đại nhân.',
        '你昏迷了一年多，好不容易才苏醒过来，怎么不好好休息。': 'Ngươi hôn mê hơn một năm, vất vả lắm mới tỉnh lại, sao không nghỉ ngơi cho khỏe.',
        '启禀大人，末将心挂战场，想问下当前形势如何？': 'Khởi bẩm đại nhân, mạt tướng một lòng hướng về chiến trường, muốn hỏi thăm tình thế hiện tại thế nào?',
        '此次大战，仙魔双方都大伤元气，多位祖师受伤昏迷，魔族那边也有多位魔王受伤闭关，当前形势进入一个微妙的和平时期，只看谁先恢复元气给予对方雷霆一击了，说到这里，可否搭把手帮帮忙？': 'Trận đại chiến này hai bên Tiên Ma đều nguyên khí đại thương, nhiều vị tổ sư trọng thương hôn mê, phía Ma tộc cũng có nhiều ma vương thọ thương bế quan. Tình thế hiện tại bước vào giai đoạn hòa bình vi diệu, chỉ xem bên nào hồi phục nguyên khí trước để giáng cho đối phương đòn sấm sét. Nói tới đây, ngươi có thể giúp một tay được không?',
        '当然可以！': 'Đương nhiên là được!',
        '正好，我们回天营现在奇缺一味叫做“舒血草”的灵药，听说城南的药商许回春那边有存货，就麻烦你去找他拿一批药材回来吧。': 'Vừa hay Hồi Thiên Doanh chúng ta hiện tại đang rất thiếu một vị linh dược gọi là Thư Huyết Thảo, nghe nói thương nhân dược liệu Hứa Hồi Xuân ở phía nam thành có hàng tồn, phiền ngươi tới tìm ông ấy lấy một đợt dược liệu về đây.',
        '好叻，我这就去办。': 'Được rồi, ta đi làm ngay đây.',
        '这位少侠可需购买药材？本店药材品质保证，童叟无欺。': 'Vị thiếu hiệp này có cần mua dược liệu không? Dược liệu tiệm ta bảo đảm phẩm chất, uy tín hàng đầu.',
        '掌柜你好，我奉回天营主事陆大人的命令特来向你拿一批舒血草补充前线，不知掌柜可有库存。': 'Chưởng quỹ hữu lễ, ta phụng mệnh Lục đại nhân chủ sự Hồi Thiên Doanh đặc biệt tới lấy một lô Thư Huyết Thảo tiếp tế tiền tuyến, không biết chưởng quỹ còn hàng tồn không.',
        '原来是仙盟的少侠，消灭魔道，保我人道昌盛乃我等义不容辞之责任，不过我现在库存的舒血草已售罄，要不少侠可去寻找我那伙计，他正在城北采集药材，应该有足够的舒血草。': 'Hóa ra là thiếu hiệp của Tiên Minh! Tiêu diệt ma đạo, bảo vệ nhân đạo hưng thịnh là trách nhiệm không thể chối từ của chúng ta. Tuy nhiên Thư Huyết Thảo trong kho đã bán hết, hay là thiếu hiệp đi tìm tiểu nhị của ta, hắn đang hái thuốc ở phía bắc thành, ắt có đủ Thư Huyết Thảo.',
        '好，那我现在就去找你家伙计拿舒血草；': 'Được, vậy ta lập tức đi tìm tiểu nhị của ông lấy Thư Huyết Thảo.',
        '你是谁，没看我正在采集药材么？': 'Ngươi là ai, không thấy ta đang bận hái thuốc sao?',
        '姑娘你好，我奉师门之命跟你家掌柜拿舒血草，但是不巧店里没有了，所以你家掌柜让我来找你拿药材。': 'Chào cô nương, ta phụng mệnh sư môn tới tìm chưởng quỹ lấy Thư Huyết Thảo, nhưng tiệm đã hết hàng nên chưởng quỹ bảo ta tới tìm cô nương lấy thuốc.',
        '哦，原来如此，刚好我已经采集了一批舒血草了，我这就整理一下拿给你。': 'Ồ, hóa ra là vậy, vừa hay ta đã thu hái được một đợt Thư Huyết Thảo, ta thu xếp lại rồi giao cho ngươi ngay.',
        '多谢姑娘。': 'Đa tạ cô nương.',
        '少侠客气，抵御魔族，人人有责，这些就是你要的舒血草了，你拿去吧。': 'Thiếu hiệp khách sáo rồi, chống cự Ma tộc là trách nhiệm của mỗi người, đây là Thư Huyết Thảo ngươi cần, cầm lấy đi.',
        '这么快就回来了呀，有拿到舒血草吗，医疗营那边已经没有舒血草可用了。': 'Về nhanh vậy sao, đã lấy được Thư Huyết Thảo chưa? Doanh trại y tế bên kia đã không còn Thư Huyết Thảo để dùng rồi.',
        '幸不辱命，已经带回一批舒血草了。': 'May mắn hoàn thành sứ mệnh, ta đã mang về một đợt Thư Huyết Thảo rồi.',
        '那就好，我这就让医疗营的人过来拿，这次辛苦你了。': 'Vậy thì tốt quá, ta sẽ bảo người của doanh trại y tế qua lấy ngay, lần này vất vả cho ngươi rồi.',
        '主事大人客气了，这些跑腿的事情怎算辛苦。': 'Chủ sự đại nhân khách khí rồi, việc vặt này có đáng là gì.',
        '好，那我也不跟你客气了，我刚收到一份消息，有民众反映在城西出现魔兽踪迹，目前回天营诸事繁杂，分不出人手去探查一番，你可愿意替我去调查下？': 'Được, vậy ta không khách sáo nữa. Ta vừa nhận được tin báo có người dân trông thấy tung tích ma thú ở phía tây thành. Hiện tại Hồi Thiên Doanh trăm công nghìn việc, không dứt ra được nhân thủ đi dò thám, ngươi có bằng lòng thay ta đi điều tra một chuyến không?',
        '好，我现在就去。': 'Được, ta đi ngay bây giờ.',
        '原来是只狂化山猪，奇怪，这里怎么突然会出现狂化山猪呢？想不明白，我还是先消灭了这野兽先，以免它祸害村名。': 'Hóa ra là một con heo rừng cuồng hóa! Kỳ lạ, sao nơi này lại đột nhiên xuất hiện heo rừng cuồng hóa chứ? Nghĩ không thông, ta cứ tiêu diệt con thú dữ này trước đã, tránh để nó gây họa cho thôn dân.',
        '有没有发现魔兽踪迹？': 'Có phát hiện ra tung tích ma thú không?',
        '并不是魔兽，只是一头狂化野猪，已经被我斩杀了，不过我在他肚子里发现了一个碎片，不知是何东西，请主事看下；': 'Không phải ma thú, chỉ là một con heo rừng cuồng hóa, đã bị ta chém chết rồi. Nhưng trong bụng nó ta phát hiện một mảnh vỡ, không biết là vật gì, xin chủ sự xem qua.',
        '咦，这碎片竟然带有仙力波动，看来那山猪定是不小心吞食了该碎片，承受不住仙力冲刷才发狂的，我怀疑这是星辰碎片，不过还需更多碎片才可判断，你再去看看还有没有其他碎片，有的话一并拿回来。': 'Ủa, mảnh vỡ này lại mang theo dao động tiên lực! Xem ra con heo rừng kia nhất định là vô tình nuốt phải mảnh vỡ này, không chịu nổi tiên lực cọ rửa mới phát cuồng. Ta nghi ngờ đây là mảnh vỡ tinh thần, nhưng cần thêm mảnh vỡ mới phán đoán chắc chắn được, ngươi hãy đi tìm xem còn mảnh vỡ nào khác không, có thì mang hết về đây.',
        '发现了一块碎片，再去城西看看那边有没有神秘碎片': 'Đã tìm thấy một mảnh vỡ, tiếp tục tới phía tây thành xem bên đó có mảnh vỡ thần bí không.',
        '发现了一块碎片，再去城东看看那边有没有神秘碎片': 'Đã tìm thấy một mảnh vỡ, tiếp tục tới phía đông thành xem bên đó có mảnh vỡ thần bí không.',
        '发现了一块碎片，应该没有其他碎片了': 'Đã tìm thấy một mảnh vỡ, chắc không còn mảnh vỡ nào khác nữa rồi.',
        '怎么样，有没有找到其他碎片？': 'Thế nào rồi, có tìm thấy mảnh vỡ khác không?',
        '有，我找了很久，就发现了3块碎片，你看下能不能分辨出来是否星辰碎片？': 'Có, ta tìm rất lâu mới thấy được 3 mảnh vỡ, ngài xem thử có phân biệt được đây có phải mảnh vỡ tinh thần không?',
        '没错，这就是星辰碎片，乃是星辰石破碎后的碎片，星辰石乃是吸收天地间宇宙能量而形成的一种仙石，具有存储仙力的功效，非常珍贵，怎么会有碎片出现在无瑕城呢，我感觉山雨欲来啊，必须把这情况汇报给孙俱行大宗师知道才行，少侠你可愿替我去送信给大宗师？': 'Không sai, đây chính là mảnh vỡ tinh thần, là mảnh vỡ sau khi Tinh Thần Thạch bị vỡ ra! Tinh Thần Thạch là loại tiên thạch hấp thụ năng lượng vũ trụ giữa trời đất mà hình thành, có công hiệu tích trữ tiên lực, vô cùng trân quý. Sao lại có mảnh vỡ xuất hiện ở Vô Hà Thành chứ, ta cảm thấy gió giục mây vần rồi, nhất định phải báo cáo tình hình này cho đại tông sư Tôn Câu Hành mới được, thiếu hiệp có bằng lòng thay ta đi đưa thư cho đại tông sư không?',
        '非常愿意，那可是大宗师呀，我的偶像，我这就去。': 'Vô cùng sẵn lòng! Đó là đại tông sư mà, là thần tượng của ta, ta đi ngay đây.',
        '抱歉打扰了，请问姑娘可知道无尘洞大宗师•孙俱行现在身在何处吗？': 'Xin lỗi đã làm phiền, xin hỏi cô nương có biết đại tông sư Vô Trần Động - Tôn Câu Hành hiện đang ở đâu không?',
        '不好意思，我们只是一介凡人，不甚了解修仙者之事。': 'Thật ngại quá, chúng ta chỉ là kẻ phàm nhân, không hiểu rõ chuyện của người tu tiên.',
        '好吧，没关系，还是多谢你了。': 'Được rồi, không sao, vẫn đa tạ cô nương.',
        '等等，我好像听说最近修仙者们都在往仙盟话事堂聚集，孙仙师多半也在那里，你不妨过去看看？': 'Khoan đã, ta nghe nói gần đây các vị tu tiên đều đang tụ hội về Tiên Minh Thoại Sự Đường, Tôn tiên sư phần nhiều cũng ở đó, hay là ngươi qua đó xem thử?',
        '谢谢你告知此事，在下这就前去仙盟话事堂。': 'Cảm tạ cô nương đã báo tin, tại hạ lập tức tới Tiên Minh Thoại Sự Đường.',
        '少侠，看你满面愁容的样子，怕是迷路了？': 'Thiếu hiệp, thấy ngươi vẻ mặt sầu muộn, e là bị lạc đường rồi chăng?',
        '请问你知道仙盟话事堂怎么走吗？': 'Xin hỏi ngươi có biết Tiên Minh Thoại Sự Đường đi thế nào không?',
        '当然知道啊，本人可是无瑕城的活地图。': 'Đương nhiên biết chứ, bản nhân chính là bản đồ sống của Vô Hà Thành đấy.',
        '这么厉害！那能不能麻烦你给我带个路呢？': 'Lợi hại vậy sao! Vậy có thể phiền ngươi dẫn đường cho ta được không?',
        '嘿嘿，可以是可以，不过嘛，是要有一定报酬的哟~': 'Hì hì, được thì được thôi, nhưng mà, phải có chút thù lao đấy nhé~',
        '带个路都要收钱，你也太黑了吧！': 'Dẫn đường thôi mà cũng thu tiền, ngươi cũng tham quá rồi đó!',
        '哼，看来你是不想去仙盟话事堂了，那恕在下不奉陪了。': 'Hừ, xem ra ngươi không muốn tới Tiên Minh Thoại Sự Đường rồi, vậy thứ cho ta không phụng bồi nữa.',
        '慢着！好吧，但是我身上目前没什么钱。': 'Khoan đã! Được rồi, nhưng trên người ta hiện không có nhiều tiền.',
        '嘿嘿，不着急，不着急！你可以去找赏金使者领取赏金任务，完成任务后就有钱啦。': 'Hì hì, không vội, không vội! Ngươi có thể tới tìm Sứ giả tiền thưởng nhận nhiệm vụ, hoàn thành xong là có tiền ngay.',
        '那好，你等着，我这就去找赏金使者接任务。': 'Được, ngươi chờ đó, ta lập tức đi tìm Sứ giả tiền thưởng nhận nhiệm vụ.',
        '少侠可是要接取赏金任务？既能除暴安良，又可赚取仙币哦！': 'Thiếu hiệp muốn nhận nhiệm vụ tiền thưởng sao? Vừa trừ bạo an dân lại vừa kiếm được tiền đồng nữa đó!',
        '是的，请问有什么适合我的任务吗？': 'Đúng vậy, xin hỏi có nhiệm vụ nào thích hợp với ta không?',
        '看少侠面生，应该是第一次做赏金任务吧，那我就给你一个最简单的任务，消灭捣乱的灰熊吧。': 'Thấy thiếu hiệp lạ mặt, chắc là lần đầu làm nhiệm vụ tiền thưởng nhỉ, vậy ta giao cho ngươi nhiệm vụ đơn giản nhất: tiêu diệt gấu xám quấy rối.',
        '这就是捣乱的灰熊了，我得快点消灭它，好抓紧时间去寻找大宗师！': 'Đây chính là gấu xám quấy rối rồi, ta phải nhanh chóng tiêu diệt nó để tranh thủ thời gian đi tìm đại tông sư!',
        '看来你已经消灭了灰熊了，这是你的赏金。': 'Xem ra ngươi đã tiêu diệt được gấu xám rồi, đây là tiền thưởng của ngươi.',
        '这么多呀，看来做个赏金猎人也蛮赚钱的啊！': 'Nhiều vậy sao, xem ra làm thợ săn tiền thưởng cũng kiếm được khá đấy chứ!',
        '那也要有实力才行啊，我看你很面生，刚来无瑕城吗？': 'Cũng phải có thực lực mới được chứ, ta thấy ngươi lạ mặt lắm, mới tới Vô Hà Thành sao?',
        '是啊，我是奉命来找大宗师孙俱行的，但是迷路了，你知道仙盟话事堂怎么走吗？': 'Đúng vậy, ta phụng mệnh tới tìm đại tông sư Tôn Câu Hành nhưng bị lạc đường, ngươi có biết Tiên Minh Thoại Sự Đường đi đường nào không?',
        '我在无瑕城待了十几年了，肯定知道大名鼎鼎的仙盟话事堂在哪呀，我告诉你，你往城北方向走就可以找到了。': 'Ta ở Vô Hà Thành mười mấy năm rồi, đương nhiên biết Tiên Minh Thoại Sự Đường danh tiếng lẫy lừng ở đâu chứ! Nói cho ngươi hay, ngươi cứ đi về hướng bắc thành là tìm được thôi.',
        '好的，谢谢你了，那我现在就去找话事堂了。': 'Được, cảm ơn ngươi nhé, vậy ta lập tức đi tìm Thoại Sự Đường.',
        '这位道友，请问孙俱行前辈在吗？': 'Vị đạo hữu này, xin hỏi Tôn Câu Hành tiền bối có ở đây không?',
        '你找我们掌门所为何事？': 'Ngươi tìm chưởng môn chúng ta có việc gì?',
        '在下是仙盟联军的一员，因伤最近在回天营疗养，有要事需要和孙前辈相商，还望道友禀告一声。': 'Tại hạ là một thành viên của liên quân Tiên Minh, do bị thương nên gần đây an dưỡng tại Hồi Thiên Doanh, có việc cơ mật cần thương lượng cùng Tôn tiền bối, mong đạo hữu bẩm báo một tiếng.',
        '抱歉，掌门现在不在此处而在无尘洞，我把无尘洞的出入令牌交付于你，有了此物你便可见到掌门。': 'Thật có lỗi, chưởng môn hiện không ở đây mà đang tại Vô Trần Động. Ta giao lệnh bài ra vào Vô Trần Động cho ngươi, có vật này ngươi sẽ gặp được chưởng môn.',
        '你是何人，为何来我无尘洞？': 'Ngươi là ai, vì sao tới Vô Trần Động của ta?',
        '在下是仙盟联军一员，奉命前来送信给孙前辈，这是贵派管事给我的出入令牌。': 'Tại hạ là một thành viên của liên quân Tiên Minh, phụng mệnh tới đưa thư cho Tôn tiền bối, đây là lệnh bài ra vào do quản sự quý phái giao cho ta.',
        '不好意思，最近无瑕城时有魔族踪迹出现，因此审查严格了些，请少侠见谅。': 'Thật ngại quá, gần đây Vô Hà Thành thường có tung tích Ma tộc xuất hiện nên việc kiểm tra nghiêm ngặt hơn đôi chút, xin thiếu hiệp thứ lỗi.',
        '无妨，魔族无小事，再谨慎都是应该的。': 'Không sao, việc Ma tộc không thể xem nhẹ, cẩn thận hơn nữa cũng là điều nên làm.',
        '多谢少侠理解，本来我应该现在带你拜见掌门，但是我还要扫荡这些魔化野兽，无暇分身，不知少侠可否帮忙斩杀这些魔化野兽。': 'Đa tạ thiếu hiệp đã thấu hiểu. Lẽ ra ta nên dẫn ngươi đi bái kiến chưởng môn ngay, nhưng ta còn phải quét sạch lũ dã thú ma hóa này, thật không thể phân thân, chẳng hay thiếu hiệp có thể giúp ta chém giết lũ thú này được không?',
        '举手之劳，看我的。': 'Tiện tay mà thôi, xem ta đây.',
        '这些野兽貌似比之前的更强了，我先击杀了再说。': 'Những dã thú này xem chừng mạnh hơn trước rồi, ta cứ chém giết chúng trước đã.',
        '总算是料理了这帮东西，多谢道友了，现在就进去找掌门汇报情况吧。': 'Cuối cùng cũng xử lý xong đám súc sinh này rồi, đa tạ đạo hữu, mau vào trong tìm chưởng môn bẩm báo tình hình đi.',
        '晚辈见过孙前辈！': 'Vãn bối bái kiến Tôn tiền bối!',
        '不必多礼，不知少侠找我何事？': 'Không cần đa lễ, không biết thiếu hiệp tìm ta có việc gì?',
        '晚辈此次贸然前来打扰前辈，还请多多担待。': 'Vãn bối lần này đường đột tới làm phiền tiền bối, xin tiền bối lượng thứ.',
        '无妨，毕竟值得你带伤前来告知我的事情，必然是重要之事，谈不上打扰的。': 'Không sao, dẫu sao việc đáng để ngươi mang thương tích tới báo cho ta ắt là việc trọng đại, sao tính là làm phiền được.',
        '前辈真是料事如神，晚辈确实有非常紧要之事要告知前辈。': 'Tiền bối thật là liệu sự như thần, vãn bối quả thực có việc vô cùng hệ trọng muốn bẩm báo cùng ngài.',
        '但说无妨。': 'Cứ nói đừng ngại.',
        '晚辈之前遇到过一些魔化野兽，击杀后发现其体内存在一些碎片，后来交于回天营陆主事，他发现这些碎片乃是星辰石的碎片，对恢复护山仙阵和仙力絮乱的伤势有奇效，因此特让我来通知前辈发现星辰碎片一事。': 'Vãn bối trước đây gặp phải một số dã thú ma hóa, sau khi chém chết phát hiện trong người chúng có vài mảnh vỡ, sau đó giao cho Lục chủ sự Hồi Thiên Doanh. Ngài ấy phát hiện những mảnh vỡ này là mảnh vỡ của Tinh Thần Thạch, có kỳ hiệu đối với việc phục hồi hộ sơn tiên trận và thương thế do tiên lực hỗn loạn, vì vậy đặc biệt bảo ta tới báo cho tiền bối biết việc phát hiện mảnh vỡ tinh thần.',
        '唉，也怪我们这些后人无能，竟然还要依靠凌霄祖师的远见和后手。放心，我们拼尽全力也会找齐星辰碎屑的！刚刚有弟子通报我，说通过大地脉络，找到了附近魔化野兽中大头领的巢穴，你是否可替我去查看一番？': 'Than ôi, cũng trách hậu nhân chúng ta vô năng, đến nay vẫn phải dựa vào viễn kiến và hậu thủ của Lăng Tiêu tổ sư. Cứ yên tâm, chúng ta dù dốc hết toàn lực cũng sẽ tìm đủ mảnh vụn tinh thần! Vừa rồi có đệ tử bẩm báo, nói là thông qua đại địa mạch lạc đã tìm thấy sào huyệt của đại đầu lĩnh dã thú ma hóa gần đây, ngươi có thể thay ta đi xem xét một phen không?',
        '好的，晚辈这就出发。': 'Vâng, vãn bối xuất phát ngay đây.',
        '这就是魔化野兽的头领了。': 'Đây chính là đầu lĩnh của dã thú ma hóa rồi.',
        '咦，巢穴中间有一块星辰石，但是这波动怎么不太对劲，有点魔族的气息，我带回去给孙前辈。': 'Ủa, giữa sào huyệt có một khối Tinh Thần Thạch, nhưng dao động này hình như không ổn lắm, phảng phất có khí tức Ma tộc, ta mang về cho Tôn tiền bối xem sao.',
        '咦，你身上怎么有魔族的波动？': 'Ủa, trên người ngươi sao lại có dao động của Ma tộc?',
        '孙前辈你看看是不是这个星辰石引起的，这是我在魔化野兽头领的巢穴中发现的。': 'Tôn tiền bối ngài xem thử có phải do khối Tinh Thần Thạch này gây ra không, đây là vật vãn bối tìm thấy trong sào huyệt của đầu lĩnh dã thú ma hóa.',
        '没错，这就是星辰石，只是被污染了，看来这些野兽都是受这些污染的星辰石影响而魔化了，看来这里吗有魔族的影子啊。': 'Không sai, đây chính là Tinh Thần Thạch, chỉ là đã bị ô nhiễm rồi! Xem ra đám dã thú này đều chịu ảnh hưởng của Tinh Thần Thạch bị ô nhiễm mà hóa ma, nơi này chắc chắn có bóng dáng của Ma tộc.',
        '呵呵，少侠真是热心肠，你应该知道，我们凌云大陆除我之外还有四位祖师。然而上次大战之后，除去心灰意冷的百叶飘踪师弟外，其它三位都陷入了不同原因的重伤昏迷之中。万幸的是，摩诃千仞师弟只是因为体力透支而病倒，所以已经在仙盟的照料下进入康复期间，不久后就会醒来，不过，苍冥师兄与洛仙主的情况却是不太好。洛仙主是因身中妖狐心月等人的妖法而陷入昏迷，所以我想拜托你前往月华林，找到曾受过百叶师弟恩情的妖族，寻找破解妖法之道。': 'Ha ha, thiếu hiệp thật là nhiệt tâm! Ngươi hẳn biết, Lăng Vân đại lục chúng ta ngoài ta ra còn có bốn vị tổ sư. Thế nhưng sau trận đại chiến lần trước, trừ Bách Diệp Phiêu Tung sư đệ tâm tro ý lạnh ra, ba vị còn lại đều vì các nguyên do khác nhau mà rơi vào trọng thương hôn mê. May mắn là Ma Ha Thiên Nhận sư đệ chỉ vì thể lực thấu chi mà ngã bệnh, hiện đã được Tiên Minh chăm sóc bước vào giai đoạn hồi phục, không lâu nữa sẽ tỉnh lại. Tuy nhiên, tình hình của Thương Minh sư huynh cùng Lạc tiên chủ lại không được khả quan cho lắm. Lạc tiên chủ trúng phải yêu pháp của Yêu Hồ Tâm Nguyệt mà hôn mê bất tỉnh, vì vậy ta muốn nhờ ngươi tới Nguyệt Hoa Lâm, tìm Yêu tộc từng chịu ân tình của Bách Diệp sư đệ để tìm cách hóa giải yêu pháp.',
        '望月岛危机你处理得很好，当初在月华林我故意隐藏自己的实力，主要就是一直在防备不曾露面的陵回，所以面对心月的赌博我十分谨慎，不敢妄动。可陵回却不曾现身，虽然经过此事后，望月岛被人族和亲善人族的妖类占据，大量不认可这一理念的妖类也因此迁移加入了魔道的势力范围，反而帮助魔道整合了力量。可陵回因此失去盟友妖狼族、妖狐族，得到和失去的，不一定划得来。越想越奇怪反而进入了困境，你又觉得他可能为了什么呢？': 'Nguy cơ Vọng Nguyệt Đảo ngươi xử lý rất tốt! Khi trước ở Nguyệt Hoa Lâm ta cố ý che giấu thực lực, chủ yếu là vì luôn đề phòng Lăng Hồi chưa từng lộ diện, do đó đối mặt với ván cược của Tâm Nguyệt ta vô cùng cẩn trọng, không dám manh động. Thế nhưng Lăng Hồi lại không hề xuất hiện. Mặc dù sau việc này, Vọng Nguyệt Đảo đã được Nhân tộc và Yêu tộc thân thiện chiếm giữ, nhưng lượng lớn Yêu tộc không tán đồng lý niệm này cũng vì thế mà di chuyển gia nhập thế lực Ma đạo, ngược lại giúp Ma đạo củng cố thêm lực lượng. Song Lăng Hồi cũng vì vậy mà mất đi đồng minh Yêu Lang tộc cùng Yêu Hồ tộc, được và mất chưa chắc đã có lợi. Càng nghĩ càng thấy kỳ quái, ngươi cảm thấy hắn làm vậy rốt cuộc là vì điều gì?',
        '洛仙主正是风华正茂之际，因目睹妖族害人，尽屠作恶之万妖，因得妖族惶恐，甚至导致和月华林交好的妖族心生不安。月华林和潮音湖从此在对妖类问题上，分属两派，虽然都为大陆和平而奋斗，但理念难以调和。而且潮音湖一脉始终认为是月华林林主的天真愚蠢拖累了洛仙主。唉，据我所知，有数名潮音湖弟子因仙盟的指令，不得不在在月华林的角落，设立聚集地，担负战略任务。你可以去看看。': 'Lạc tiên chủ đang lúc phong hoa chính mậu, vì tận mắt chứng kiến Yêu tộc hại người mà tàn sát vạn yêu làm ác, khiến Yêu tộc hoảng sợ khôn cùng, thậm chí dẫn đến việc Yêu tộc giao hảo với Nguyệt Hoa Lâm sinh lòng bất an. Nguyệt Hoa Lâm và Triều Âm Hồ từ đó phân thành hai phái đối lập trong vấn đề đối xử với Yêu tộc. Tuy đôi bên đều phấn đấu vì hòa bình đại lục, nhưng lý niệm khó bề dung hòa. Hơn nữa môn hạ Triều Âm Hồ trước sau vẫn cho rằng chính sự ngây thơ ngu xuẩn của Nguyệt Hoa Lâm chủ đã liên lụy đến Lạc tiên chủ. Than ôi, theo ta được biết, có vài đệ tử Triều Âm Hồ theo chỉ lệnh của Tiên Minh phải đóng tại một góc Nguyệt Hoa Lâm để gánh vác nhiệm vụ chiến lược. Ngươi có thể qua đó xem thử.',
        '当年和凌霄祖师约战于大陆中心的第一高峰的便是那魔神魁首，当时，祖师与师母携精挑细选的十大弟子，率领人族联盟，共赴无名绝顶，会战魔神魁首率领的魔军，历经十八天不眠不休之血战，无名巨山不堪重负，彻底崩碎，魔道惨败，魔神魁首被祖师一剑破空，一一粉碎身躯与灵魂，震散于虚空之中。而人族方面，也损失颇为惨重，十大弟子战死大半，仅有我们五人存活。': 'Năm xưa hẹn ước quyết chiến cùng Lăng Tiêu tổ sư trên ngọn núi cao nhất trung tâm đại lục chính là Ma Thần Khôi Thủ! Khi ấy, tổ sư cùng sư mẫu dẫn theo mười đại đệ tử tinh anh, thống lĩnh Nhân tộc liên minh cùng tiến lên Vô Danh Tuyệt Đỉnh quyết chiến với ma quân của Ma Thần Khôi Thủ. Trải qua mười tám ngày đêm huyết chiến không ngủ không nghỉ, cự sơn vô danh không chịu nổi gánh nặng mà hoàn toàn sụp đổ, Ma đạo thảm bại! Ma Thần Khôi Thủ bị tổ sư một kiếm phá không, nghiền nát thân xác cùng linh hồn, đánh tan vào cõi hư không. Về phía Nhân tộc tổn thất cũng vô cùng thảm khốc, mười đại đệ tử hy sinh hơn nửa, chỉ còn năm người chúng ta sống sót.',
        '好，当年我师弟百叶飘宗重情重义，不料误信鬼族中人，导致仙魔一战被魔族偷袭成功，损失了一批精锐弟子，还导致落师妹受伤昏迷，师弟羞愤之下，将昔年鬼族赠予他的寒蝉玉笛弃于落雪冰原，同时也心灰意冷，不再管理门派事务，后来很多人都想去落雪冰原寻找寒蝉玉笛，但是都没有人找得到，所以我想拜托你前去落雪冰雪一趟，看看你的好运是否能发现其踪迹。': 'Được! Năm xưa sư đệ Bách Diệp Phiêu Tung của ta vốn trọng tình trọng nghĩa, không ngờ lại lầm tin người của Quỷ tộc, khiến trận chiến Tiên Ma bị Ma tộc đánh lén thành công, tổn thất một lượng lớn đệ tử tinh nhuệ, lại còn khiến Lạc sư muội trọng thương hôn mê. Sư đệ trong cơn xấu hổ phẫn uất đã đem chiếc Hàn Thiềm Ngọc Địch năm xưa Quỷ tộc tặng vứt bỏ tại Lạc Tuyết Băng Nguyên, đồng thời nản lòng thoái chí không màng sự vụ môn phái nữa. Về sau nhiều người muốn tới Lạc Tuyết Băng Nguyên tìm Hàn Thiềm Ngọc Địch nhưng đều không ai tìm được. Vì vậy ta muốn nhờ ngươi tới Lạc Tuyết Băng Nguyên một chuyến, xem thử vận may của ngươi có thể tìm ra tung tích của nó không.',
        '月华林靠近望月岛东侧，处于朝阳初月之地，天生吸引向善之妖类。而且月华林一脉善于通灵鸟兽，可与妖类沟通，久而久之，心存善意的妖类也乐于与月华林交往。然而潮音湖所处的北岸，水者为阴，虽有月辉下临，得道者能体悟奥妙，但仍失之幽暗。愚昧妖类不能凭借此启迪神智，浑浑噩噩之中，狂躁渐生，故而妖中恶徒频繁袭扰。': 'Nguyệt Hoa Lâm nằm sát bờ đông Vọng Nguyệt Đảo, tọa lạc tại nơi triêu dương sơ nguyệt, bẩm sinh thu hút Yêu tộc hướng thiện. Hơn nữa môn phái Nguyệt Hoa Lâm tinh thông thuật thông linh điểu thú, có thể câu thông với Yêu loại, lâu dần Yêu tộc có thiện tâm cũng rất vui vẻ qua lại cùng Nguyệt Hoa Lâm. Thế nhưng Triều Âm Hồ tọa lạc tại bờ bắc, thủy thuộc về âm, tuy có ánh trăng chiếu rọi, bậc đắc đạo có thể ngộ ra áo diệu, song vẫn không tránh khỏi u ám. Lũ yêu loại ngu muội không thể nhờ đó mà khai mở thần trí, trong cơn hỗn loạn cuồng táo dần sinh, thế nên lũ yêu đồ ác nghịch mới liên tục quấy nhiễu.',
        '这落雪冰原属于极阴鬼地的边缘地区，因受到极阴鬼地的阴冷影响而终年冰封，飘落九阴寒雪，冰原分为外围、内围与核心三重区域，核心区域又名“冰镜”，鬼阴寒气与先天元气交融形成了通透光亮的镜面，这段时间恰逢临近鬼门开启的节点，自然阴风阵阵，怪我没跟道友你说清楚，害你担惊受怕了，哈哈哈。': 'Lạc Tuyết Băng Nguyên này thuộc về khu vực ven bờ của Cực Âm Quỷ Địa, chịu ảnh hưởng từ khí lạnh của Cực Âm Quỷ Địa mà quanh năm băng phong, tuyết lạnh Cửu Âm rơi suốt ngày đêm. Băng nguyên chia làm ba tầng: ngoại vi, nội vi và hạch tâm. Khu vực hạch tâm có tên là Băng Kính, quỷ âm hàn khí giao hòa cùng tiên thiên nguyên khí tạo thành mặt gương trong suốt sáng tỏ. Thời gian này vừa khéo lại gần thời điểm Quỷ Môn quan mở ra, tự nhiên âm phong từng trận, trách ta chưa giải thích rõ ràng với đạo hữu khiến ngươi phải kinh hãi lo sợ rồi, ha ha ha.'
    }
    dict_map.update(story_dialogues)
    # 11.2. Bổ sung toàn bộ 86 lời thoại dài (>= 50 ký tự) chuẩn Tiên Hiệp Hán-Việt
    story_dialogues_part3 = {
        '远古妖丹胚胎开始变形了，好像正在被一步步激化，成了！我得快去通知赤雀子道友丹药已炼制完毕，速速返回仙盟，免得夜长梦多。': 'Phôi thai yêu đan viễn cổ bắt đầu biến hình rồi, dường như đang từng bước được kích hoạt, thành rồi! Ta phải mau chóng đi báo cho Xích Tước Tử đạo hữu biết đan dược đã luyện chế xong xuôi, mau chóng trở về Tiên Minh, tránh để đêm dài lắm mộng.',
        '我追击桑道成后迷失了方向，误打误撞下找到了地烈火焰，就先将远古妖丹胚胎炼制成百炼妖丹，这次回来就是想通知道友你百炼妖丹已成，可以回去救治洛仙主了。': 'Ta truy kích Tang Đạo Thành rồi bị mất phương hướng, vô tình đụng phải ngọn Địa Liệt Hỏa Diễm, liền tranh thủ luyện chế phôi thai yêu đan viễn cổ thành Bách Luyện Yêu Đan. Lần này quay lại là muốn báo cho đạo hữu biết Bách Luyện Yêu Đan đã thành, có thể trở về cứu chữa cho Lạc tiên chủ rồi.',
        '恐怕我们还不能马上离开，桑道成被你击败后并没离开烈焰谷，而是偷偷的献祭了地火凶兽，把地火龙蛇兽复活了，我怕我们一离开，这地火龙蛇兽会肆虐人间。': 'E rằng chúng ta chưa thể rời đi ngay được. Tang Đạo Thành sau khi bị ngươi đánh bại vẫn chưa rời khỏi Liệt Diễm Cốc, mà lén lút hiến tế hung thú địa hỏa, làm sống lại Địa Hỏa Long Xà Thú! Ta e rằng nếu chúng ta vừa rời đi, Địa Hỏa Long Xà Thú này sẽ tàn sát nhân gian.',
        '事到如今，只有麻烦道友你去火云山找摩诃千仞祖师，向他要一些千年雄黄粉，这千年雄黄粉可以大幅度压制地火龙蛇兽力量，我们就可以封印它。': 'Sự tình đến nước này, chỉ đành phiền đạo hữu tới Hỏa Vân Sơn tìm Ma Ha Thiên Nhận tổ sư, xin ngài ấy một ít Bột Hùng Hoàng ngàn năm. Thứ Bột Hùng Hoàng ngàn năm này có thể áp chế mạnh mẽ sức mạnh của Địa Hỏa Long Xà Thú, khi đó chúng ta mới có thể phong ấn nó.',
        '地火龙蛇兽一事我已收到赤雀子的传信，这就是准备好的千年雄黄粉，趁着地火龙蛇兽刚复活不久，实力还没恢复，你速速赶回去封印它，不可让它危害人间。': 'Chuyện Địa Hỏa Long Xà Thú ta đã nhận được thư truyền tin của Xích Tước Tử. Đây là Bột Hùng Hoàng ngàn năm đã chuẩn bị sẵn, thừa lúc Địa Hỏa Long Xà Thú vừa mới hồi sinh, thực lực chưa hồi phục hoàn toàn, ngươi mau chóng quay về phong ấn nó, tuyệt đối không được để nó gieo họa cho nhân gian!',
        '这地火龙蛇兽不愧是凶兽至尊，实力还没恢复的情况下就已经这么凶残了，还好我有千年雄黄粉，待我将你封印后，你就浪不起来了。': 'Địa Hỏa Long Xà Thú này quả không hổ là hung thú chí tôn! Dù thực lực chưa hồi phục hoàn toàn mà đã hung tàn đến bực này. May mà ta có Bột Hùng Hoàng ngàn năm, đợi ta phong ấn ngươi lại rồi, xem ngươi còn tác oai tác quái thế nào được nữa!',
        '此事不急，虽然地火龙蛇兽已经封印了，但是烈焰谷还有魔族余孽，我需要留下来镇守，这百炼妖丹就由你带去给孙师弟吧。': 'Việc này không gấp. Tuy Địa Hỏa Long Xà Thú đã được phong ấn, song Liệt Diễm Cốc vẫn còn tàn dư Ma tộc, ta cần ở lại đây trấn thủ. Viên Bách Luyện Yêu Đan này giao cho ngươi mang về trao tận tay Tôn sư đệ.',
        '所以你这段时间先好好提升实力，待你实力够了，再出发，反正洛仙主已经昏迷了这么久了，也不在乎多睡一段时间。': 'Vì vậy khoảng thời gian này ngươi cứ việc chuyên tâm nâng cao thực lực, đợi khi thực lực đủ vững vàng rồi hãy xuất phát. Dù sao Lạc tiên chủ cũng đã hôn mê lâu như thế rồi, ngủ thêm ít ngày cũng chẳng sao.',
        '这段时间你的努力我都看在眼里，你们这一辈里面，我最看好你，有天赋、品性好而且还够努力，现在你实力也足够了，你这就将百炼妖丹送去无尘洞给孙师弟吧。': 'Thời gian qua sự nỗ lực của ngươi ta đều nhìn thấy rõ. Trong lứa vãn bối này ta coi trọng ngươi nhất, vừa có thiên phú, phẩm hạnh tốt lại cần cù siêng năng. Nay thực lực của ngươi đã đủ vững vàng, mau đem Bách Luyện Yêu Đan đến Vô Trần Động trao cho Tôn sư đệ đi.',
        '唉，此事说来话长。那妖狼王受伤逃回后，竟打算率领部族攻打月华林，我本想联络望月岛东部妖民与月华林、潮音湖，奈何，潮音湖弟子们居然选择了闭门自守，不与月华林配合。': 'Than ôi, chuyện này nói ra thì dài dòng. Tên Yêu Lang Vương kia sau khi bị thương chạy trốn trở về, lại toan tính dẫn dắt bộ tộc tấn công Nguyệt Hoa Lâm! Ta vốn định liên lạc với yêu dân phía đông Vọng Nguyệt Đảo cùng Nguyệt Hoa Lâm và Triều Âm Hồ, ngờ đâu đệ tử Triều Âm Hồ lại chọn cách đóng cửa cố thủ, không chịu phối hợp với Nguyệt Hoa Lâm.',
        '别再打了，我本无意伤人，可是若不打败你，估计你怎么样都不肯信我了！道友，我若要害人，你刚才就死了！现在，还是快让我用百炼妖丹为洛仙主救治病情吧！': 'Đừng đánh nữa! Ta vốn không có ý làm tổn thương ai, nhưng nếu không đánh bại đạo hữu thì chắc đạo hữu mãi mãi chẳng chịu tin ta! Đạo hữu à, nếu ta có lòng hại người thì vừa rồi đạo hữu đã mất mạng rồi! Bây giờ hãy mau để ta dùng Bách Luyện Yêu Đan cứu chữa cho Lạc tiên chủ đi!',
        '妄想！如非百叶飘踪他善恶不分，祖师怎会深受重伤！现在祖师苏醒才是潮音湖的第一要务，我只能答应你，在祖师苏醒后，我会如实报告，如何行事我们也只听从祖师决断。现在，恕不远送！': 'Hoang tưởng! Nếu không phải do Bách Diệp Phiêu Tung thiện ác bất phân thì tổ sư làm sao bị trọng thương đến mức này! Nay tổ sư tỉnh lại là việc hệ trọng hàng đầu của Triều Âm Hồ. Ta chỉ có thể hứa với ngươi rằng sau khi tổ sư tỉnh lại, ta sẽ bẩm báo đúng sự thật, còn hành sự ra sao chúng ta chỉ nghe theo quyết định của tổ sư. Giờ thì thứ lỗi không tiễn!',
        '少侠来得正好，东部妖民们已经得到了无尘宗师的秘计安排，在此埋伏斩杀妖狼王•蚀孤！你且助我等拖住妖狐王•心月，我好专心斩杀妖狼王！': 'Thiếu hiệp tới đúng lúc lắm! Yêu dân phía đông đã nhận được mật kế an bài của Vô Trần tông sư, đang mai phục tại đây để chém giết Yêu Lang Vương Thực Cô! Ngươi hãy hỗ trợ chúng ta kiềm chân Yêu Hồ Vương Tâm Nguyệt, để ta chuyên tâm chém chết Yêu Lang Vương!',
        '哼，你以为我真的不知道你们的诡计，妖狼王不过是我抛出去的诱饵而已，目的就是让你们集中力量去斩杀他，你们也真的乖乖就上钩了，真是一群蠢货。': 'Hừ, ngươi tưởng ta thực sự không biết quỷ kế của các ngươi sao? Yêu Lang Vương chẳng qua chỉ là con mồi ta tung ra mà thôi, mục đích là để các ngươi tập trung toàn lực tới vây giết hắn. Các ngươi quả nhiên ngoan ngoãn cắn câu, đúng là một lũ ngu xuẩn!',
        '那怎么办？我们现在就去阻止她？但她的魅惑之术太厉害，我们和她对战时很难防范，不若我先前往通知孙前辈？': 'Vậy phải làm sao đây? Chúng ta lập tức đi ngăn cản ả ta ư? Nhưng mị thuật của ả quá đỗi lợi hại, khi đối chiến rất khó đề phòng, hay là để ta đi báo trước cho Tôn tiền bối một tiếng?',
        '你不说我都忘了！百叶祖师很早曾经告诉过我，此地有一种灵花，名为“宁魂”。这种花朵能够压制妖狐这种擅长魂魄攻击的类型，我们这就去采集。': 'Ngươi không nhắc ta cũng quên khuấy mất! Bách Diệp tổ sư từ xưa từng bảo với ta, nơi này có một loài linh hoa tên là Ninh Hồn. Hoa này có thể khắc chế loại yêu hồ chuyên dùng đòn tấn công hồn phách, chúng ta lập tức đi hái ngay thôi!',
        '晚辈已经将百炼妖丹给洛仙主服用了，但是药力还在化解中，洛仙主还未苏醒，而斋航仙子仍无法释怀百叶飘踪导致百洛仙主昏迷一事，拒绝协助月华林。': 'Vãn bối đã dâng Bách Luyện Yêu Đan cho Lạc tiên chủ dùng rồi, nhưng dược lực vẫn đang trong quá trình hóa giải nên tiên chủ chưa tỉnh lại. Còn Trai Hàng tiên tử vẫn canh cánh trong lòng chuyện Bách Diệp Phiêu Tung làm Lạc tiên chủ hôn mê, nên kiên quyết từ chối hiệp trợ Nguyệt Hoa Lâm.',
        '晚辈离开潮音湖后，在望月岛巧遇猗与，并协助他拖住妖狐王，但是没想到反落入敌人圈套，妖狐王的目的乃是破坏东方月华结晶，因此晚辈特意过来向孙前辈求救。': 'Vãn bối sau khi rời khỏi Triều Âm Hồ, tình cờ gặp Y Y tại Vọng Nguyệt Đảo và đã hiệp trợ nàng kiềm chân Yêu Hồ Vương. Không ngờ lại trúng kế của địch, mục đích thực sự của Yêu Hồ Vương là phá hủy Nguyệt Hoa Kết Tinh ở phương đông! Vì thế vãn bối đặc biệt tới đây xin Tôn tiền bối ra tay cứu viện!',
        '没事儿，我们已启动月华林植物的自我防守机制，抵抗了妖族的进攻。只是有些门下弟子受到妖狐的魅惑，现在暂时还未清醒。': 'Không sao, chúng ta đã khởi động cơ chế tự phòng ngự của cây cỏ Nguyệt Hoa Lâm để ngăn cản đợt tấn công của Yêu tộc rồi. Chỉ có một số đệ tử dưới trướng trúng phải mị thuật của yêu hồ, hiện tại tạm thời vẫn chưa tỉnh táo.',
        '太好了，这样就不怕妖狐的魂魄攻击了，另外，你既已将百炼妖丹分解注入洛师妹体内，那她一旦醒来就一定会有动作，你现在速回潮音湖查看下情势。': 'Tuyệt vời! Như vậy thì không còn sợ công kích hồn phách của yêu hồ nữa. Ngoài ra, ngươi đã đem Bách Luyện Yêu Đan phân giải truyền vào thể nội của Lạc sư muội, một khi muội ấy tỉnh dậy ắt sẽ có hành động. Ngươi mau quay về Triều Âm Hồ xem xét tình hình ngay đi.',
        '你不需过谦，我自心中有数，你来的正好，妖狐王刚刚潜入我潮音湖，被我启动法阵击败，但还是被她拼着重伤逃脱，我现在身体还未痊愈，暂时无法使用法力，你帮我前去擒住妖狐王心月。': 'Ngươi không cần quá khiêm nhường, lòng ta tự hiểu rõ. Ngươi tới đúng lúc lắm! Yêu Hồ Vương vừa lẻn vào Triều Âm Hồ của ta, bị ta khởi động đại trận đánh bại, nhưng ả vẫn liều mạng chịu trọng thương tẩu thoát. Nay thương thế của ta chưa lành hẳn, tạm thời chưa thể thi triển pháp lực, ngươi hãy giúp ta đi truy bắt Yêu Hồ Vương Tâm Nguyệt!',
        '为了陵回，死又有何可惜？背叛月华林又如何，只可惜，我再也无法陪在陵回身边，也无法看到他称霸天下那一刻了！': 'Vì Lăng Hồi, chết thì có gì tiếc nuối? Phản bội Nguyệt Hoa Lâm thì đã sao! Chỉ tiếc là ta không còn được ở bên cạnh Lăng Hồi nữa, cũng chẳng thể tận mắt chứng kiến khoảnh khắc chàng xưng bá thiên hạ!',
        '哎，她也是个骄傲之人啊，这也是她的选择，并不是你的错。竟然妖狐王已死，这望月岛就再也兴不起波浪了，你可在潮音湖安心休息几天，再替我前去无尘洞找孙师兄传递口信。': 'Ai, ả cũng là một kẻ kiêu hãnh, đó là lựa chọn của ả, hoàn toàn không phải lỗi của ngươi. Nay Yêu Hồ Vương đã đền tội, Vọng Nguyệt Đảo này sẽ chẳng thể nổi sóng gió được nữa. Ngươi hãy an tâm nghỉ ngơi ở Triều Âm Hồ vài ngày, rồi thay ta tới Vô Trần Động chuyển lời cho Tôn sư huynh.',
        '这次望月岛危机你处理得很好，现在洛师妹也苏醒了，现在望月岛局势也暂缓一个段落，你需要抓紧这个缓冲期努力提高自身实力，以应对后面越来越艰巨的任务才行，你现在先去提升视力吧，等实力够了再来找我。': 'Nguy cơ Vọng Nguyệt Đảo lần này ngươi xử lý rất tốt! Nay Lạc sư muội đã tỉnh lại, cục diện Vọng Nguyệt Đảo cũng tạm thời yên ổn một thời gian. Ngươi cần tranh thủ quãng thời gian đệm này để dốc sức nâng cao thực lực bản thân, có vậy mới ứng phó nổi những nhiệm vụ gian nan phía sau. Giờ hãy đi bế quan tu luyện nâng cao thực lực trước, khi đủ mạnh hãy quay lại tìm ta.',
        '莫非陵回大公无私，一心只为魔道，故而牺牲自己的盟友，去成全魔道的整合？这样抱成一团之后，魔道反而更有力量。不过嘛，这对妖狐心月，真的就太残忍了……': 'Chẳng lẽ Lăng Hồi chí công vô tư, một lòng vì Ma đạo, cho nên mới hi sinh minh hữu của mình để hoàn thành việc thống nhất Ma đạo sao? Ôm trọn thành một khối như vậy, Ma đạo trái lại càng thêm lớn mạnh. Thế nhưng mà... đối với Yêu Hồ Tâm Nguyệt thì quả thực quá tàn nhẫn...',
        '不错，确实有些想法。唔，待我验证一二，若有所得，你倒是帮了大忙。现在洛师妹刚苏醒，身体还未痊愈，你帮我将洛神冰心玉带给她，好助她加快恢复。': 'Không tệ, quả là có suy nghĩ sâu sắc! Để ta nghiệm chứng đôi phần, nếu có thu hoạch thì ngươi đã giúp được một việc lớn đấy. Hiện giờ Lạc sư muội vừa mới tỉnh lại, thân thể chưa bình phục hoàn toàn, ngươi hãy giúp ta đem Lạc Thần Băng Tâm Ngọc trao cho muội ấy để trợ giúp muội ấy mau chóng bình phục.',
        '孙师兄还是一如既往的细心，辛苦少侠千里迢迢将此物送来给我了。幸好你来的及时，如果是过两天再送来，怕是都找不到我咯。': 'Tôn sư huynh vẫn chu đáo như xưa. Vất vả cho thiếu hiệp ngàn dặm xa xôi mang vật này đến cho ta. May mà ngươi tới kịp thời, nếu để hai ngày nữa mới đưa tới e là chẳng tìm thấy ta ở đây đâu.',
        '这些地方都在回归仙盟治下，现在又在进行清理重建。不若由我代仙主走一遍，收集药材的同时，也能够收集一些能量用来重建凌云界。': 'Những nơi này đều đang trở về dưới quyền kiểm soát của Tiên Minh, hiện tại đang được dọn dẹp và tái thiết. Chi bằng để vãn bối thay tiên chủ đi một chuyến, vừa thu thập dược liệu lại vừa có thể tích lũy thêm năng lượng để trùng tu Lăng Vân Giới.',
        '失敬，在下奉潮音湖洛前辈之命，分别前往惊鸿岭、烈焰谷和望月岛收集药材。只是，我对那药材也不甚了解，想先请教下这些药材分布在哪里，以及如何采集。': 'Thất kính! Tại hạ vâng mệnh Lạc tiền bối của Triều Âm Hồ, lần lượt tới Kinh Hồng Lĩnh, Liệt Diễm Cốc và Vọng Nguyệt Đảo để thu thập dược liệu. Ngặt nỗi tại hạ không am hiểu các loại dược liệu đó lắm, muốn xin thỉnh giáo xem chúng phân bố ở nơi nào và phải thu hái ra sao.',
        '我看下你要采集的药材先，你要采集的药材中有一部分我们这有，可以直接拿给你，剩下的部分有一种需要用生存于烈焰谷的凶兽之血才能得以保存的。我建议，你先往烈焰谷杀些凶兽取血后再往惊鸿岭和望月谷采集药材。': 'Để ta xem qua danh mục dược liệu ngươi cần thu thập trước đã. Trong số đó có một phần chỗ chúng ta đã có sẵn, có thể đưa thẳng cho ngươi. Phần còn lại có một loại bắt buộc phải dùng máu tươi của hung thú sinh sống tại Liệt Diễm Cốc mới bảo tồn được. Ta khuyên ngươi trước hết nên tới Liệt Diễm Cốc trảm sát hung thú lấy máu, sau đó hãy đi Kinh Hồng Lĩnh và Vọng Nguyệt Cốc để hái thuốc.',
        '嘻嘻，别说，还真有事情劳烦你，刚门下弟子传来消息，说望月岛内有凶兽聚集，师傅闭关炼丹，我又要在此主持门派事务，分不出人手前去探查，不知道友可否帮忙前去？': 'Hi hi, đừng nói nha, đúng là có việc phải phiền tới đạo hữu đấy! Vừa có đệ tử môn hạ truyền tin về, nói rằng trong Vọng Nguyệt Đảo có bầy hung thú đang tụ tập. Sư phụ đang bế quan luyện đan, ta lại phải chủ trì việc môn phái nên không thể phân chia nhân thủ đi thám thính. Chẳng hay đạo hữu có thể giúp một tay đi xem xét được không?',
        '竟然是星辰石现世，怪不得这些凶兽聚集起来，看来都晓得这星辰石的好处，不过既然被我发现了，那就没你们什么事啦，哈哈。先把带头的凶兽干掉，其他的就没胆留在这里了，开打！': 'Không ngờ lại là Tinh Thần Thạch xuất thế, hèn chi đám hung thú này lại tụ tập đông đảo như vậy, xem ra đều hiểu rõ chỗ tốt của Tinh Thần Thạch! Nhưng đã bị ta phát hiện thì không còn phần của các ngươi nữa rồi, ha ha! Trước tiên cứ giải quyết con hung thú đầu đàn đã, lũ còn lại ắt sợ mất mật chẳng dám ở lại. Khai chiến thôi!',
        '你又发现星辰石啦，我发现你运气很好呀，这一段时间里你都发现几次星辰石的线索了，难道你是传说中的天玄之人。': 'Ngươi lại tìm thấy Tinh Thần Thạch nữa rồi sao! Ta thấy vận khí của ngươi tốt ghê, dạo gần đây đã mấy lần phát hiện manh mối Tinh Thần Thạch rồi, lẽ nào ngươi chính là người trong truyền thuyết - Thiên Huyền Chi Nhân?',
        '你还真是有福之人，既然如此，我这刚炼制好的丹药你一并带去给孙师兄，看他怎么安排，另外你将刚获得的星辰石给我，我这边正好借助星辰石来恢复功力。': 'Ngươi đúng là người có phúc trạch sâu dày! Đã như vậy, số đan dược ta vừa luyện chế xong này ngươi hãy mang tới cho Tôn sư huynh, xem huynh ấy an bài thế nào. Ngoài ra hãy giao viên Tinh Thần Thạch vừa đoạt được cho ta, bên này ta vừa khéo có thể mượn linh lực của Tinh Thần Thạch để khôi phục công lực.',
        '好，师妹不愧精通药理，这么快就炼指出治疗苍师兄的丹药了，你速速将这丹药送去玉虚山给你苍祖师服下，你务必注意，等苍师兄服下丹药后，你要进入苍师兄的识海中，将盘踞在识海内的鬼王怨魂给消灭了，如此苍师兄才可苏醒。': 'Tốt lắm! Sư muội quả không hổ danh tinh thông dược lý, nhanh như vậy đã luyện chế ra đan dược chữa trị cho Thương sư huynh rồi! Ngươi mau mang đan dược này đến Ngọc Hư Sơn cho Thương tổ sư của ngươi uống. Hãy ghi nhớ thật kỹ: sau khi Thương sư huynh dùng đan dược, ngươi phải tiến vào trong thức hải của sư huynh để tiêu diệt oán hồn Quỷ Vương đang chiếm cứ nơi đó, có như vậy Thương sư huynh mới có thể thức tỉnh!',
        '丹药虽好，但也要你能消灭我识海中的鬼王怨魂，我才可苏醒啊，因此你也是功不可没，有功就有奖，你说给什么奖励好呢？': 'Đan dược tuy tốt nhưng cũng phải nhờ ngươi tiêu diệt oán hồn Quỷ Vương trong thức hải của ta thì ta mới có thể tỉnh lại. Vì thế công lao của ngươi không thể xóa nhòa! Có công ắt có thưởng, ngươi nói xem nên ban thưởng thứ gì cho xứng đây?',
        '苍冥子师兄苏醒一事肯定瞒不过魔族，我怕他们会趁着苍师兄刚苏醒，实力还未恢复之际攻打玉虚山，你这段时间尽快提升实力，到时候好过去玉虚山帮忙抵抗魔族来袭。': 'Chuyện Thương Minh Tử sư huynh tỉnh lại chắc chắn không giấu nổi Ma tộc. Ta e rằng bọn chúng sẽ thừa lúc Thương sư huynh vừa mới thức tỉnh, thực lực chưa hồi phục để tấn công Ngọc Hư Sơn. Ngươi thời gian này hãy mau chóng nâng cao thực lực, đến lúc đó tới Ngọc Hư Sơn hiệp trợ chống cự Ma tộc xâm lăng!',
        '你来的刚好，我刚刚卜了一卦，一个月后，日落之后黑夜永临，鬼门开启，我担心魔族会借此聚拢无数恶鬼攻打玉虚山，你速速前往玉虚山通知监兵神将做好准备。': 'Ngươi tới vừa đúng lúc lắm! Ta vừa mới gieo một quẻ: một tháng sau, khi mặt trời lặn thì màn đêm vĩnh cửu sẽ buông xuống, Quỷ Môn quan mở ra! Ta lo Ma tộc sẽ nhân cơ hội này tập hợp vô số ác quỷ tấn công Ngọc Hư Sơn. Ngươi hãy lập tức tới Ngọc Hư Sơn thông báo cho Giám Binh thần tướng chuẩn bị sẵn sàng nghênh địch!',
        '魔族在侧，实在是不敢一日耽搁，孙祖师近日卜卦得知一个月后黑夜永临，鬼门开启，担心魔族借此机会聚集恶鬼攻打玉虚山，特命我前来通报一声，好让你们早做准备。': 'Ma tộc rình rập bên cạnh, thực sự không dám chậm trễ một ngày nào. Tôn tổ sư mấy ngày trước gieo quẻ biết được một tháng sau màn đêm vĩnh hằng giáng thế, Quỷ Môn quan khai mở, lo ngại Ma tộc thừa cơ tập hợp ác quỷ công đánh Ngọc Hư Sơn, nên đặc biệt phái vãn bối tới báo tin một tiếng để các vị sớm lo liệu chuẩn bị.',
        '孙师弟真是费心了，仙盟能有如今这稳定的局势，都是多亏了孙师弟，我最近听洛师妹传信，说你运气很好，我这有一件事情，毫无头绪，就需要一个好运气之人帮我碰碰运气，不知你是否有空帮我？': 'Tôn sư đệ thật là nhọc lòng lo liệu! Tiên Minh có được cục diện ổn định như ngày hôm nay phần lớn đều nhờ vào Tôn sư đệ. Dạo gần đây ta nghe Lạc sư muội gửi thư khen ngợi vận khí của ngươi rất tốt. Chỗ ta có một việc hoàn toàn không có manh mối, đang cần một người có phúc duyên tốt giúp ta thử thời vận, không rõ ngươi có rảnh rỗi giúp ta một phen không?',
        '你也不用有太多压力，顺其自然就好，你先去找监兵神将，看看他有没有任务是要去落雪冰原的，有的话以他的任务为主，再看能不能顺便探查到寒蝉玉笛的下落。': 'Ngươi cũng không cần quá áp lực, cứ thuận theo tự nhiên là được. Trước tiên ngươi hãy tới tìm Giám Binh thần tướng xem ngài ấy có nhiệm vụ gì tới Lạc Tuyết Băng Nguyên không, nếu có thì lấy nhiệm vụ của ngài ấy làm chính, rồi xem có thể nhân tiện dò la tung tích của Hàn Thiềm Ngọc Địch hay không.',
        '你别说，还真有事情麻烦你。为了预防鬼门开万鬼聚，我需要凶兽血液浇注在护山法阵的阵眼上，门派库存的血液已不多，道友你去落雪冰原可顺手击杀凶兽并取其血液回来。': 'Đừng nói nha, đúng là có việc phải làm phiền đạo hữu rồi! Để phòng bị Quỷ Môn quan khai mở, vạn quỷ tụ hội, ta cần máu tươi hung thú để tưới lên trận nhãn của hộ sơn đại trận. Lượng máu dự trữ trong môn phái nay đã cạn, đạo hữu tới Lạc Tuyết Băng Nguyên có thể tiện tay trảm sát hung thú và mang máu tươi về đây.',
        '已经取回，我在落雪冰原里转了三天才遇到这只凶兽，这落雪冰原也太大太冷太荒芜了吧，还阴风阵阵的，听得我心里发毛呀！': 'Đã mang về rồi đây ạ! Vãn bối đi vòng quanh Lạc Tuyết Băng Nguyên suốt ba ngày trời mới gặp được con hung thú này. Nơi Lạc Tuyết Băng Nguyên đó vừa rộng lớn, vừa lạnh lẽo hoang vu, lại còn từng cơn âm phong gào thét từng chặp, nghe mà rợn cả tóc gáy!',
        '是的，修行者若能心入冰镜，便可拷问自身，解脱一切心魔障碍，但是那里鬼阴寒气和先天元气交汇，时冷时热，功力但凡差一点的，无法承受两种力量的侵蚀，会顷刻毙命，十分危险，这十几年来已经很少有修行者前往尝试心入冰镜了。': 'Đúng vậy! Tu hành giả nếu có thể Tâm Nhập Băng Kính thì sẽ tự khảo vấn bản tâm, giải trừ mọi tâm ma chướng ngại. Thế nhưng nơi đó là chỗ giao hội giữa Quỷ Âm hàn khí và tiên thiên nguyên khí, lúc lạnh lúc nóng thất thường. Phàm là tu vi kém một chút, không chịu nổi sự ăn mòn của hai luồng sức mạnh thì sẽ vong mạng ngay tức khắc, vô cùng hiểm nguy! Hơn mười năm qua đã rất hiếm tu hành giả dám tới đó thử Tâm Nhập Băng Kính.',
        '我看道友你基础扎实，应该可以在那里坚持半天时间，怎么，你想去尝试心入冰镜？万万不可，心入冰镜后，不知何时才能清醒，一旦超过你可坚持的时间，分分钟就会被九阴寒气倾入体内冻死，道友切不可冒险！': 'Ta thấy đạo hữu căn cơ vững chắc, chắc hẳn có thể kiên trì ở đó được nửa ngày. Sao, đạo hữu muốn thử Tâm Nhập Băng Kính ư? Vạn vạn lần không được! Khi Tâm Nhập Băng Kính rồi chẳng biết lúc nào mới tỉnh lại, một khi vượt quá giới hạn chịu đựng của bản thân thì chỉ trong chớp mắt sẽ bị Cửu Âm hàn khí xâm nhập cơ thể mà đông cứng đến chết, đạo hữu tuyệt đối không nên mạo hiểm!',
        '笛身清灵，驻有寒蝉，声入九霄，碧落黄泉，没错，这就是百叶师弟的寒蝉玉笛，你呀，真是运势无双之人，别人找了多少年而不得的东西，你这才去了几天就已经找到了，不服不行。': 'Thân sáo thanh linh, hàn thiềm ngự trị, tiếng vang cửu tiêu, bích lạc hoàng tuyền! Không sai, đây chính là Hàn Thiềm Ngọc Địch của Bách Diệp sư đệ! Ngươi quả thực là kẻ có vận số vô song, thứ mà người khác tìm kiếm bao năm không thấy, ngươi mới đi có mấy ngày đã tìm ra rồi, không khâm phục không được.',
        '别开心太早，鬼门已开启，万鬼齐聚，现在门下弟子已各司其职，但是后山镇压的鬼将又开始蠢蠢欲动，你替我前去加固阵法，重新将他封印，防止他出来闹事。': 'Đừng vội mừng! Quỷ Môn quan đã mở, vạn quỷ tề tụ, hiện tại đệ tử môn hạ đều đã vào vị trí. Nhưng Quỷ tướng bị trấn áp ở hậu sơn lại bắt đầu rục rịch, ngươi hãy thay ta tới gia cố trận pháp, phong ấn hắn lại lần nữa, đề phòng hắn xông ra làm loạn.',
        '你这老鬼，都被封印了上千年，还总想着兴风作浪，还是老老实实吃斋念佛修成正果才是出路，待我来帮你减少欲望。': 'Lão quỷ nhà ngươi, đã bị phong ấn ngàn năm rồi mà vẫn cứ nhăm nhe làm sóng làm gió! Chi bằng cứ ngoan ngoãn ăn chay niệm Phật tu thành chính quả mới là đường sáng, để ta tới giúp ngươi diệt bớt tà niệm!',
        '此次大战，幸好有你提前报信，让我们提前做了准备，才没有被打的措手不及，加上你又找回了百叶师弟的寒蝉玉笛，还重新封印了鬼将，居功至伟啊。': 'Trận đại chiến lần này may mà có ngươi báo tin trước, giúp chúng ta sớm chuẩn bị chu đáo nên không bị đánh úp trở tay không kịp. Lại thêm ngươi tìm lại được Hàn Thiềm Ngọc Địch cho Bách Diệp sư đệ, rồi còn phong ấn Quỷ tướng, công lao to lớn vô cùng!',
        '哈哈，说你谦虚吗，你有时候又不客气，好了，现在战斗也结束了，你这几天先好好休息下再来找我，我有任务给你。': 'Ha ha, bảo ngươi khiêm tốn thì đôi khi lại chẳng khách sáo chút nào! Được rồi, nay chiến sự cũng đã tạm vãn, mấy ngày tới ngươi hãy nghỉ ngơi cho thật tốt rồi hẵng đến tìm ta, ta có nhiệm vụ mới giao cho ngươi.',
        '苍祖师刚一苏醒，就让晚辈前去落雪冰原寻找寒蝉玉笛，并将之重新开光，他希望前辈您能像这玉笛一样，褪去风霜，重新展露你的光芒。': 'Thương tổ sư vừa tỉnh lại liền phái vãn bối tới Lạc Tuyết Băng Nguyên tìm kiếm Hàn Thiềm Ngọc Địch và khai quang lại cho nó. Ngài ấy mong tiền bối cũng giống như ngọc địch này, rũ sạch sương gió ngút trời, một lần nữa tỏa sáng rực rỡ.',
        '唉，我愧对师兄啊，这些年来，我一直在自责，如果我不那么容易轻信他人，当时就不会有那么多仙盟精锐因我而死，他们死的不值啊！': 'Than ôi, ta hổ thẹn với sư huynh lắm! Bao năm qua ta luôn tự dằn vặt bản thân. Nếu khi xưa ta không dễ dàng tin người như vậy thì đã không có nhiều tinh anh Tiên Minh vì ta mà bỏ mạng, cái chết của họ thực sự quá oan uổng!',
        '人谁无过，苍祖师说只要祖师你坚定道心，功过是非自有后人来断，如果祖师你一直陷入过往无法自拔，反而愧对了这天下人族，愧对了昔日凌霄祖师的教导啊！': 'Con người ai mà không có lỗi lầm! Thương tổ sư có nói, chỉ cần tổ sư kiên định đạo tâm, công tội đúng sai ắt có hậu nhân định đoạt. Nếu tổ sư cứ mãi chìm đắm trong quá khứ không thể tự thoát ra thì mới là phụ lòng thiên hạ Nhân tộc, phụ lòng chỉ dạy của Lăng Tiêu tổ sư năm xưa!',
        '凌霄祖师，是啊，我如今这样自怨自艾，更是愧对凌霄祖师啊，我明白了，道心自然，我要遵从内心，多谢苍师兄的点醒，也要多谢少侠你不辞辛苦送来这玉笛。': 'Lăng Tiêu tổ sư... Phải rồi! Ta nay cứ oán trời trách đất thế này lại càng có lỗi với Lăng Tiêu tổ sư hơn. Ta hiểu rồi, đạo tâm tự nhiên, ta cần thuận theo nội tâm! Đa tạ Thương sư huynh đã điểm tỉnh, cũng đa tạ thiếu hiệp không quản gian lao đưa ngọc địch này tới đây.',
        '也好，那你去落雪冰原收集逆阴紫土和九阴寒雪回来，我需要用他们来制作化阴陶土笛，用以驱散鬼族的阴怨之气。': 'Cũng tốt! Vậy ngươi hãy tới Lạc Tuyết Băng Nguyên thu thập Nghịch Âm Tử Thổ và Cửu Âm Hàn Tuyết mang về. Ta cần dùng chúng để chế tác Hóa Âm Đào Thổ Địch nhằm xua tan âm oán chi khí của Quỷ tộc.',
        '很好，我这就开始制作化阴陶土笛，这化阴陶土笛，只要注入月华，再吹奏仙曲，就能使得鬼族的阴怨之气被驱散，从而变得可以交流。': 'Tốt lắm, ta lập tức bắt tay vào chế tác Hóa Âm Đào Thổ Địch. Ống sáo gốm này chỉ cần truyền ánh nguyệt hoa vào rồi tấu lên tiên khúc là có thể xua tan âm oán chi khí của Quỷ tộc, từ đó đôi bên có thể giao lưu trò chuyện.',
        '月华属阴，但是又带有一丝太阳精气，将其融入这陶笛中，吹奏时的声音就带有一丝太阳精气，可驱散鬼族阴怨之气，你现在拿着这个化阴陶土笛前去落雪冰原，交给鬼族族长，就说当年之事我已不追究，问她是否可以不参与仙魔之战。': 'Nguyệt hoa thuộc âm, song lại hàm chứa một tia thái dương tinh khí. Hòa quyện nó vào trong sáo gốm này thì âm thanh khi thổi sẽ mang theo thái dương tinh khí, có thể xua tan âm oán chi khí của Quỷ tộc. Nay ngươi hãy cầm lấy Hóa Âm Đào Thổ Địch này tới Lạc Tuyết Băng Nguyên giao cho Quỷ tộc tộc trưởng, bảo rằng chuyện năm xưa ta không còn truy cứu nữa, hỏi xem nàng ấy có thể không tham gia vào cuộc chiến Tiên Ma hay không.',
        '启禀前辈，百叶祖师已经解开心结了，他还是觉得鬼族乃可信之盟友，因此特地炼制了这化阴陶土笛，用于帮助鬼族驱散阴怨之气。': 'Khởi bẩm tiền bối, Bách Diệp tổ sư đã tháo gỡ được tâm kết rồi! Ngài ấy vẫn coi Quỷ tộc là minh hữu đáng tin cậy, vì vậy mới đặc biệt luyện chế ra Hóa Âm Đào Thổ Địch này để giúp Quỷ tộc xua tan âm oán chi khí.',
        '其实说难也不难，只需要在五大门派禁地施展凌云界的空间力量，通过五行灵石，提取五行元气，稳定凌云界的空间结构，即可完成重建凌云界的最后步骤。': 'Thực ra nói khó cũng chẳng khó: chỉ cần ở tại cấm địa của ngũ đại môn phái thi triển không gian chi lực của Lăng Vân Giới, mượn Ngũ Hành Linh Thạch để rút ra ngũ hành nguyên khí, củng cố kết cấu không gian của Lăng Vân Giới, là có thể hoàn tất bước cuối cùng trùng tu Lăng Vân Giới.',
        '当年凌霄祖师破碎虚空云游之前，曾下过禁制，需要具备空间体质的仙盟弟子才可以进入各门派禁地提取五行元气，不然提取之人会被空间力量撕裂，而当今仙盟弟子中，唯有你是空间体质，所以此事只能你去。': 'Năm xưa trước khi Lăng Tiêu tổ sư phá toái hư không vân du thiên ngoại đã từng hạ cấm chế: phải là đệ tử Tiên Minh có Không Gian Thể Chất mới được phép tiến vào cấm địa các phái trích xuất ngũ hành nguyên khí, bằng không kẻ đó sẽ bị xé nát bởi không gian chi lực! Mà trong số các đệ tử Tiên Minh hiện nay, duy chỉ có ngươi sở hữu Không Gian Thể Chất, do đó việc này chỉ có thể giao cho ngươi.',
        '很简单，先通过我的考验，只要你能打败压制实力下的我，就说明你有能力承受空间之力，不然贸然提取五行元气只会让你爆体而亡。': 'Rất đơn giản, trước tiên phải thông qua khảo nghiệm của ta đã! Chỉ cần ngươi có thể đánh bại ta khi ta đã tự áp chế thực lực thì chứng tỏ ngươi có đủ khả năng chịu đựng không gian chi lực, nếu không mạo muội trích xuất ngũ hành nguyên khí sẽ chỉ khiến ngươi nổ tung mà chết.',
        '回禀祖师，苍祖师身体已经恢复了，只是最近几日他心绪不宁，总感觉有事情要发生，特派遣晚辈来求孙祖师卜上一卦。': 'Hồi bẩm tổ sư, Thương tổ sư thân thể đã hoàn toàn bình phục, chỉ là mấy ngày gần đây ngài ấy tâm thần bất an, luôn linh cảm sắp có chuyện chẳng lành xảy ra, nên đặc biệt phái vãn bối tới xin Tôn tổ sư gieo một quẻ bói.',
        '不急，此卦也表明如果顺时应运，必欣欣向荣，是死而后生之卦，看来我们需要早做准备，你前去月华林，让百叶师弟多注意下望月岛魔族动向，我怀疑那边会有异动。': 'Không vội! Quẻ này cũng chỉ rõ nếu thuận thời ứng vận ắt sẽ hưng thịnh phồn vinh, chính là quẻ chết rồi hồi sinh. Xem ra chúng ta cần sớm chuẩn bị. Ngươi hãy tới Nguyệt Hoa Lâm, dặn Bách Diệp sư đệ chú ý sát sao động tĩnh Ma tộc ở Vọng Nguyệt Đảo, ta nghi ngờ bên đó sắp có biến cố lớn.',
        '咦，你怎么来了？我这边正愁着呢，望月岛不知为何，突然出现了魔力潮汐，并且正逐渐加强，如果无法解决，那望月岛上的生物都会受其影响，要么发狂要么死亡。': 'Ủa, sao ngươi lại tới đây? Bên này ta đang đau đầu đây! Vọng Nguyệt Đảo chẳng hiểu vì sao đột nhiên xuất hiện ma lực triều tịch, hơn nữa đang dần dần mạnh lên. Nếu không giải quyết được thì sinh linh trên đảo đều sẽ chịu ảnh hưởng, không phát cuồng thì cũng mất mạng!',
        '回禀祖师，晚辈本来跟在苍祖师身边修行，但是最近苍祖师心绪不宁，请孙祖师卜卦，卦象显示大凶，并且孙祖师担心是由望月岛这边发起，特意让我来通知一番。': 'Hồi bẩm tổ sư, vãn bối vốn theo Thương tổ sư tu hành, song gần đây ngài ấy tâm thần bất an, thỉnh Tôn tổ sư bói một quẻ thấy đại hung. Tôn tổ sư lo ngại kiếp nạn khởi phát từ Vọng Nguyệt Đảo nên đặc biệt sai vãn bối tới đây bẩm báo một tiếng.',
        '嗯，孙师弟的卜卦一向很准，加上这突然出现的魔力潮汐时间又太过巧合，不得不防，这样，你前去望月岛找妖族长老占罗星，看他那边有什么消息。': 'Ừm, quẻ bói của Tôn sư đệ trước nay luôn chuẩn xác, lại thêm đợt ma lực triều tịch đột ngột này thời điểm quá mức trùng hợp, không thể không phòng! Thế này đi, ngươi mau tới Vọng Nguyệt Đảo tìm Yêu tộc trưởng lão Chiêm La Tinh, xem bên đó có tin tức gì không.',
        '你来的刚好，我刚收到情报，这次魔力潮汐乃魔族搞的鬼，他们在湖水中设置了一个法阵用来凝聚魔力，不知是要用来做什么。': 'Ngươi tới vừa đúng lúc lắm! Ta vừa nhận được tình báo, đợt ma lực triều tịch lần này chính là do Ma tộc giở trò. Bọn chúng đã bày một đại trận dưới đáy hồ để ngưng tụ ma lực, chẳng biết là toan tính làm chuyện gì.',
        '你回来的刚好，我收到消息，有大批魔族众人正在向无尘洞聚集，你快赶回去通知孙师弟，我还需驻守望月岛，暂时不能过去。': 'Ngươi về vừa khéo lắm! Ta vừa nhận được tin báo, có lượng lớn người của Ma tộc đang rầm rộ kéo về phía Vô Trần Động! Ngươi mau quay về báo cho Tôn sư đệ biết, ta còn phải trấn thủ Vọng Nguyệt Đảo, tạm thời chưa thể qua đó được.',
        '我已料到他们会攻打无尘洞了，他们收集的魔力估计是要引发之前我们收集那些被污染的星辰石产生共鸣，然后爆炸，再乘乱进攻。': 'Ta đã liệu trước chúng sẽ tấn công Vô Trần Động rồi! Lượng ma lực bọn chúng thu thập e rằng là nhằm kích phát cộng hưởng với đám Tinh Thần Thạch bị ô nhiễm mà chúng ta thu gom trước đây, gây ra bạo liệt rồi thừa cơ hỗn loạn xông vào.',
        '既然我们已经知晓了他们的诡计，我们就来个将计就计，你先去把那些被污染的星辰石封印起来，使其失去活性，这样就不会受共鸣影响，我这边另外准备一些假的星辰石，到时候假装爆炸，骗他们进来，我们再来个瓮中捉鳖。': 'Đã biết rõ quỷ kế của chúng, chúng ta sẽ tương kế tựu kế! Ngươi trước tiên hãy đi phong ấn toàn bộ đám Tinh Thần Thạch bị ô nhiễm kia lại, khiến chúng mất đi hoạt tính, như vậy sẽ không bị ảnh hưởng bởi cộng hưởng nữa. Ta ở đây sẽ chuẩn bị một số Tinh Thần Thạch giả, đến lúc đó giả vờ bạo phát nổ tung để lừa chúng tràn vào, rồi chúng ta sẽ đóng cửa bắt ba ba!',
        '嗬嗬，你们难道真以为我看不出这不过是你们将计就计罢了？哈哈，人类果然都是愚蠢又自以为是的东西啊。要不是自从我少年成功用计大破仙盟后，一直受到魔道众长老的排挤，此时的我又怎会破罐破摔，来赴你孙俱行的这场死局？可笑，你们居然以为自己的计谋有多成功呢！哈哈哈哈~': 'Hô hô, các ngươi tưởng rằng ta không nhận ra đây chẳng qua là kế tương kế tựu kế của các ngươi sao? Ha ha, loài người quả nhiên đều là lũ ngu muội tự cho mình là đúng! Nếu không phải từ lúc thiếu thời ta dùng diệu kế đại phá Tiên Minh rồi luôn bị các trưởng lão Ma đạo bài xích cô lập, thì giờ này ta đâu đến nỗi liều mạng đập nồi dìm thuyền, tự thân dấn bước vào tử cục của Tôn Cụ Hành ngươi chứ? Buồn cười thật, các ngươi lại ngỡ mưu kế của mình đắc thắng lắm sao! Ha ha ha ha!',
        '说实话，我觉得很可惜。第一次你用计，我却在闭关之中；第二次我用计，你却被自己人拖累。我们二人终究无法真正交手。': 'Nói thật lòng, ta cảm thấy vô cùng tiếc nuối. Lần đầu ngươi dùng mưu thì ta lại đang bế quan; lần thứ hai ta dùng kế thì ngươi lại bị chính đồng bọn cản trở. Hai người chúng ta rốt cuộc vẫn chẳng thể đường đường chính chính phân tài cao thấp.',
        '嘿嘿，你怎知没有机会！本魔主秉天地魔气怨气而生，只要这世间还有魔气怨气，我就不死不灭，你们拿什么杀死我！而且就算到了现在，我也早就留下了计谋对付魔道长老以及仙盟。': 'Hắc hắc, sao ngươi biết là không còn cơ hội! Bản ma chủ hấp thu ma khí cùng oán khí của đất trời mà sinh ra, chỉ cần thế gian này còn ma khí oán niệm thì ta vĩnh viễn bất tử bất diệt, các ngươi lấy cái gì giết được ta! Huống hồ cho dù tới lúc này, ta cũng đã sớm bố trí sẵn kế sách để trừng phạt đám trưởng lão Ma đạo cùng Tiên Minh rồi!',
        '我已查到资料，当年凌霄祖师是通过虚空之石将魔神放逐到虚空中，虚空之石可以大幅度压制魔神力量，并可放逐任何事物到虚空，但是使用后会耗尽能量，祖师就把虚空之石封印起来，埋藏在火云山内吸收能量！': 'Ta đã tra cứu được điển tịch: Năm xưa Lăng Tiêu tổ sư chính là mượn Hư Không Chi Thạch để lưu đày Ma Thần vào hư không vô tận! Hư Không Chi Thạch có thể áp chế mạnh mẽ sức mạnh Ma Thần và lưu đày vạn vật vào cõi hư vô, song dùng xong sẽ cạn kiệt năng lượng. Vì vậy tổ sư đã phong ấn Hư Không Chi Thạch chôn sâu trong Hỏa Vân Sơn để hấp thụ linh năng!',
        '需要用具有空间之力的人类血液去解封，刚好你就具备空间之力，你要到火云山将你的血液滴在封印处，就可解封虚空之石。': 'Cần phải dùng máu tươi của người có không gian chi lực mới giải phong được. Vừa vặn ngươi lại sở hữu không gian chi lực, ngươi hãy tới Hỏa Vân Sơn nhỏ máu của mình lên trận nhãn phong ấn là có thể giải phong Hư Không Chi Thạch.',
        '哈哈哈，当年我纵横天下，只败在凌霄手下，坏了我魔族一统天下的大好局势，没想到待我重新归来之时，他竟然已经不在了，哈哈哈哈，这下还有谁是我的对手！': 'Ha ha ha! Năm xưa ta tung hoành thiên hạ, duy chỉ bại dưới tay Lăng Tiêu, làm lỡ dở đại cục thống nhất thiên hạ của Ma tộc ta. Không ngờ khi ta trùng sinh trở lại thì hắn đã sớm chẳng còn ở đây nữa rồi! Ha ha ha ha, phen này còn ai xứng làm đối thủ của ta nữa!',
        '交给我吧，我重新将其封印起来埋藏于火云山中汲取能量，说不定未来又有需要它的时候！你先去好好休息，经过这次大战，我想应该有很长一段时间魔族不敢再出来了，剩下的就是慢慢消灭他们了。': 'Giao lại cho ta đi, ta sẽ phong ấn nó lại chôn sâu trong Hỏa Vân Sơn để tiếp tục hấp thu linh năng, nói không chừng mai sau lại có lúc cần dùng tới! Ngươi hãy đi nghỉ ngơi cho lại sức, trải qua trận đại chiến này ta tin chắc một thời gian dài Ma tộc sẽ chẳng dám lộ diện nữa, việc còn lại chỉ là từng bước tiêu diệt tàn quân của chúng mà thôi.',
        '试炼已经开启，仙子设置了五大试炼，玉虚化身、月华化身、潮音化身、火云化身、无尘化身，能否通过试炼获得奖励，就看你仙法造化是否足够高深了。': 'Thí luyện đã mở! Tiên tử đã thiết lập năm đại thí luyện: Ngọc Hư hóa thân, Nguyệt Hoa hóa thân, Triều Âm hóa thân, Hỏa Vân hóa thân và Vô Trần hóa thân. Liệu có thể vượt qua thí luyện đoạt lấy phần thưởng hay không hoàn toàn trông cậy vào tạo hóa và tiên pháp của ngươi có đủ thâm sâu hay không.',
        '不错不错，凌云仙盟现在有你这么优秀的修仙之人，可以说是后继有人了。少年，你已经通关了所有试炼，去找天一居士退出凝光台吧。': 'Không tệ, không tệ! Lăng Vân Tiên Minh nay có một tu tiên giả ưu tú như ngươi quả thật là hậu sinh khả úy! Thiếu niên, ngươi đã vượt qua toàn bộ thí luyện rồi, mau tới tìm Thiên Nhất Cư Sĩ để rời khỏi Ngưng Quang Đài đi.',
        '你居然能够一天通过两次试炼，看来我们得重新审视你的实力了。不过这次可没有奖励给你,快去找天一居士离开这里吧。': 'Ngươi vậy mà trong một ngày có thể thông qua thí luyện tới hai lần, xem ra chúng ta phải đánh giá lại thực lực của ngươi rồi! Tuy nhiên lần này không có thêm phần thưởng đâu, mau đi tìm Thiên Nhất Cư Sĩ để rời khỏi đây đi.',
        '我苦苦苦苦坚持这份执念，寻觅这段爱情中的寄托，可漫长的岁月，与不断消散的灵魂，让我，让我快要忘记她的模样了，求求你们，帮帮我吧，平衡迷情境的五行，让吸星盘重新启用，让我再看一眼，哪怕，哪怕只是模糊的半眼，让我，看看她吧。': 'Ta đau khổ ôm giữ chấp niệm này, mỏi mòn tìm kiếm bến đỗ cho mối tình khắc cốt ghi tâm. Nhưng năm tháng đằng đẵng cùng linh hồn không ngừng tiêu tán khiến ta... khiến ta sắp quên mất dung nhan nàng rồi! Cầu xin các ngươi... hãy giúp ta cân bằng ngũ hành của Mê Tình Cảnh, tái khởi động Hấp Tinh Bàn để ta được nhìn nàng thêm một lần nữa... Dẫu chỉ là... dẫu chỉ là nửa ánh nhìn mờ ảo, xin hãy cho ta... được thấy nàng!',
        '谢谢你们，我终于，终于可以见到勾陈最后的一缕神念，我，可以安心了，迷情境五行也已经平衡了，你们也可以离开了。': 'Đa tạ các ngươi... Cuối cùng, cuối cùng ta cũng được tương phùng với một sợi thần niệm sau cùng của Câu Trần rồi. Ta... đã có thể an lòng! Ngũ hành Mê Tình Cảnh nay đã quân bình, các ngươi cũng có thể rời đi rồi.',
        '我已经，已经重启了吸星盘，但是勾陈，勾陈的神念被魔将血魂所影响，变得神志不清，我需要，需要维持吸星盘的启动，没办法同时，同时消灭魔将血魂，拜托你们帮我，前去消灭魔将血魂，只有这样，才能让勾陈神念恢复清醒。': 'Ta đã... đã khởi động lại Hấp Tinh Bàn, nhưng thần niệm của Câu Trần bị Huyết Hồn của Ma tướng làm ô nhiễm nên trở nên điên loạn mất trí. Ta cần... cần phải duy trì Hấp Tinh Bàn vận chuyển nên không thể đồng thời tiêu diệt Ma tướng Huyết Hồn. Khẩn cầu các ngươi giúp ta tiêu diệt Ma tướng Huyết Hồn, chỉ có vậy mới giúp thần niệm Câu Trần tỉnh táo lại được!',
        '迷情境五行尚未平衡，我的吸星盘也无法开启，快点儿，快点儿让五行平衡，我才能，才能启动吸星盘，找到勾陈，勾陈最后一缕神念。': 'Ngũ hành trong Mê Tình Cảnh chưa được cân bằng, Hấp Tinh Bàn của ta không cách nào khởi động được. Mau lên... mau làm cho ngũ hành quân bình, ta mới có thể... mới có thể mở Hấp Tinh Bàn để tìm kiếm một sợi thần niệm cuối cùng của Câu Trần!',
        '开门居西北乾宫，五行属金。乾卦是八卦之首，为天为父，喻万物开始之意。我这开门阵眼和其他阵眼可不一样，并非团队作战，而是需要一个人连续答对3道题目，才能破解。你有信心答对所有题目吗？': 'Khai Môn ngự tại Càn Cung phương tây bắc, ngũ hành thuộc Kim. Quẻ Càn đứng đầu Bát Quái, tượng trưng cho Trời, cho Cha, mang ý niệm khởi nguyên của vạn vật. Trận nhãn Khai Môn của ta khác biệt với các trận nhãn khác, không phải dùng sức tác chiến tập thể mà cần một người liên tục trả lời đúng 3 câu hỏi mới có thể phá giải. Ngươi có tự tin đối đáp chuẩn xác toàn bộ không?',
        '我这杜门居东南巽宫，属木，旺于春季，死于秋。作为最后一门，绝不会让你像之前七门那样轻易破解，你确定要破解阵眼？': 'Đỗ Môn của ta ngự tại Tốn Cung phương đông nam, thuộc Mộc, vượng vào mùa xuân, suy tàn vào mùa thu. Là cửa ải sau cùng, quyết chẳng để ngươi dễ dàng phá giải như bảy môn trước đó đâu! Ngươi chắc chắn muốn phá trận nhãn này chứ?'
    }
    dict_map.update(story_dialogues_part3)
    # 11.3. Bổ sung toàn bộ 85 lời thoại trung bình (35 - 49 ký tự) chuẩn Tiên Hiệp Hán-Việt
    story_dialogues_part4 = {
        '这地烈火焰温度这么高，远古妖丹胚胎能顶得住吗？不管了，相信赤雀子一把，拼一拼吧。': 'Địa Liệt Hỏa Diễm này nhiệt độ cao đến thế, phôi thai yêu đan viễn cổ liệu có trụ nổi không? Kệ đi, tin tưởng Xích Tước Tử một phen, liều một phen xem sao!',
        '幸不辱命，祖师，上次赶着要去封印地火龙蛇兽，忘记先将百炼妖丹交给你拿去救治洛仙主了。': 'May mắn không nhục mệnh! Thưa tổ sư, lần trước vội vã đi phong ấn Địa Hỏa Long Xà Thú nên quên mất chưa giao Bách Luyện Yêu Đan cho ngài mang đi cứu chữa Lạc tiên chủ.',
        '依我看来，不若我秘密前往月华林协防，而少侠则携带百炼妖丹前往潮音湖联系。': 'Theo ý ta, chi bằng ta bí mật tới Nguyệt Hoa Lâm cùng phòng thủ, còn thiếu hiệp mang theo Bách Luyện Yêu Đan tới Triều Âm Hồ liên lạc.',
        '道友有礼，在下是仙盟联军的一员，听闻洛仙主重伤不愈，特奉孙俱行前辈之命前来救治。': 'Đạo hữu thứ lễ! Tại hạ là một thành viên của liên quân Tiên Minh, nghe tin Lạc tiên chủ trọng thương chưa khỏi, đặc biệt vâng mệnh Tôn Cụ Hành tiền bối tới đây cứu chữa.',
        '不知者无罪，待会儿还要劳烦道友配合我一同调动潮汐之力，将百炼妖丹的力量分解注入洛仙主体内。': 'Người không biết không có tội. Lát nữa còn phải phiền đạo hữu phối hợp cùng ta điều động triều tịch chi lực, đem sức mạnh của Bách Luyện Yêu Đan phân giải truyền vào thể nội Lạc tiên chủ.',
        '终于搞定了，现在只要等仙主苏醒即可，道友，在下有一事相求，你们是否能够出手配合月华林…。': 'Cuối cùng cũng xong xuôi rồi, giờ chỉ cần đợi tiên chủ tỉnh lại là được. Đạo hữu, tại hạ có một việc muốn thỉnh cầu, chẳng hay chư vị có thể ra tay phối hợp cùng Nguyệt Hoa Lâm...',
        '诶，道友您听我说啊！！！唉，这真是不可理喻啊，说翻脸就翻脸，看来只能去望月岛看看那边情况如何了。': 'Kìa, đạo hữu nghe ta nói đã! Than ôi, đúng là không thể nói lý lẽ mà, trở mặt nhanh như trở bàn tay! Xem ra chỉ đành tới Vọng Nguyệt Đảo xem tình hình bên đó ra sao vậy.',
        '妖狐王，你已深受重伤，还不束手就擒，再这样强撑着使用法力，只会经脉絮乱而死。': 'Yêu Hồ Vương, ngươi đã trúng trọng thương, còn không mau thúc thủ chịu trói! Cứ gượng ép vận chuyển pháp lực thế này chỉ khiến kinh mạch hỗn loạn mà chết thôi!',
        '仙主恕罪，妖狐王宁死不屈，毅然选择燃烧灵魂拼死一战，最后魂魄燃烧殆尽而死。': 'Xin tiên chủ thứ tội, Yêu Hồ Vương thà chết không chịu khuất phục, dứt khoát chọn cách thiêu đốt linh hồn quyết tử chiến đến cùng, cuối cùng hồn phách cháy sạch mà mất mạng.',
        '晚辈此次前来是受孙祖师命令，将洛神冰心玉带给仙主，好加快仙主恢复速度。': 'Vãn bối lần này tới đây là nhận mệnh lệnh của Tôn tổ sư, đem Lạc Thần Băng Tâm Ngọc dâng lên tiên chủ, để trợ giúp tiên chủ mau chóng hồi phục.',
        '我已研究出治疗苍师兄的药方，但需要前往惊鸿岭、烈焰谷和望月岛收集药材。': 'Ta đã nghiên cứu ra phương thuốc chữa trị cho Thương sư huynh rồi, nhưng cần phải tới Kinh Hồng Lĩnh, Liệt Diễm Cốc và Vọng Nguyệt Đảo để thu thập linh dược.',
        '这地火凶兽上次被我猎杀那么多只后还不长记性，竟敢继续朝我吼叫，有骨气，我这次再跟你们借点血，嘿嘿！': 'Lũ hung thú địa hỏa này lần trước bị ta săn giết nhiều như vậy mà vẫn chưa biết sợ, còn dám gầm thét thị uy với ta! Có khí phách đấy, lần này ta lại mượn thêm ít máu của các ngươi nữa nhé, hắc hắc!',
        '辛苦你了，我这就准备开炉炼药，你有什么需要的就去找斋航，她会处理好的。': 'Vất vả cho ngươi rồi, ta lập tức chuẩn bị khai lò luyện đan. Ngươi có nhu cầu gì cứ tới tìm Trai Hàng, nàng ấy sẽ lo liệu chu toàn.',
        '哈哈，我就是属猴子的，让我安静下来真是浑身难受，不知道友可有什么事情我帮得上的？': 'Ha ha, tính ta như khỉ vậy, cứ bảo ngồi yên một chỗ là ngứa ngáy khắp người! Chẳng hay đạo hữu có việc gì ta có thể giúp một tay không?',
        '已查探清楚了，是星辰石现世，导致凶兽潜意识中被起吸引，自发聚集起来，并不是魔族搞鬼。': 'Đã điều tra rõ ràng rồi! Là do Tinh Thần Thạch xuất thế khiến lũ hung thú trong vô thức bị thu hút, tự phát kéo nhau tới tụ tập, chứ không phải Ma tộc giở trò.',
        '哈哈，我不知道我是不是天选之人，我只知道有了星辰石我们打败魔族的把握就更多一分。': 'Ha ha, ta chẳng biết mình có phải Thiên Tuyển Chi Nhân hay không, chỉ biết có thêm Tinh Thần Thạch thì cơ hội đánh bại Ma tộc của chúng ta lại tăng thêm một phần!',
        '好啦好啦，知道你念念不忘打败魔族，我师傅已经炼药出关了，你要不要现在去见她？': 'Được rồi được rồi, biết là ngươi lúc nào cũng canh cánh chuyện tiêu diệt Ma tộc! Sư phụ ta đã luyện đan xong xuất quan rồi, ngươi có muốn vào bái kiến người ngay không?',
        '苍祖师现已服下丹药，按照孙祖师的说法，此时就要进入苍祖师识海消灭鬼王怨魂了，有点紧张啊。': 'Thương tổ sư hiện đã dùng đan dược, theo lời Tôn tổ sư dặn thì lúc này phải tiến vào thức hải của tổ sư để tiêu diệt oán hồn Quỷ Vương. Có chút căng thẳng đấy!',
        '哈哈，不骄不躁，很好，奖励还是要给的，然后还要麻烦少侠回去回复孙师弟，就说我已苏醒，让他不需担心。': 'Ha ha, không kiêu không nóng nảy, rất tốt! Phần thưởng thì vẫn phải ban phát. Sau đó còn phải phiền thiếu hiệp quay về báo lại với Tôn sư đệ, bảo rằng ta đã tỉnh lại, bảo đệ ấy không cần lo lắng.',
        '在我这就不需要那么拘束啦，说起来你也算是我的救命恩人呢，你是无事不登三宝殿，这次来所为何事？': 'Ở chỗ ta thì không cần gò bó câu nệ thế đâu! Nói cho cùng ngươi cũng là ân nhân cứu mạng của ta mà. Ngươi đúng là vô sự bất đăng tam bảo điện, lần này tới đây là có việc gì thế?',
        '礼不可废，晚辈这次过来奉孙祖师之命，前来提醒监兵神将一个月后鬼门开，要提防魔族挟恶鬼攻打玉虚山。': 'Lễ tiết không thể phế bỏ. Vãn bối lần này vâng mệnh Tôn tổ sư tới nhắc nhở Giám Binh thần tướng rằng một tháng sau Quỷ Môn quan khai mở, phải đề phòng Ma tộc xua đuổi ác quỷ tấn công Ngọc Hư Sơn.',
        '正是，祖师让我前往落雪冰原逛一逛，我想问下神将有什么事情是我顺便可以帮忙的？': 'Chính xác ạ! Tổ sư bảo vãn bối tới Lạc Tuyết Băng Nguyên dạo một chuyến, vãn bối muốn hỏi thần tướng có việc gì cần tiện đường giúp đỡ không?',
        '这落雪冰原阴风阵阵的，冷死人了，我来了好几天才发现你这么一只凶兽，算你倒霉，就拿你开刀取血吧。': 'Lạc Tuyết Băng Nguyên này âm phong rít từng cơn, rét thấu xương tủy! Ta tới mấy ngày trời mới bắt gặp một con hung thú như ngươi, coi như ngươi xui xẻo, lấy ngươi khai đao lấy máu trước vậy!',
        '我知道，我就过去看看感受下，不会冒险尝试心入冰镜的，放心，我是很怕死的人。': 'Ta biết rồi, ta chỉ qua đó xem xét cảm nhận một chút thôi, quyết không mạo hiểm thử Tâm Nhập Băng Kính đâu. Cứ yên tâm, ta là người tiếc mạng lắm!',
        '这里果然时冷时热，两种不同的气息交替，这威力倍增啊，我感觉我也就能在这里待个半天，再多就扛不住了。': 'Nơi này quả nhiên lúc lạnh lúc nóng, hai luồng khí tức luân phiên đan xen khiến uy lực tăng vọt! Ta cảm giác mình cùng lắm chỉ trụ nổi ở đây nửa ngày, lâu hơn nữa là không chịu thấu.',
        '这就是雪鬼吧，好透明，如果不是有声音传出来，这根本就难以发现啊，在这冰镜里真是天生的刺客啊。': 'Đây chắc là Tuyết Quỷ rồi, thân hình trong suốt thế kia! Nếu không có tiếng động phát ra thì khó lòng mà phát hiện nổi, trong cảnh Băng Kính này quả thực là thích khách trời sinh!',
        '咦，这冰面下面怎么有个冰蝉痕迹，刚刚都没有的啊？难道真的撞大运了？我挖出来看下。': 'Ủa, dưới mặt băng sao lại có hình bóng hàn thiềm thế này, vừa rồi rõ ràng không có mà? Chẳng lẽ ta gặp may lớn thật rồi sao? Ta đào lên xem thử nào!',
        '笛身清灵，驻有寒蝉，果然是百叶祖师的寒蝉玉笛，我这运气真的太好了吧，我得拿回去给苍祖师看下是不是。': 'Thân sáo thanh linh, hàn thiềm ngự trị, quả nhiên là Hàn Thiềm Ngọc Địch của Bách Diệp tổ sư! Vận may của ta tốt đến mức này sao? Ta phải mang về cho Thương tổ sư giám định xem có đúng không.',
        '祖师，我在冰镜中发现了这个东西，看外形好像就是寒蝉玉笛，您老看下是不是。': 'Bẩm tổ sư, vãn bối tìm thấy vật này trong Băng Kính, nhìn hình dáng có vẻ chính là Hàn Thiềm Ngọc Địch, xin ngài xem giúp có phải không ạ.',
        '我这几天已将寒蝉玉笛重新开光，祛除了上面的阴气，你把它带去月华林交给百叶师弟，希望他能开解心魔。': 'Mấy ngày nay ta đã khai quang lại Hàn Thiềm Ngọc Địch, trừ bỏ âm khí bám trên đó. Ngươi hãy mang nó tới Nguyệt Hoa Lâm giao cho Bách Diệp sư đệ, mong rằng đệ ấy có thể tháo gỡ tâm ma.',
        '只要祖师你能醒悟，这些都不算什么，那祖师你现在要不要去无瑕城，孙俱行前辈他们都很担心你啊！': 'Chỉ cần tổ sư tỉnh ngộ thì những thứ này chẳng đáng là bao! Vậy giờ người có muốn tới Vô Hà Thành không, Tôn Cụ Hành tiền bối và mọi người đều đang rất lo cho người đấy!',
        '百叶飘踪祖师：制作这化阴陶土笛需要一段时间，你帮我去潮音湖取一些月华结晶来。': 'Chế tác Hóa Âm Đào Thổ Địch cần một khoảng thời gian, ngươi hãy giúp ta tới Triều Âm Hồ lấy một ít Nguyệt Hoa Kết Tinh về đây.',
        '稀客啊，道友现在可是我仙盟年轻一辈的名人啊，怎么今日有空来我潮音湖，莫不是来巡视的。': 'Khách quý, khách quý! Đạo hữu nay là nhân vật lẫy lừng trong thế hệ trẻ Tiên Minh chúng ta, sao hôm nay lại rảnh rỗi ghé thăm Triều Âm Hồ thế này, chẳng lẽ là tới thị sát sao?',
        '嘻嘻，调侃一下你就惶恐了，还真是脸皮薄啊，说吧，这次来是有什么事情啊！': 'Hi hi, trêu chọc một chút mà ngươi đã sợ hãi rồi, da mặt mỏng thật đấy! Nói đi nào, lần này tới đây có việc gì vậy?',
        '这次是奉百叶飘踪祖师之命，来潮音湖借取一些月华结晶，祖师想炼制化阴陶土笛来净化鬼族阴怨之气。': 'Lần này vãn bối vâng mệnh Bách Diệp Phiêu Tung tổ sư tới Triều Âm Hồ mượn một ít Nguyệt Hoa Kết Tinh. Tổ sư muốn luyện chế Hóa Âm Đào Thổ Địch để thanh tẩy âm oán chi khí của Quỷ tộc.',
        '我乃仙盟弟子，奉百叶飘踪祖师之命，为前辈带来化阴陶土笛，用于驱散鬼族之地的阴怨之气。': 'Vãn bối là đệ tử Tiên Minh, vâng mệnh Bách Diệp Phiêu Tung tổ sư mang Hóa Âm Đào Thổ Địch tới dâng lên tiền bối, dùng để xua tan âm oán chi khí tại Quỷ tộc chi địa.',
        '我们鬼族最不喜欠人情，特别是欠你们人类的人情！我想，他也不单单只为了救我们罢？说吧，你想要什么？': 'Quỷ tộc chúng ta ghét nhất là nợ ân tình, nhất là ân tình của loài người các ngươi! Ta nghĩ, hắn cũng chẳng đơn thuần chỉ vì cứu chúng ta đâu nhỉ? Nói đi, ngươi muốn cái gì?',
        '我可以说服极阴鬼地的大部分鬼族，不再参与魔道对仙盟人族的战斗。其他的，也请恕我无能为力。': 'Ta có thể thuyết phục phần lớn Quỷ tộc tại Cực Âm Quỷ Địa không tham gia vào cuộc chiến của Ma đạo chống lại Nhân tộc Tiên Minh. Còn những việc khác, thứ lỗi cho ta lực bất tòng tâm.',
        '我都压制实力了，放心，我只是看下你够不够实力承受空间之力而已，不是要你完全超越我。': 'Ta đã tự áp chế thực lực rồi, yên tâm đi! Ta chỉ muốn xem ngươi có đủ sức chịu đựng không gian chi lực hay không thôi, chứ không bắt ngươi phải hoàn toàn vượt qua ta.',
        '很好，你立了大功啊，事不宜迟，我现在就将其打入凌云界中稳固其结构，你前去玉虚山看苍师兄恢复的如何。': 'Rất tốt, ngươi lập được đại công rồi! Chuyện không nên chậm trễ, ta lập tức truyền nó vào Lăng Vân Giới để củng cố kết cấu. Ngươi hãy tới Ngọc Hư Sơn xem Thương sư huynh bình phục ra sao rồi.',
        '我这几天心绪不定，总感觉有大事要发生，你前去找你孙祖师，他精通周易，让他卜上一卦。': 'Mấy ngày nay ta tâm thần bất định, luôn linh cảm sắp có đại sự xảy ra. Ngươi mau tới tìm Tôn tổ sư của ngươi, đệ ấy tinh thông Chu Dịch, bảo đệ ấy bói một quẻ xem sao.',
        '苍祖师心绪不宁，请孙祖师卜卦，卦象显示大凶，并且孙祖师担心是由望月岛这边发起，特意让我来通知一番。': 'Thương tổ sư tâm thần bất an, thỉnh Tôn tổ sư gieo quẻ thấy quẻ tượng đại hung. Tôn tổ sư lo ngại kiếp nạn xuất phát từ phía Vọng Nguyệt Đảo nên đặc biệt phái vãn bối tới báo tin.',
        '咦，魔族人呢？魔力潮汐也消失了，倒是这湖水下依稀能看到法阵痕迹，不行，我得回去禀告百叶祖师。': 'Ủa, người của Ma tộc đâu rồi? Ma lực triều tịch cũng biến mất rồi! Song dưới đáy hồ vẫn lờ mờ nhìn thấy dấu vết trận pháp. Không được, ta phải về bẩm báo với Bách Diệp tổ sư ngay!',
        '祖师，魔族在望月岛设置了法阵收集魔力，并且向无尘洞进发，准备攻打无尘洞了。': 'Bẩm tổ sư, Ma tộc đã bố trí đại trận tại Vọng Nguyệt Đảo để thu thập ma lực, đồng thời đang rầm rộ tiến về phía Vô Trần Động, chuẩn bị tấn công Vô Trần Động rồi!',
        '搞定，全部封印完毕！咦，怎么有爆炸声音？祖师诱骗魔族进攻了？我得去帮忙！': 'Xong xuôi, toàn bộ đã được phong ấn hoàn tất! Ơ, sao lại có tiếng bạo nổ? Tổ sư đã dụ Ma tộc tràn vào rồi sao? Ta phải mau qua hỗ trợ mới được!',
        '那我就把你封印在此，让你时刻在我眼前受到镇压，让你永世无法脱身！天道无情，五元归一，封！': 'Vậy thì ta sẽ phong ấn ngươi tại đây, để ngươi vĩnh viễn chịu sự trấn áp trước mắt ta, muôn đời muôn kiếp không thể thoát thân! Thiên đạo vô tình, Ngũ Nguyên Quy Nhất, phong!',
        '哎，那日陵回说留有后手，而魔道势力就此沉寂，他们似乎在计划什么，这个情况令我们十分不安。': 'Than ôi, hôm đó Lăng Hồi nói còn có hậu thủ, mà thế lực Ma đạo từ đó im hơi lặng tiếng. Bọn chúng dường như đang âm mưu một kế hoạch lớn, tình hình này khiến chúng ta hết sức bất an.',
        '我们怕魔族再次席卷而来，所以坐镇于此。而打探消息的部分，我们则想要你来完成！': 'Chúng ta e sợ Ma tộc sẽ một lần nữa cuốn tới nên phải tọa trấn tại đây. Còn việc thám thính tin tức tình báo thì chúng ta muốn giao lại cho ngươi hoàn thành!',
        '哎，此三处都已参合进来，落雪冰原又能好到哪里去？看来，魔族确实在发起异变了。': 'Than ôi, cả ba nơi đều đã bị cuốn vào, Lạc Tuyết Băng Nguyên làm sao yên ổn được chứ? Xem ra Ma tộc quả thực đang khơi mào biến loạn lớn rồi.',
        '我发现四地的魔族力量都在收缩，而在落雪冰原的冰镜下我发现了一个类似法阵的痕迹。': 'Ta phát hiện thế lực Ma tộc ở cả bốn phương đều đang thu hẹp lại, mà dưới Băng Kính tại Lạc Tuyết Băng Nguyên ta lại tìm thấy dấu vết của một đại trận tương tự.',
        '不好，这是虚空祭坛，通过献祭来召唤虚空魔神，陵回这是想召回当年被凌霄祖师放逐到虚空的魔神魁首！': 'Không xong rồi! Đây chính là Hư Không Tế Đàn, dùng huyết tế để triệu hoán Hư Không Ma Thần! Lăng Hồi muốn gọi Ma Thần Khôi Thủ năm xưa từng bị Lăng Tiêu tổ sư lưu đày vào hư không trở về!',
        '好狠！这就是他所谓的留下的计谋？居然能够将所有长老们都卷入复活祭祀成为祭品…。': 'Thật là độc ác! Đây chính là mưu kế hậu thủ mà hắn để lại sao? Lại có thể đem toàn bộ các trưởng lão Ma đạo hiến tế làm vật tế phẩm để phục sinh...',
        '你前往玉虚山找苍师兄，看看他那边藏书有没有记载当年凌霄祖师是怎么将魔神放逐的。': 'Ngươi hãy tới Ngọc Hư Sơn tìm Thương sư huynh, xem trong tàng kinh các bên đó có ghi chép năm xưa Lăng Tiêu tổ sư đã lưu đày Ma Thần như thế nào không.',
        '没想到你居然已经连过四次试炼。虽然只剩最后一个无尘化身了，但也万万不可掉以轻心！': 'Không ngờ ngươi đã vượt qua liên tiếp bốn lần thí luyện! Dẫu chỉ còn lại cửa ải sau cùng là Vô Trần hóa thân, nhưng vạn vạn lần không được lơ là khinh địch!',
        '月华化身也这么轻易打败了，看来你的实力确实不容小觑。不知潮音化身你是否也能战胜？': 'Nguyệt Hoa hóa thân cũng bị đánh bại dễ dàng như thế, xem ra thực lực của ngươi quả nhiên không thể coi thường! Chẳng hay Triều Âm hóa thân ngươi có thể chiến thắng nổi không?',
        '少侠，你的修为如此惊人，居然这么快就打败了玉虚化身。接下来是月华化身，但愿你也能够这么顺利。': 'Thiếu hiệp, tu vi của ngươi thật đáng kinh ngạc, nhanh như vậy đã đánh bại Ngọc Hư hóa thân rồi! Tiếp theo là Nguyệt Hoa hóa thân, mong rằng ngươi cũng sẽ thuận lợi như thế.',
        '我居然败给了区区一个仙盟弟子……但是别高兴得太早，后面还有月华化身在等着你！': 'Ta vậy mà lại bại dưới tay một tên tiểu tử Tiên Minh... Nhưng chớ vội mừng sớm, phía sau còn có Nguyệt Hoa hóa thân đang chờ đợi ngươi đấy!',
        '恭喜少侠通过了所有试炼，小小年纪竟有如此高深的修为，实属仙盟之幸，你可以找天一居士离开这里了。': 'Chúc mừng thiếu hiệp đã vượt qua toàn bộ thí luyện! Tuổi còn trẻ mà đã có tu vi thâm hậu đến bực này, quả thật là phúc trạch của Tiên Minh! Ngươi có thể tới tìm Thiên Nhất Cư Sĩ để rời khỏi đây rồi.',
        '火云这么暴烈的家伙都被你制服了，真是深藏不露啊！相信你也能够击败无尘化身。': 'Một kẻ cuồng bạo như Hỏa Vân cũng bị ngươi thu phục, quả đúng là ngọa hổ tàng long! Ta tin rằng ngươi cũng có thể đánh bại Vô Trần hóa thân.',
        '居然潮音都无法打败你，果然实力过人，不过凭你的实力能否继续打败火云化身呢？': 'Đến cả Triều Âm cũng không đánh bại nổi ngươi, quả nhiên thực lực hơn người! Thế nhưng với thực lực của ngươi liệu có thể tiếp tục hạ gục Hỏa Vân hóa thân không?',
        '少侠，你的修为如此惊人，居然这么快就打败了月华化身。接下来是潮音化身，但愿你也能够这么顺利。': 'Thiếu hiệp, tu vi của ngươi thật phi phàm, nhanh như vậy đã đánh bại Nguyệt Hoa hóa thân! Kế tiếp là Triều Âm hóa thân, chúc ngươi tiếp tục thuận buồm xuôi gió.',
        '好吧，你确实是万中无一的修仙奇才。哼，我可不想和打败我的人多待，你快去找天一居士离开我的视线吧！': 'Được rồi, ngươi quả thật là kỳ tài tu tiên vạn người có một! Hừ, ta chẳng muốn ở chung với kẻ đã đánh bại ta đâu, mau đi tìm Thiên Nhất Cư Sĩ biến khỏi mắt ta đi!',
        '什么？连火云化身也被你这个小辈打败了吗？看来人真的不可貌相，不知你是否也能战胜最后的无尘化身呢？': 'Cái gì? Ngay cả Hỏa Vân hóa thân cũng bại dưới tay một vãn bối như ngươi sao? Xem ra đúng là người không thể nhìn bề ngoài! Chẳng hay ngươi có thể chiến thắng ải cuối Vô Trần hóa thân không?',
        '少侠，你的修为如此惊人，居然这么快就打败了潮音化身。接下来是火云化身，但愿你也能够这么顺利。': 'Thiếu hiệp, tu vi của ngươi thật thâm sâu, nhanh chóng hạ gục Triều Âm hóa thân rồi! Cửa ải kế tiếp là Hỏa Vân hóa thân, mong ngươi sẽ tiếp tục thuận lợi.',
        '这么难的试炼你居然通过的如此顺利，看来你以后会成为仙盟数一数二的高手。快去找天一居士离开这里吧！': 'Thí luyện gian nan đến thế mà ngươi lại vượt qua suôn sẻ như vậy, xem ra sau này ngươi ắt sẽ thành cao thủ đệ nhất đệ nhị của Tiên Minh! Mau tới tìm Thiên Nhất Cư Sĩ rời khỏi nơi này đi!',
        '少侠，你的修为如此惊人，居然这么快就打败了火云化身。最后的试炼是无尘化身，成败在此一举！': 'Thiếu hiệp, tu vi của ngươi thật kinh người, nhanh như chớp đã đánh bại Hỏa Vân hóa thân! Thí luyện cuối cùng chính là Vô Trần hóa thân, thành bại định đoạt tại đây!',
        '好小子，你确实很厉害，不枉仙盟努力栽培你。既然你已经通过了所有的试炼，就去找天一居士退出凝光台吧。': 'Tiểu tử khá lắm! Ngươi thực sự rất cừ, không uổng công Tiên Minh dốc lòng bồi dưỡng. Đã vượt qua toàn bộ thí luyện thì hãy tới tìm Thiên Nhất Cư Sĩ để rời khỏi Ngưng Quang Đài đi.',
        '你今天已完成2次迷情境副本，本次通关无法获得奖励,是否前往寻找腾蛇化身退出副本': 'Hôm nay bạn đã hoàn thành 2 lần phó bản Mê Tình Cảnh, lần thông quan này không nhận được phần thưởng, có muốn tìm Đằng Xà Hóa Thân để rời phó bản không?',
        '击败星兵残影·金，五行金属性会减少1点，同时五行木属性会加1点，是否确定发动攻击？': 'Đánh bại Tinh Binh Tàn Ảnh - Kim: thuộc tính Kim giảm 1 điểm, đồng thời thuộc tính Mộc tăng 1 điểm. Xác nhận tấn công?',
        '击败星兵残影·木，五行木属性会减少1点，同时五行土属性会加1点，是否确定发动攻击？': 'Đánh bại Tinh Binh Tàn Ảnh - Mộc: thuộc tính Mộc giảm 1 điểm, đồng thời thuộc tính Thổ tăng 1 điểm. Xác nhận tấn công?',
        '击败星兵残影·水，五行水属性会减少1点，同时五行火属性会加1点，是否确定发动攻击？': 'Đánh bại Tinh Binh Tàn Ảnh - Thủy: thuộc tính Thủy giảm 1 điểm, đồng thời thuộc tính Hỏa tăng 1 điểm. Xác nhận tấn công?',
        '击败星兵残影·火，五行火属性会减少1点，同时五行金属性会加1点，是否确定发动攻击？': 'Đánh bại Tinh Binh Tàn Ảnh - Hỏa: thuộc tính Hỏa giảm 1 điểm, đồng thời thuộc tính Kim tăng 1 điểm. Xác nhận tấn công?',
        '击败星兵残影·土，五行土属性会减少1点，同时五行水属性会加1点，是否确定发动攻击？': 'Đánh bại Tinh Binh Tàn Ảnh - Thổ: thuộc tính Thổ giảm 1 điểm, đồng thời thuộc tính Thủy tăng 1 điểm. Xác nhận tấn công?',
        '求求你们，快点，快点击杀魔将血魂，我，我已经，维持不了太长时间了，我，我不想还没看到她，就消失了。': 'Cầu xin các ngươi... mau lên, mau tiêu diệt Ma tướng Huyết Hồn! Ta... ta sắp không duy trì nổi nữa rồi... Ta không muốn chưa được nhìn thấy nàng mà đã phải tan biến...!',
        '少侠果然实力不凡，这么快就通过了八门仙阵考验，你现在可以回无瑕城休息了。': 'Thiếu hiệp quả nhiên thực lực bất phàm, nhanh như vậy đã vượt qua khảo nghiệm Bát Môn Tiên Trận! Giờ ngươi có thể trở về Vô Hà Thành nghỉ ngơi rồi.',
        '八门仙阵已经开启，快去通关吧！记住，只有完成7个关卡使者的挑战，才可以挑战最终的四象圣兽。': 'Bát Môn Tiên Trận đã mở, mau đi thông quan thôi! Hãy nhớ kỹ: chỉ khi hoàn thành khiêu chiến 7 vị quan tạp sứ giả mới có thể khiêu chiến Tứ Tượng Thánh Thú sau cùng.',
        '八门仙阵还没开启，你就想来破解阵眼？别那么心急，先去孙俱行祖师开启八门仙阵之后再过来吧。': 'Bát Môn Tiên Trận còn chưa mở mà ngươi đã muốn tới phá giải trận nhãn sao? Đừng nóng vội thế, hãy tới xin Tôn Cụ Hành tổ sư khai mở Bát Môn Tiên Trận rồi hẵng qua đây.',
        '休门居北方坎宫，属水，坎水得乾金之生。我这休门可不是那么好破解的，你确定要破解阵眼？': 'Hưu Môn ngự tại Khảm Cung phương bắc, thuộc Thủy, Khảm Thủy nhờ Càn Kim tương sinh. Cửa Hưu Môn này của ta không dễ phá giải đâu, ngươi chắc chắn muốn phá trận nhãn chứ?',
        '我这惊门居西方兑位，属金，寒气肃杀。看到这一片惊恐萧瑟之象了吧？这么可怕的阵眼，你确定要破解吗？': 'Kinh Môn của ta ngự tại Đoài Vị phương tây, thuộc Kim, sát khí lạnh lẽo! Thấy cảnh tượng kinh hoàng xơ xác này rồi chứ? Trận nhãn đáng sợ thế này, ngươi chắc chắn muốn phá giải sao?',
        '死门居中西南坤宫，属土，旺于秋季死于春。我这死门可不是那么好破解的，你确定要破解阵眼？': 'Tử Môn ngự tại Khôn Cung phương tây nam, thuộc Thổ, vượng vào mùa thu, suy tàn vào mùa xuân. Tử Môn của ta hiểm địa muôn trùng, ngươi chắc chắn muốn phá trận nhãn chứ?',
        '景门居南方离宫，属火，旺于夏。我这景门可不是那么好破解的，你确定要破解阵眼？': 'Cảnh Môn ngự tại Ly Cung phương nam, thuộc Hỏa, vượng vào mùa hạ. Cảnh Môn này của ta khói lửa ngút trời, chẳng dễ phá chút nào, ngươi chắc chắn muốn phá trận nhãn chứ?',
        '少侠修为匪浅，短短一天之内就通过了两次八门仙阵，不过这次可没有奖励,快去找孙俱行祖师离开这里吧。': 'Thiếu hiệp tu vi thâm hậu, trong vỏn vẹn một ngày đã vượt qua Bát Môn Tiên Trận tới hai lần! Tuy nhiên lần này không có thưởng thêm đâu, mau tới tìm Tôn Cụ Hành tổ sư rời khỏi đây đi.',
        '伤门居东方震宫，五行属木，震卦主动，动则易伤。我这伤门可不是那么好破解的，你确定要破解阵眼？': 'Thương Môn ngự tại Chấn Cung phương đông, ngũ hành thuộc Mộc, quẻ Chấn chủ về động, động ắt dễ thương tổn. Thương Môn này của ta hung hiểm vô cùng, ngươi chắc chắn muốn phá trận nhãn chứ?',
        '生门属土，居东北方艮宫，万物复苏，阳气回转。我这生门可不是那么好破解的，你确定要破解阵眼？': 'Sinh Môn thuộc Thổ, ngự tại Cấn Cung phương đông bắc, vạn vật hồi sinh, dương khí tuần hoàn. Sinh Môn này của ta huyền cơ ảo diệu, ngươi chắc chắn muốn phá trận nhãn chứ?',
        '桃花盛开桃花源，兄弟结义情照天。如果你有肝胆相照的朋友，就来为你们的情谊做个见证吧！': 'Hoa đào nở rộ Đào Hoa Nguyên, huynh đệ kết nghĩa tình ngút trời! Nếu ngươi có bằng hữu can đảm tương chiếu, hãy tới đây chứng giám cho tình nghĩa kim thạch!'
    }
    dict_map.update(story_dialogues_part4)
    # 11.4. Bổ sung 87 lời thoại ngắn-trung bình (Part 5A) chuẩn Tiên Hiệp Hán-Việt
    story_dialogues_part5a = {
        '竟然如此，我们定要追查下去，把这些魔族爪牙消灭干净。': 'Đã như vậy, chúng ta nhất định phải truy tra tới cùng, tiêu diệt sạch sẽ đám nanh vuốt Ma tộc này!',
        '你身体还没恢复，实力也还不够，还是先调养好身体再来找我吧。': 'Thân thể ngươi chưa hồi phục, thực lực cũng chưa đủ, hãy cứ dưỡng thương cho tốt rồi hẵng quay lại tìm ta.',
        '没想到其他几位前辈的情况竟如此危险，晚辈立刻就去月华林寻找妖族。': 'Không ngờ tình cảnh của các vị tiền bối khác lại nguy nan đến thế, vãn bối lập tức tới Nguyệt Hoa Lâm tìm Yêu tộc.',
        '看来需要回去问下普风智者如何才能让潮音湖弟子给我进去。': 'Xem ra cần quay về hỏi Phổ Phong trí giả xem làm cách nào đệ tử Triều Âm Hồ mới cho ta tiến vào.',
        '我会想办法获得孟章神将的指令的，多谢阁下的指点。': 'Ta sẽ nghĩ cách xin chỉ lệnh của Mạnh Chương thần tướng, đa tạ các hạ đã chỉ điểm.',
        '孟章前辈，晚辈斗胆请求前辈赐予一枚令牌，希望前辈能够答应。': 'Mạnh Chương tiền bối, vãn bối to gan khẩn cầu tiền bối ban cho một tấm lệnh bài, mong tiền bối ưng thuận.',
        '既然如此，那你就去望月岛看看吧，注意自身安全。': 'Đã vậy thì ngươi hãy tới Vọng Nguyệt Đảo xem thử, nhớ chú ý an toàn cho bản thân.',
        '这是自然，毕竟月华林林主对我们向来有恩，我们岂能辜负于他！': 'Đó là lẽ đương nhiên, dù sao Nguyệt Hoa Lâm chủ trước nay luôn có ân với chúng ta, chúng ta há có thể phụ lòng người!',
        '哎呀，不过是不小心打了个喷嚏，居然被发现了，只好硬着头皮上了。': 'Ai da, chẳng qua chỉ lỡ hắt xì một cái mà đã bị phát hiện rồi, đành phải kiên cường xông lên thôi!',
        '咦，这是什么？一封信！我看看都写了什么？': 'Ủa, đây là thứ gì? Một phong thư! Để ta xem viết những gì nào.',
        '果然是长老的信物，那我即可回去保护长老，我先走一步了。': 'Quả nhiên là tín vật của trưởng lão, vậy ta phải về bảo vệ trưởng lão ngay, ta xin đi trước một bước!',
        '无需客气，这本就是我应该做的事情，那这事要怎么处理？': 'Không cần khách khí, đây vốn là bổn phận của ta. Vậy việc này phải xử lý thế nào?',
        '应该就是这里了，接下来就是启动秘法了，嘛咪波罗轰，丹来！': 'Chắc hẳn là nơi này rồi, kế tiếp là khởi động bí pháp: Ma Ha Bát Nhã, Đan Lai!',
        '情况竟然如此凶险，晚辈立马动身前去火云山。': 'Tình thế lại hung hiểm đến bực này, vãn bối lập tức lên đường tới Hỏa Vân Sơn.',
        '参见陵光前辈，我此次前来，是想寻找地烈火焰，以便炼丹给洛仙主服用。': 'Bái kiến Lăng Quang tiền bối, vãn bối lần này tới đây là muốn tìm Địa Liệt Hỏa Diễm để luyện đan dâng Lạc tiên chủ.',
        '左右无事，不如道友前往惊鸿岭帮忙猎魔小队扫荡凶兽？': 'Nhàn rỗi không việc gì, chi bằng đạo hữu tới Kinh Hồng Lĩnh giúp tiểu đội liệp ma quét sạch hung thú?',
        '敢问道友可是陵光前辈派来协助我们扫荡魔兽的？': 'Dám hỏi đạo hữu có phải do Lăng Quang tiền bối phái tới hiệp trợ chúng tôi quét sạch ma thú không?',
        '这么快就采集到药材了，真不愧是回天营出来的。': 'Nhanh như vậy đã hái đủ dược liệu rồi, quả không hổ danh xuất thân từ Hồi Thiên Doanh!',
        '好，算上我一个，我这就出去击杀这些飞禽。': 'Được, tính thêm phần ta! Ta lập tức ra ngoài chém giết lũ phi cầm này.',
        '终于到了九头金鹏王的巢穴了，这一路斩杀凶兽真是累死我了。': 'Cuối cùng cũng tới sào huyệt của Cửu Đầu Kim Bằng Vương rồi, một đường chém giết hung thú thật mệt bở hơi tai!',
        '看来这妖狼王盯上我了，我先把它和它的部下们引走，好逐个击破。': 'Xem ra tên Yêu Lang Vương này nhắm trúng ta rồi, ta trước tiên dụ hắn và thuộc hạ đi để chia nhỏ tiêu diệt!',
        '无耻小贼，如果让我追上，定要将你千刀万剐！咦，人呢？': 'Tên tiểu tặc vô sỉ, nếu để ta đuổi kịp ắt băm vằn ngươi ra vạn mảnh! Ủa, người đâu rồi?',
        '是你小爷我，还不快快跪下叫爷爷，不对，我可没你这种孙子！': 'Là tiểu gia ta đây, còn không mau quỳ xuống gọi ông nội! À mà thôi, ta làm gì có thứ cháu như ngươi!',
        '还好还好，总算比九头金鹏王快一步赶到这里，我现在就贴上星辰石。': 'May quá may quá, rốt cuộc cũng tới trước Cửu Đầu Kim Bằng Vương một bước! Giờ ta gắn Tinh Thần Thạch lên.',
        '你这小子三番两次坏我好事，我这次一定要杀了你！': 'Tiểu tử ngươi dăm lần bảy lượt phá hỏng chuyện tốt của ta, lần này ta nhất định phải lấy mạng ngươi!',
        '摩诃千仞祖师苏醒了！真是太好了，他在哪，我要去拜见他！': 'Ma Ha Thiên Nhận tổ sư đã tỉnh lại rồi! Tuyệt quá, ngài ấy ở đâu, ta phải tới bái kiến ngài ấy!',
        '听说你是来此处寻找地烈火焰，给洛仙主炼制丹药，以解其身上妖法的？': 'Nghe nói ngươi tới đây tìm kiếm Địa Liệt Hỏa Diễm để luyện đan giải trừ yêu pháp cho Lạc tiên chủ?',
        '不用客气，道友守护着我们南方山岭地区才是辛苦了。': 'Không cần khách khí, đạo hữu ngày đêm trấn giữ vùng sơn lĩnh phương nam mới thực là vất vả.',
        '这都是我们仙派的职责所在罢了。听陵光神将说，道友是想来找地烈火焰的？': 'Đó đều là chức trách của tiên phái chúng ta cả. Nghe Lăng Quang thần tướng nói đạo hữu muốn tìm Địa Liệt Hỏa Diễm?',
        '这地火凶兽果然凶残，我还是快点将其击杀收集血液吧。': 'Hung thú địa hỏa quả nhiên hung hãn, ta phải mau chóng trảm sát nó thu thập máu tươi thôi.',
        '那我就放心了，我还担心你遇到魔族长老，无法顺利收集到血液呢。': 'Vậy thì ta yên tâm rồi, ta cứ lo ngươi chạm trán trưởng lão Ma tộc thì không thu thập máu thuận lợi được.',
        '他们来做什么，难道我们来寻找地烈火焰炼制丹药的事情被他们知道了？': 'Bọn chúng tới làm gì thế, chẳng lẽ chuyện chúng ta tìm Địa Liệt Hỏa Diễm luyện đan đã bị lộ rồi sao?',
        '我不太放心，这样，我去烈焰谷深处探查一番，看看他们要做什么。': 'Ta không yên tâm lắm, thế này đi, ta sẽ vào sâu trong Liệt Diễm Cốc dò xét xem chúng toan tính điều gì.',
        '如今只能硬闯了，阻止他们复活地火龙蛇兽。': 'Hiện giờ chỉ còn cách xông thẳng vào ngăn cản bọn chúng hồi sinh Địa Hỏa Long Xà Thú!',
        '谁？原来是魔族小丑，果然只会偷袭，待我将你斩杀于此！': 'Ai? Hóa ra là lũ hề Ma tộc, quả nhiên chỉ biết đánh lén! Đợi ta chém chết ngươi tại đây!',
        '咦，竟然真的可行，这地火凶兽血液竟然完全不怕地烈火焰，果然神奇。': 'Ủa, vậy mà được thật! Máu hung thú địa hỏa hoàn toàn không sợ Địa Liệt Hỏa Diễm, quả là thần kỳ!',
        '道友你去哪了，我冲入烈焰谷深处后就与你失散了，不知你可遇到危险。': 'Đạo hữu đã đi đâu thế? Ta xông vào sâu trong cốc thì lạc mất đạo hữu, chẳng hay có gặp nguy hiểm gì không?',
        '看来你已成功封印地火龙蛇兽了，功德无量啊！': 'Xem ra ngươi đã phong ấn thành công Địa Hỏa Long Xà Thú rồi, thật là công đức vô lượng!',
        '我看你目前实力还不足够护送百炼妖丹去无瑕城，你还是再努力提升实力吧。': 'Ta thấy thực lực hiện tại của ngươi chưa đủ để hộ tống Bách Luyện Yêu Đan về Vô Hà Thành, hãy rèn luyện thêm đi.',
        '前辈，百炼妖丹既已到手，现在该当如何，是否即刻启程去救治洛仙主？': 'Tiền bối, Bách Luyện Yêu Đan đã cầm trong tay, giờ nên làm thế nào, có phải lập tức lên đường cứu Lạc tiên chủ?',
        '现在望月岛局势紧张，恐怕要先解决望月岛局势后才可以前去救治洛仙主。': 'Hiện giờ cục diện Vọng Nguyệt Đảo căng thẳng, e rằng phải giải quyết xong xuôi mới có thể đi cứu Lạc tiên chủ.',
        '他们怎可如此莽撞行事？前辈，这可如何是好？': 'Sao bọn họ có thể lỗ mãng làm bừa như thế chứ? Tiền bối, chuyện này phải làm sao bây giờ?',
        '我怎知你是否魔族奸细？你可有证据证明你的身份？': 'Làm sao ta biết ngươi có phải gian tế Ma tộc hay không? Ngươi có bằng chứng chứng minh thân phận không?',
        '证据没有…，但是我真的是来救治洛仙主的啊！': 'Bằng chứng thì không có... nhưng ta thực lòng tới để cứu chữa cho Lạc tiên chủ mà!',
        '呵呵，你当我们潮音湖的人都是傻子吗？你说来救人便是救人了？': 'Hơ hơ, ngươi coi người Triều Âm Hồ chúng ta là lũ ngốc sao? Ngươi bảo tới cứu người là cứu người chắc?',
        '废话少说，若要我信你，得先过了我这关！看招！': 'Bớt nói nhảm đi! Muốn ta tin ngươi thì phải qua được ải của ta đã! Đỡ chiêu!',
        '啊…，为什么就是不信我啊，又要打架，好累好累。': 'A... sao mãi không chịu tin ta thế nhỉ, lại phải đánh nhau, mệt chết đi được!',
        '事不宜迟，我们现在就去后堂为仙主疗伤吧！': 'Chuyện không nên chậm trễ, chúng ta lập tức tới hậu đường chữa thương cho tiên chủ đi!',
        '妖狐王你放弃吧，你作为妖狐一族族长，何必投靠魔族。': 'Yêu Hồ Vương ngươi từ bỏ đi! Ngươi đường đường là tộc trưởng Yêu Hồ, hà cớ gì phải đầu phục Ma tộc?',
        '现在你们已经中计了，我也就懒得和你在这费功夫了，撤！': 'Giờ các ngươi đã trúng kế rồi, ta cũng lười dây dưa tốn sức với các ngươi ở đây nữa, rút lui!',
        '这狐妖魅惑好厉害，完全来不及阻止他们离开，我得先去通知猗与中计了。': 'Mị thuật của hồ yêu quá lợi hại, không kịp ngăn bọn chúng tẩu thoát! Ta phải báo cho Y Y biết đã trúng kế.',
        '猗与！我们中计了，妖狼王只是诱饵，妖狐王应该有其他诡计！': 'Y Y! Chúng ta trúng kế rồi, Yêu Lang Vương chỉ là mồi nhử thôi, Yêu Hồ Vương chắc chắn có âm mưu khác!',
        '糟糕，她的目的是要毁掉人族和仙盟的重要依靠之一—东方月华结晶！': 'Hỏng rồi! Mục đích của ả là phá hủy một trong những chỗ dựa trọng yếu của Tiên Minh: Nguyệt Hoa Kết Tinh phương đông!',
        '嗯，那别耽误时间，咱们快去采集吧，采集后我再去找孙前辈。': 'Ừm, vậy đừng lãng phí thời gian nữa, chúng ta mau đi thu hái thôi, hái xong ta sẽ quay lại tìm Tôn tiền bối.',
        '咦，你怎么来了，潮音湖那边事情解决了吗？': 'Ủa, sao ngươi lại tới đây? Chuyện bên Triều Âm Hồ đã giải quyết xong xuôi chưa?',
        '唉，斋航仙子仍是放不下啊，那你此次过来找我所为何事？': 'Than ôi, Trai Hàng tiên tử vẫn chưa buông bỏ được à... Vậy ngươi lần này tới tìm ta có việc gì?',
        '晚辈刚好采集了宁魂花，听猗与说这宁魂花能够压制妖狐的魂魄攻击。': 'Vãn bối vừa hái được Ninh Hồn Hoa, nghe Y Y bảo hoa này có thể áp chế đòn công kích hồn phách của hồ yêu.',
        '无需多礼，就是你送来百炼妖丹助我苏醒的吧，这份大恩我还没好好谢谢你。': 'Không cần đa lễ! Chính ngươi là người mang Bách Luyện Yêu Đan tới giúp ta thức tỉnh phải không? Đại ân này ta còn chưa kịp cảm tạ.',
        '洛仙主客气了，晚辈也只是奉命行事而已，并无什么功劳。': 'Lạc tiên chủ quá khách khí rồi, vãn bối chẳng qua chỉ phụng mệnh hành sự thôi, đâu dám kể công.',
        '哎，问世间情为何物，直教人生死相许。求而不得，又何必妄求呢？': 'Than ôi, hỏi thế gian tình là chi, mà khiến người ta thề nguyền sinh tử! Cầu mà không được, hà tất phải cưỡng cầu?',
        '我不需要你们的同情，陵回，这是我最后一次为你而战了。': 'Ta không cần các ngươi thương hại! Lăng Hồi, đây là lần cuối cùng ta vì chàng mà chiến đấu!',
        '唉，可恨之人也有可怜之人，谁又说得清呢。': 'Than ôi, kẻ đáng hận ắt có chỗ đáng thương, sự đời ai mà nói trước được.',
        '又或者会不会是陵回被什么人或者事情拖住了？': 'Hay là có khi nào Lăng Hồi bị người nào hoặc sự việc gì đó cầm chân rồi chăng?',
        '人或事情……能拖住陵回这种人物的东西吗？难道……': 'Người hay sự việc... Thứ có thể cầm chân một nhân vật như Lăng Hồi sao? Chẳng lẽ...',
        '在下有事特来求见仙盟代表，烦请这位道友通传一下。': 'Tại hạ có việc muốn diện kiến đại diện Tiên Minh, phiền đạo hữu thông truyền giúp một tiếng.',
        '凶兽聚集一事可查探清楚，是何原因引起？ ': 'Chuyện hung thú tụ tập đã điều tra rõ chưa, rốt cuộc là do nguyên nhân gì gây ra?',
        '洛仙主已经炼好丹药了！我现在就去拜见她！': 'Lạc tiên chủ đã luyện thành đan dược rồi! Ta lập tức tới bái kiến ngài ấy!',
        '听闻你一刻也闲不住，自告奋勇前去调查凶兽聚集一事？': 'Nghe nói ngươi chẳng chịu ngồi yên một khắc nào, tự xung phong đi điều tra vụ hung thú tụ tập sao?',
        '嘿嘿，我实在是闲不下来，这不，又发现了一颗星辰石。': 'Hì hì, vãn bối thực sự không ngồi yên được. Ngài xem, lại vừa phát hiện thêm một viên Tinh Thần Thạch này.',
        '孙祖师，丹药和星辰石我已带来了，可以救治苍冥子前辈了。': 'Bẩm Tôn tổ sư, đan dược và Tinh Thần Thạch con đã mang tới rồi, có thể cứu chữa cho Thương Minh Tử tiền bối rồi ạ.',
        '晚辈奉无尘洞孙俱行前辈之命，带来丹药为苍冥子祖师服用。': 'Vãn bối phụng mệnh Tôn Cụ Hành tiền bối Vô Trần Động, mang đan dược tới dâng lên Thương Minh Tử tổ sư dùng.',
        '原来是道友，我早已听孙祖师提过你，道友快快请进。': 'Hóa ra là đạo hữu, ta đã sớm nghe Tôn tổ sư nhắc tới ngươi rồi, mời đạo hữu mau vào trong.',
        '呼（深呼吸），来吧，让我看看鬼王怨魂有多厉害。': 'Hù (hít thở sâu), tới đi, để ta xem oán hồn Quỷ Vương lợi hại đến mức nào!',
        '其实都是洛仙主医术高明，炼制出了这丹药，苍祖师你才可如此快速苏醒。': 'Kỳ thực đều nhờ Lạc tiên chủ y thuật cao minh luyện chế ra đan dược này, Thương tổ sư mới có thể thức tỉnh nhanh như thế.',
        '苍祖师你现在刚苏醒，身体还很虚弱，还是先多修养。': 'Thương tổ sư ngài vừa mới tỉnh lại, thân thể còn rất suy nhược, xin hãy tịnh dưỡng thêm.',
        '多谢道友千里迢迢过来示警，我这就去协调事务做好准备，道友请自便。': 'Đa tạ đạo hữu ngàn dặm xa xôi tới cảnh báo, ta lập tức đi điều phối công việc chuẩn bị sẵn sàng, đạo hữu cứ tự nhiên.',
        '鬼阴寒气与先天元气交融形成了通透光亮的镜面，这么玄乎？': 'Quỷ Âm hàn khí hòa cùng tiên thiên nguyên khí tạo thành mặt gương sáng loáng, huyền ảo đến vậy sao?',
        '你说什么？呜呜是什么鬼，你不会说话吗？还是新生鬼还灵智未开？': 'Ngươi nói cái gì? Ù ù là quái quỷ gì, không biết nói chuyện sao? Hay là quỷ mới sinh chưa khai mở linh trí?',
        '桀桀，自动送上门的新鲜血肉，真是看着都美味。': 'Kiệt kiệt! Máu thịt tươi ngon tự động dâng tận miệng, nhìn thôi đã thấy thèm rồi!',
        '这都是大家上下齐心的结果，不是我一个人的功劳。': 'Đây đều là kết quả của việc trên dưới đồng lòng, không phải công lao của một mình ta.',
        '你就是过于谦虚，这是给你的奖励，你不会不要吧！': 'Ngươi đúng là quá đỗi khiêm tốn rồi! Đây là phần thưởng cho ngươi, ngươi không định từ chối đấy chứ?',
        '你当前实力还不足，等你实力提高些再来找我吧。': 'Hiện tại thực lực của ngươi vẫn chưa đủ, đợi khi thực lực nâng cao hơn hãy quay lại tìm ta.',
        '祖师，我奉苍祖师之命，前来给祖师送一件东西。': 'Bẩm tổ sư, con phụng mệnh Thương tổ sư tới đây kính dâng lên người một vật.',
        '苍师兄？他不是刚苏醒吗，有何东西需要千里迢迢送过来给我？': 'Thương sư huynh? Huynh ấy chẳng phải vừa mới tỉnh lại sao, có vật gì mà phải ngàn dặm xa xôi gửi tới cho ta thế?',
        '这…这是寒蝉玉笛，这不是被我弃于落雪冰原了吗，为何会在这里？': 'Đây... đây là Hàn Thiềm Ngọc Địch! Vật này chẳng phải đã bị ta vứt bỏ ở Lạc Tuyết Băng Nguyên rồi sao, vì sao lại ở đây?',
        '前辈，那些魔道中人都是丧心病狂的人，他们不会听你说的！': 'Tiền bối, đám người Ma đạo đó đều là lũ mất hết nhân tính, bọn chúng sẽ không nghe người nói đâu!',
        '好吧，我们不拦着您，那有什么事情是我可以帮忙的吗，多个人多一份力量！': 'Được rồi, chúng con không cản người nữa. Vậy có việc gì con có thể giúp không, thêm một người thêm một phần sức mạnh!'
    }
    dict_map.update(story_dialogues_part5a)
    # 11.5. Bổ sung 88 lời thoại ngắn-trung bình (Part 5B) chuẩn Tiên Hiệp Hán-Việt
    story_dialogues_part5b = {
        '妖狐王你放弃吧，你作为妖狐一族族长，何必投靠魔族。 ': 'Yêu Hồ Vương ngươi từ bỏ đi! Ngươi đường đường là tộc trưởng Yêu Hồ, hà cớ gì phải quy phục Ma tộc?',
        '仙子说笑了，我只是做了分内之事，不知怎的就出了名，我也很惶恐啊！': 'Tiên tử chớ trêu đùa ta, ta chỉ làm tròn bổn phận thôi, chẳng hiểu sao lại thành danh, bản thân cũng thấy hoang mang lắm!',
        '正是，多亏了苍冥子祖师借寒蝉玉笛来点醒百叶祖师。': 'Chính xác ạ, đa phần nhờ Thương Minh Tử tổ sư mượn Hàn Thiềm Ngọc Địch để điểm tỉnh Bách Diệp tổ sư.',
        '那真是我仙盟之幸，我这就给你月华结晶，好让你给百叶祖师送去。': 'Đó quả thực là đại hạnh của Tiên Minh! Ta đưa Nguyệt Hoa Kết Tinh cho ngươi ngay đây, để ngươi đem dâng Bách Diệp tổ sư.',
        '好，我现在就将月华结晶融入这化阴陶土笛中。': 'Tốt, ta lập tức dung nhập Nguyệt Hoa Kết Tinh vào trong Hóa Âm Đào Thổ Địch này.',
        '启禀祖师，鬼族族长已答应不参与仙魔之战。': 'Khởi bẩm tổ sư, Quỷ tộc tộc trưởng đã ưng thuận không tham dự vào cuộc chiến Tiên Ma nữa.',
        '如此我就可以放下心结了，那现在就可以专心处理凌云界重建一事了。': 'Như vậy ta có thể tháo gỡ tâm kết rồi, giờ có thể chuyên tâm lo việc trùng tu Lăng Vân Giới.',
        '当然是越快越好，不过不是我去，而是你去。': 'Đương nhiên càng nhanh càng tốt, thế nhưng không phải ta đi mà là ngươi đi.',
        '啊，我哪能打败祖师你啊，这不是不可能完成的任务吗！': 'A, con sao đánh bại nổi tổ sư chứ, việc này chẳng phải nhiệm vụ bất khả thi sao!',
        '戊辰己巳大林木，听我号令，元气归一！好了，搞定！': 'Mậu Thìn Kỷ Tị Đại Lâm Mộc, nghe lệnh của ta, nguyên khí quy nhất! Xong xuôi!',
        '甲子乙丑海中金，听我号令，元气归一！下一个。': 'Giáp Tý Ất Sửu Hải Trung Kim, nghe lệnh của ta, nguyên khí quy nhất! Kế tiếp!',
        '丙午丁未天河水，听我号令，元气归一！搞定。': 'Bính Ngọ Đinh Mùi Thiên Hà Thủy, nghe lệnh của ta, nguyên khí quy nhất! Xong!',
        '戊子己丑霹雳火，听我号令，元气归一！好了，搞定！': 'Mậu Tý Kỷ Sửu Tích Lịch Hỏa, nghe lệnh của ta, nguyên khí quy nhất! Xong rồi!',
        '庚午辛未路旁土，听我号令，元气归一！搞定！': 'Canh Ngọ Tân Mùi Lộ Bàng Thổ, nghe lệnh của ta, nguyên khí quy nhất! Xong xuôi!',
        '苍师兄道行高深，能让他心神不宁的，必定是大事，我马上卜卦。': 'Thương sư huynh đạo hạnh cao thâm, điều làm huynh ấy bất an ắt là đại sự, ta lập tức gieo quẻ.',
        '下震上坎，震为雷，坎为雨，雷雨交加，险象丛生，此为大凶之卦。': 'Hạ Chấn Thượng Khảm, Chấn vi Lôi, Khảm vi Vũ, lôi vũ đan xen hiểm tượng trùng trùng, đây là quẻ đại hung!',
        '那看来确实是有问题了，你去问下百叶祖师，看祖师安排。': 'Vậy xem ra đúng là có biến cố rồi, ngươi hãy tới hỏi Bách Diệp tổ sư xem người an bài ra sao.',
        '晚辈奉命来调查魔力潮汐一事，请问长老可有什么线索？': 'Vãn bối phụng mệnh điều tra vụ ma lực triều tịch, chẳng hay trưởng lão có manh mối gì không?',
        '不管是做什么，总归是要对仙盟不利，我前去看看。': 'Bất luận bọn chúng mưu tính gì thì cũng bất lợi cho Tiên Minh, ta phải tới xem sao.',
        '难道望月岛消失的魔族就是都去了无尘洞？我现在马上赶回去。': 'Chẳng lẽ đám Ma tộc mất tích ở Vọng Nguyệt Đảo đều kéo về Vô Trần Động? Ta phải quay về ngay!',
        '好，我现在就去把那些污染的星辰石封印起来。': 'Được, giờ ta lập tức đi phong ấn đám Tinh Thần Thạch bị ô nhiễm đó lại.',
        '魔主陵回？！孙祖师，别让他逃了，我这就启动凌云界力量来助你！': 'Ma chủ Lăng Hồi?! Bẩm Tôn tổ sư, chớ để hắn chạy thoát, con lập tức kích hoạt sức mạnh Lăng Vân Giới trợ ngài!',
        '嘿嘿，幸不辱命。不过，祖师，为什么你眉头紧蹙，是还有什么大事吗？': 'Hì hì, may mắn hoàn thành sứ mệnh! Nhưng thưa tổ sư, sao mày ngài lại nhíu chặt, còn đại sự gì nữa sao?',
        '这该如何是好？魔族一日不除，大家就一日无法平静生活。': 'Biết làm sao bây giờ? Ma tộc một ngày chưa diệt trừ thì thiên hạ một ngày chẳng thể an cư lạc nghiệp.',
        '这有何不可，我现在就往惊鸿岭、烈焰谷、望月岛、落雪冰原调查情况！': 'Có gì không được chứ! Giờ ta lập tức tới Kinh Hồng Lĩnh, Liệt Diễm Cốc, Vọng Nguyệt Đảo, Lạc Tuyết Băng Nguyên điều tra tình hình!',
        '惊鸿岭的魔物都已在收缩力量，不知道烈焰谷那边如何？再赶去查看一番吧！': 'Ma vật ở Kinh Hồng Lĩnh đều đang thu hẹp lực lượng, không rõ Liệt Diễm Cốc thế nào? Ta mau tới xem xét một phen!',
        '惊鸿岭、烈焰谷都已有所动作，难道望月岛也沦陷了吗？': 'Kinh Hồng Lĩnh, Liệt Diễm Cốc đều đã có động tĩnh, chẳng lẽ Vọng Nguyệt Đảo cũng thất thủ rồi sao?',
        '这是什么？怎么冰镜下面有法阵？他们究竟想做什么？': 'Thứ gì thế này? Sao dưới Băng Kính lại có đại trận? Rốt cuộc bọn chúng muốn giở trò gì?',
        '不行，我得记下法阵样子，然后赶快回去禀告孙祖师！': 'Không được, ta phải ghi nhớ hình dạng trận pháp này rồi mau chóng quay về bẩm báo với Tôn tổ sư!',
        '法阵？是什么样的痕迹，你还记得吗，画出来看下。': 'Đại trận? Là dấu vết dạng nào, ngươi còn nhớ không, hãy vẽ ra xem nào.',
        '祖师，现下如此穷凶极恶的魔物被放了出来，我们该怎么办？！': 'Bẩm tổ sư, nay loài ma vật cùng hung cực ác thế này bị thả ra rồi, chúng ta phải làm sao đây?!',
        '当年凌霄祖师就是把虚空之石封印在这里了，我滴血看看。': 'Năm xưa Lăng Tiêu tổ sư chính là phong ấn Hư Không Chi Thạch tại nơi này, ta nhỏ máu thử xem.',
        '这就是虚空之石！我得赶回去再次放逐魔神！': 'Đây chính là Hư Không Chi Thạch! Ta phải mau chóng quay về để trục xuất Ma Thần lần nữa!',
        '魔神休狂，凌霄祖师虽已飞升云游，但是还有我来会会你！': 'Ma Thần chớ cuồng vọng! Lăng Tiêu tổ sư tuy đã phi thăng vân du, nhưng vẫn còn có ta tới tiếp chiêu ngươi!',
        '我好恨，为何天不帮我，魔族一统难道就不容于天道！': 'Ta hận lắm! Vì sao trời không giúp ta, Ma tộc thống nhất thiên hạ lẽ nào lại không được thiên đạo dung thứ!',
        '终于解除这次危机了，幸好有你这个天选之人啊！': 'Cuối cùng cũng hóa giải kiếp nạn này rồi, may mà có Thiên Tuyển Chi Nhân như ngươi!',
        '总算是避免了一场浩劫，祖师，这虚空之石能量耗尽了，要怎么处理？': 'Rốt cuộc cũng tránh được một trận hạo kiếp! Bẩm tổ sư, Hư Không Chi Thạch cạn kiệt năng lượng rồi, phải xử lý thế nào?',
        '果然是英雄出少年，这么快完成了凝光台试练，你可以回无瑕城休息了。': 'Quả nhiên là anh hùng xuất thiếu niên, nhanh như vậy đã hoàn thành thí luyện Ngưng Quang Đài! Ngươi có thể về Vô Hà Thành nghỉ ngơi rồi.',
        '少侠，试炼开启，第一个试炼便是玉虚化身，前路艰险，还请多加小心。': 'Thiếu hiệp, thí luyện đã mở, cửa ải đầu tiên chính là Ngọc Hư hóa thân! Phía trước gian nan trắc trở, xin hãy cẩn trọng.',
        '吾乃玉虚化身，你就是要挑战我的仙盟弟子？我倒要看看你有多大能耐！': 'Ta là Ngọc Hư hóa thân, ngươi chính là đệ tử Tiên Minh muốn khiêu chiến ta? Để ta xem ngươi có bao nhiêu bản lĩnh!',
        '连潮音你都战胜了，真是出乎意料。去吧，火云化身还在等你挑战。': 'Ngay cả Triều Âm mà ngươi cũng thắng nổi, thật nằm ngoài dự liệu! Đi đi, Hỏa Vân hóa thân đang chờ ngươi khiêu chiến.',
        '看来你已经打败了玉虚，确实有些本事，不过你是否能打败我呢？': 'Xem ra ngươi đã đánh bại Ngọc Hư, quả là có chút bản lĩnh! Thế nhưng liệu ngươi có đánh bại nổi ta không?',
        '少侠还真有两下子，在下输的心服口服。但愿你也能通过潮音化身的试炼。': 'Thiếu hiệp quả nhiên có bản lĩnh, tại hạ thua tâm phục khẩu phục! Mong ngươi cũng thuận lợi vượt qua thí luyện Triều Âm hóa thân.',
        '你就是连过两道试炼的仙盟弟子？不过我潮音化身可没有他们俩那么好对付。': 'Ngươi chính là đệ tử Tiên Minh liên tiếp vượt hai ải thí luyện? Song Triều Âm hóa thân ta đây không dễ đối phó như hai kẻ kia đâu!',
        '可恶，算你走运。我是输了，不过火云化身可不会轻易放过你！': 'Khốn kiếp, coi như ngươi may mắn! Ta chịu thua, song Hỏa Vân hóa thân quyết không dễ dàng bỏ qua cho ngươi đâu!',
        '不错嘛，能挑战到我火云这里，看来你修为颇高。我得好好准备大战一场了！': 'Khá đấy, khiêu chiến tới tận chỗ Hỏa Vân ta đây, xem ra tu vi của ngươi không tầm thường! Ta phải chuẩn bị đại chiến một trận mới được!',
        '你的实力着实让人佩服，接下来就让无尘化身会会你吧！': 'Thực lực của ngươi quả khiến người ta khâm phục, tiếp theo hãy để Vô Trần hóa thân nghênh tiếp ngươi!',
        '吾乃无尘化身，正是试炼的最后一关，不会让你轻轻松松通过试炼的！': 'Ta là Vô Trần hóa thân, cửa ải sau cùng của thí luyện! Quyết không để ngươi nhẹ nhàng thông qua đâu!',
        '你不是队长，本场战斗需要组队进行，请让队长过来！': 'Bạn không phải đội trưởng, trận chiến này cần lập đội tiến hành, xin mời đội trưởng tới đây!',
        '你已通关迷情境副本,是否前往寻找腾蛇化身退出副本': 'Bạn đã thông quan phó bản Mê Tình Cảnh, có muốn tìm Đằng Xà Hóa Thân để rời phó bản không?',
        '勾陈神将神念已恢复清醒，前往寻找腾蛇化身交付任务！': 'Thần niệm Câu Trần thần tướng đã hồi phục tỉnh táo, hãy tới gặp Đằng Xà Hóa Thân trả nhiệm vụ!',
        '你们已经，已经恢复迷情境的五行平衡了吗。': 'Các ngươi đã... đã khôi phục lại thế cân bằng ngũ hành của Mê Tình Cảnh rồi sao?',
        '魔族必将一统，我要将你们都拉入死亡深渊！': 'Ma tộc ắt sẽ nhất thống, ta muốn kéo tất cả các ngươi xuống vực sâu cái chết!',
        '击败星兵残影·金，五行金属性会减少1点，同时五行木属性会加1点。': 'Đánh bại Tinh Binh Tàn Ảnh - Kim: thuộc tính Kim giảm 1 điểm, đồng thời thuộc tính Mộc tăng 1 điểm.',
        '击败星兵残影·木，五行木属性会减少1点，同时五行土属性会加1点。': 'Đánh bại Tinh Binh Tàn Ảnh - Mộc: thuộc tính Mộc giảm 1 điểm, đồng thời thuộc tính Thổ tăng 1 điểm.',
        '击败星兵残影·水，五行水属性会减少1点，同时五行火属性会加1点。': 'Đánh bại Tinh Binh Tàn Ảnh - Thủy: thuộc tính Thủy giảm 1 điểm, đồng thời thuộc tính Hỏa tăng 1 điểm.',
        '击败星兵残影·火，五行火属性会减少1点，同时五行金属性会加1点。': 'Đánh bại Tinh Binh Tàn Ảnh - Hỏa: thuộc tính Hỏa giảm 1 điểm, đồng thời thuộc tính Kim tăng 1 điểm.',
        '击败星兵残影·土，五行土属性会减少1点，同时五行水属性会加1点。': 'Đánh bại Tinh Binh Tàn Ảnh - Thổ: thuộc tính Thổ giảm 1 điểm, đồng thời thuộc tính Thủy tăng 1 điểm.',
        '少侠，唤你们队长过来，只有队长才可以开启八门仙阵。': 'Thiếu hiệp, hãy gọi đội trưởng của các bạn qua đây, chỉ đội trưởng mới có thể mở Bát Môn Tiên Trận.',
        '有两下子，休门阵眼居然被你破解了。快去破解其他阵眼吧！': 'Có bản lĩnh đấy, trận nhãn Hưu Môn vậy mà bị ngươi phá giải rồi! Mau đi phá giải các trận nhãn khác đi!',
        '真没想到你已经通过所有八门仙阵的考验，去找孙俱行祖师离开这里吧。': 'Thật không ngờ ngươi đã vượt qua toàn bộ khảo nghiệm Bát Môn Tiên Trận, mau tới tìm Tôn Cụ Hành tổ sư rời khỏi đây đi.',
        '别急嘛，还有其他少侠正在破解休门阵眼，等一下再过来吧。': 'Đừng nóng vội, còn thiếu hiệp khác đang phá giải trận nhãn Hưu Môn, lát nữa hãy quay lại nhé.',
        '有两下子，开门阵眼居然被你破解了。快去破解其他阵眼吧！': 'Có bản lĩnh đấy, trận nhãn Khai Môn vậy mà bị ngươi phá giải rồi! Mau đi phá giải các trận nhãn khác đi!',
        '别急嘛，还有其他少侠正在破解开门阵眼，等一下再过来吧。': 'Đừng nóng vội, còn thiếu hiệp khác đang phá giải trận nhãn Khai Môn, lát nữa hãy quay lại nhé.',
        '有两下子，惊门阵眼居然被你破解了。快去破解其他阵眼吧！': 'Có bản lĩnh đấy, trận nhãn Kinh Môn vậy mà bị ngươi phá giải rồi! Mau đi phá giải các trận nhãn khác đi!',
        '别急嘛，还有其他少侠正在破解惊门阵眼，等一下再过来吧。': 'Đừng nóng vội, còn thiếu hiệp khác đang phá giải trận nhãn Kinh Môn, lát nữa hãy quay lại nhé.',
        '有两下子，死门阵眼居然被你破解了。快去破解其他阵眼吧！': 'Có bản lĩnh đấy, trận nhãn Tử Môn vậy mà bị ngươi phá giải rồi! Mau đi phá giải các trận nhãn khác đi!',
        '别急嘛，还有其他少侠正在破解死门阵眼，等一下再过来吧。': 'Đừng nóng vội, còn thiếu hiệp khác đang phá giải trận nhãn Tử Môn, lát nữa hãy quay lại nhé.',
        '有两下子，景门阵眼居然被你破解了。快去破解其他阵眼吧！': 'Có bản lĩnh đấy, trận nhãn Cảnh Môn vậy mà bị ngươi phá giải rồi! Mau đi phá giải các trận nhãn khác đi!',
        '别急嘛，还有其他少侠正在破解景门阵眼，等一下再过来吧。': 'Đừng nóng vội, còn thiếu hiệp khác đang phá giải trận nhãn Cảnh Môn, lát nữa hãy quay lại nhé.',
        '别急嘛，还有其他少侠正在破解杜门阵眼，等一下再过来吧。': 'Đừng nóng vội, còn thiếu hiệp khác đang phá giải trận nhãn Đỗ Môn, lát nữa hãy quay lại nhé.',
        '最后一战可不能孤军奋战，快唤你们队长过来，只有他才能带全队参战。': 'Trận chiến cuối cùng quyết không thể đơn đả độc đấu, mau gọi đội trưởng của các bạn qua đây, chỉ ngài ấy mới có thể dẫn toàn đội tham chiến.',
        '有两下子，伤门阵眼居然被你破解了。快去破解其他阵眼吧！': 'Có bản lĩnh đấy, trận nhãn Thương Môn vậy mà bị ngươi phá giải rồi! Mau đi phá giải các trận nhãn khác đi!',
        '别急嘛，还有其他少侠正在破解伤门阵眼，等一下再过来吧。': 'Đừng nóng vội, còn thiếu hiệp khác đang phá giải trận nhãn Thương Môn, lát nữa hãy quay lại nhé.',
        '有两下子，生门阵眼居然被你破解了。快去破解其他阵眼吧！': 'Có bản lĩnh đấy, trận nhãn Sinh Môn vậy mà bị ngươi phá giải rồi! Mau đi phá giải các trận nhãn khác đi!',
        '别急嘛，还有其他少侠正在破解生门阵眼，等一下再过来吧。': 'Đừng nóng vội, còn thiếu hiệp khác đang phá giải trận nhãn Sinh Môn, lát nữa hãy quay lại nhé.',
        '对不起，我当前实力不够，等我先去提升实力。': 'Thành thật xin lỗi, thực lực hiện tại của ta chưa đủ, đợi ta đi nâng cao thực lực trước.',
        '魔族狼子野心不改，要多加防范其阴谋诡计。': 'Ma tộc dã tâm lang sói không đổi, cần phải tăng cường đề phòng quỷ kế của chúng.',
        '大道三千，你们这些蠢货又怎知我魔道不在其中！': 'Đại đạo ba ngàn, lũ ngu xuẩn các ngươi sao biết được Ma đạo ta không nằm trong đó!',
        '听说~外面的世界流行送鲜花，真希望有人能送我': 'Nghe nói thế giới bên ngoài thịnh hành tặng hoa tươi, thật mong có người tặng ta một bó ghê.',
        '我要投诉你们，拿着飘逸的工资。为什么不给我起名字。': 'Ta muốn khiếu nại các người! Nhận bổng lộc rủng rỉnh mà sao chẳng chịu đặt tên cho ta thế hả?',
        '待我控制这些死灵凶兽，好让你们知道厉害！': 'Đợi ta khống chế lũ hung thú tử linh này, xem các ngươi còn ngông cuồng được không!',
        '天闻若雷，了然今生前世。神目如电，看穿仙界凡间': 'Thiên văn tựa sấm, tỏ tường kim sinh tiền kiếp. Thần nhãn như điện, nhìn thấu Tiên giới phàm trần!',
        '百年修得同船渡,千年修来共枕眠，少侠你可是要来成就一段姻缘？': 'Trăm năm tu được ngồi chung thuyền, ngàn năm tu được chung chăn gối. Thiếu hiệp tới đây là muốn kết mối lương duyên chăng?',
        '当个总管真是不容易啊，什么鸡毛蒜皮的事情都要我管': 'Làm tổng quản quả thực chẳng dễ dàng gì, chuyện lông gà vỏ tỏi gì cũng tới tay ta lo liệu.',
        '欲求仙道,先修自身,自身修好，仙道自成。': 'Muốn cầu tiên đạo, trước tu thân mình. Bản thân tu tốt, tiên đạo tự thành.',
        '学的到的是锻炼,学不到的是磨练。少侠需努力。': 'Học được là rèn luyện, chưa học được là mài giũa. Thiếu hiệp cần gắng sức nhiều hơn!',
        '当个总管真是不容易啊，什么鸡毛蒜皮的事情都要哦管': 'Làm tổng quản quả thực chẳng dễ dàng gì, chuyện lông gà vỏ tỏi gì cũng tới tay ta lo liệu.'
    }
    dict_map.update(story_dialogues_part5b)
    story_dialogues_part6a = {
        '吼！！！': 'Hống!!!',
        '好，我这就去。': 'Được, ta đi ngay đây.',
        '好，那我现在就去。': 'Được, vậy vãn bối lập tức đi ngay.',
        '多谢道友。': 'Đa tạ đạo hữu.',
        '好，麻烦道友了。': 'Được, làm phiền đạo hữu rồi.',
        '哞！！！': 'Mưu!!!',
        '您是说这些这些魔化野兽都是魔族控制的？': 'Ý ngài là đám dã thú ma hóa này đều do Ma tộc khống chế sao?',
        '看来少侠已完全恢复了，可喜可贺啊！': 'Xem ra thiếu hiệp đã hoàn toàn bình phục, thật đáng mừng đáng chúc!',
        '如今的情形竟如此不乐观吗？': 'Tình thế hiện tại lại chẳng mấy lạc quan thế này sao?',
        '好的，晚辈这就去。': 'Vâng, vãn bối xin đi ngay.',
        '人族修士，你来此处有何贵干？': 'Tu sĩ Nhân tộc, ngươi tới đây có việc gì?',
        '那晚辈这就前往探访潮音湖弟子。': 'Vậy vãn bối xin tới Triều Âm Hồ thăm hỏi đệ tử ngay.',
        '潮音湖驻地，闲人免进！': 'Triều Âm Hồ trọng địa, người nhàn rỗi chớ bước vào!',
        '我有事请教。': 'Tại hạ có việc muốn thỉnh giáo.',
        '听不到话吗！速速退开！': 'Không nghe thấy lời ta sao! Mau lui ra ngoài!',
        '你可见到潮音湖驻守弟子了？': 'Ngươi đã gặp đệ tử trấn thủ Triều Âm Hồ chưa?',
        '你是想和潮音湖那几名弟子接触吧？': 'Ngươi muốn tiếp cận mấy vị đệ tử Triều Âm Hồ kia sao?',
        '前辈真是慧眼如炬。': 'Tiền bối quả là tuệ nhãn như đuốc.',
        '这枚令牌便交付于你，可得好生保管。': 'Lệnh bài này giao cho ngươi, hãy cất giữ cẩn thận.',
        '多谢前辈，待我办完事便原物奉还。': 'Đa tạ tiền bối, sau khi xong việc tại hạ sẽ nguyên vật hoàn trả.',
        '你又来做什么！': 'Ngươi lại tới làm gì!',
        '情况如何？': 'Tình hình thế nào?',
        '那你有何看法？ ': 'Vậy ngươi có cách nhìn nhận thế nào?',
        '是，前辈。': 'Vâng, tiền bối.',
        '谨遵前辈教诲。': 'Cẩn tuân lời dạy của tiền bối.',
        '谁？': 'Ai?',
        '原来是仙盟之人，快快请坐。': 'Hóa ra là người của Tiên Minh, mau mau mời ngồi.',
        '啊啾（打喷嚏声音），不好，被发现了！': 'Hắt xì (tiếng hắt hơi), không xong, bị phát hiện rồi!',
        '阁下这么快回来，可是有何发现？': 'Các hạ quay lại nhanh vậy, lẽ nào đã có phát hiện gì sao?',
        '好的，我这就去。': 'Vâng, ta đi ngay đây.',
        '你是猗与吗？': 'Ngươi là Y Dữ sao?',
        '你是谁，怎么认识我？': 'Ngươi là ai, sao lại biết ta?',
        '诶，等等我啊，怎么跑那么快！': 'Ấy, đợi ta với chứ, sao chạy nhanh thế!',
        '好，那我这就去会会那四臂妖狼！': 'Được, vậy ta đi lĩnh giáo Tứ Tý Yêu Lang ngay đây!',
        '你是何人，竟然擅闯我狼族领地。': 'Ngươi là kẻ nào, dám tự tiện xông vào lãnh địa Lang tộc!',
        '少废话，开打吧。': 'Bớt nhiều lời, ra tay đi!',
        '幸不辱命，在下已把四臂妖狼缉拿回来。': 'May mắn không làm nhục mệnh, tại hạ đã bắt sống Tứ Tý Yêu Lang về đây.',
        '多谢长老，在下即刻出发。': 'Đa tạ trưởng lão, tại hạ lập tức lên đường.',
        '做得好！我果然没有看错你。': 'Làm tốt lắm! Ta quả nhiên không nhìn lầm ngươi.',
        '前辈过奖了。': 'Tiền bối quá khen rồi.',
        '正合我意，我这就去。': 'Đúng ý ta, ta đi ngay đây.',
        '正是在下，请问有何需要我帮忙的吗？': 'Chính là tại hạ, xin hỏi có việc gì cần ta giúp đỡ chăng?',
        '好的，我这就去附近采集一些药草回来。': 'Được, ta lập tức tới phụ cận hái ít dược thảo mang về.',
        '熟能生巧而已，哈哈。': 'Trăm hay không bằng tay quen thôi mà, haha.',
        '即便果真如此，现在也只能硬着头皮上了。': 'Dẫu quả thực như vậy thì lúc này cũng chỉ đành cắn răng xông lên thôi.',
        '好，你小心点。': 'Được, ngươi cẩn thận đấy.',
        '吃我一招！': 'Đỡ lấy một chiêu của ta!',
        '可恶，竟敢偷袭！（进入战斗）': 'Đáng giận, dám đánh lén sao! (Vào trận chiến)',
        '可恶，是谁偷袭我？': 'Đáng giận, là kẻ nào đánh lén ta?',
        '找死，牙尖嘴利的小子，看我把你撕碎咯！': 'Muốn chết! Tên nhóc mồm mép tép nhảy, xem ta xé xác ngươi ra!',
        '大话谁不会说，手底下见正章吧！': 'Khoác lác thì ai chẳng nói được, cứ xem tài nghệ dưới tay đi!',
        '你怎么浑身是伤，发生什么事了？': 'Sao ngươi cả người toàn vết thương thế này, đã xảy ra chuyện gì?',
        '坏了，难道他去破坏星辰石了！': 'Hỏng rồi, lẽ nào hắn đã đi phá hoại Tinh Thần Thạch!',
        '什么星辰石？': 'Tinh Thần Thạch là vật gì?',
        '没问题，但是要怎么保护星辰石呢？': 'Không thành vấn đề, nhưng phải bảo vệ Tinh Thần Thạch thế nào?',
        '好，事不宜迟，我现在就赶过去。': 'Được, việc này không nên chậm trễ, ta lập tức chạy tới đó ngay.',
        '谁杀谁还不一定呢！': 'Ai đoạt mạng ai còn chưa biết được đâu!',
        '好的，那我先去休息了。': 'Được, vậy vãn bối xin lui về nghỉ ngơi trước.',
        '呵呵，道友谦虚了。': 'Haha, đạo hữu khiêm tốn rồi.',
        '正是，还请祖师助我一臂之力。': 'Đúng vậy, kính xin tổ sư ra tay trợ giúp vãn bối một phen.',
        '道友一路辛苦，是否需要先休息一下！': 'Đạo hữu bôn ba vất vả, có cần nghỉ ngơi một chút trước chăng?',
        '正是。': 'Đúng vậy.',
        '既然如此，那我现在就去猎杀地火凶兽。': 'Đã vậy thì ta đi săn giết Địa Hỏa hung thú ngay đây.',
        '道友此番行动可还顺利？': 'Đạo hữu chuyến này hành sự có thuận lợi chăng?',
        '一切顺利，我已收集到地火凶兽的血液了。': 'Mọi việc thuận lợi, ta đã thu thập được huyết dịch của Địa Hỏa hung thú rồi.',
        '什么，魔族长老来烈焰谷了？': 'Cái gì, Ma tộc trưởng lão đã tới Liệt Diễm Cốc rồi sao?',
        '那怎么办，我们得想办法阻止他们！': 'Vậy phải làm sao, chúng ta phải nghĩ cách ngăn chặn bọn chúng!',
        '好。': 'Được.',
        '是谁？': 'Ai đó?',
        '魔族受死！': 'Ma tộc nhận lấy cái chết!',
        '这就是地烈火焰了，果然炽热无比。': 'Đây chính là Địa Liệt Hỏa Diễm rồi, quả nhiên nóng bỏng dị thường.',
        '小贼纳命来。': 'Tiểu tặc, nộp mạng đi!',
        '那要怎么办？': 'Vậy phải làm thế nào?',
        '好的，我现在就赶回去。': 'Được, ta chạy về ngay đây.',
        '啊？但是我怕我实力低微妖丹被人抢了啊！': 'A? Nhưng vãn bối sợ tu vi thấp kém, yêu đan sẽ bị kẻ khác cướp mất!',
        '啊，这样都行！！！': 'A, thế này cũng được sao!!!',
        '是，晚辈这就去。': 'Vâng, vãn bối đi ngay đây.',
        '无需多礼，你一路辛苦了。': 'Không cần đa lễ, ngươi bôn ba đường xa vất vả rồi.',
        '望月岛局势紧张，这是为何？': 'Tình thế Vọng Nguyệt Đảo căng thẳng, cớ sự vì đâu?',
        '此计甚佳，晚辈无异议。': 'Kế này rất hay, vãn bối không có dị nghị.',
        '来者何人？': 'Kẻ đến là ai?',
        '道友待要如何才肯信在下？': 'Đạo hữu muốn thế nào mới chịu tin tại hạ?',
        '啊！！！': 'A!!!',
        '此前多有得罪，还望少侠勿怪。': 'Trước đó có nhiều đắc tội, kính mong thiếu hiệp bỏ qua cho.',
        '妖狼王，吃我一招！': 'Yêu Lang Vương, đỡ lấy một chiêu của ta!',
        '猗与！你怎么在这里？': 'Y Dữ! Sao ngươi lại ở nơi này?',
        '好，那你自己小心！': 'Được, vậy ngươi tự mình cẩn thận đấy!',
        '你说什么，诱饵！': 'Ngươi nói gì, mồi nhử sao!',
        '好的，孙前辈请放心！': 'Vâng, xin Tôn tiền bối yên tâm!',
        '晚辈拜见洛仙主！': 'Vãn bối bái kiến Lạc tiên chủ!',
        '孙前辈安心，我这就去了！': 'Tôn tiền bối an tâm, vãn bối đi ngay đây!',
        '不好，你竟然自燃灵魂！': 'Không xong, ngươi thế mà lại tự thiêu linh hồn!',
        '追击是否顺利，可有将妖狐王擒拿归来？': 'Truy kích có thuận lợi chăng, đã bắt giữ Yêu Hồ Vương về chưa?',
        '好的，晚辈告辞。': 'Vâng, vãn bối xin cáo từ.',
        '前辈可是想到了什么？': 'Tiền bối lẽ nào đã nghĩ ra điều gì?',
        '拜见洛仙主。': 'Bái kiến Lạc tiên chủ.',
        '少侠去而重返，可是孙师兄有何指示？': 'Thiếu hiệp vừa đi lại quay lại, lẽ nào Tôn sư huynh có chỉ thị gì?',
        '哦，仙主要出远门？': 'Ồ, Tiên chủ muốn đi xa sao?',
        '如此也好，那就拜托少侠了！': 'Như vậy cũng tốt, xin nhờ cậy cả vào thiếu hiệp!',
        '我就是仙盟代表，请问阁下是？': 'Tại hạ chính là đại diện Tiên Minh, xin hỏi các hạ là tôn tính đại danh?',
        '多谢道友提醒，就这样办吧。': 'Đa tạ đạo hữu nhắc nhở, cứ làm như vậy đi.',
        '洛仙主，您要的药材已全部收集完毕。': 'Lạc tiên chủ, số dược liệu ngài cần đã thu thập đầy đủ.',
        '好的，那我先告辞。': 'Được, vậy tại hạ xin cáo từ trước.',
        '道友怎么不在厢房好好休息一番？': 'Đạo hữu sao không ở trong sương phòng nghỉ ngơi cho lại sức?',
        '如此甚好，那我即刻出发。': 'Được như vậy thì tốt quá, ta lập tức lên đường ngay.',
        '好，晚辈现在就出发。': 'Được, vãn bối lập tức xuất phát ngay.',
        '还请监兵神将速速将此丹药给苍祖师服下。': 'Kính xin Giám Binh thần tướng mau chóng mang đan dược này cho Thương tổ sư dùng.',
        '这次真是多得少侠相助，老朽不甚感激啊。': 'Lần này thực sự nhờ có thiếu hiệp tương trợ, lão hủ vô cùng cảm kích.',
        '是，我这就去。': 'Vâng, ta đi ngay đây.',
        '多日不见，道友实力越发精进。': 'Nhiều ngày không gặp, tu vi thực lực của đạo hữu lại càng tinh tiến thêm.',
        '好，你去忙，我现在先去拜见苍祖师。': 'Được, ngươi cứ làm việc đi, ta đi bái kiến Thương tổ sư trước.',
        '拜见祖师！': 'Bái kiến tổ sư!',
        '任凭苍祖师吩咐。': 'Xin nghe theo Thương tổ sư sai bảo.',
        '额，这也太荒诞了吧，完全凭运气吗？': 'Ặc, thế này cũng hoang đường quá rồi, hoàn toàn dựa vào vận may sao?',
        '好吧，我怎么感觉很不靠谱！': 'Được rồi, sao ta thấy chuyện này chẳng đáng tin chút nào!',
        '你说什么？': 'Ngươi nói cái gì?',
        '啊，没什么，我说我现在就去找监兵神将！': 'A, không có gì, vãn bối bảo sẽ đi tìm Giám Binh thần tướng ngay bây giờ!',
        '道友可是刚拜见完祖师？': 'Đạo hữu vừa bái kiến tổ sư xong sao?',
        '这等小事就看我的吧。': 'Chuyện nhỏ này cứ giao cho ta lo liệu.',
        '道友回来了，可有取回凶兽血液？': 'Đạo hữu đã về rồi, có lấy được huyết dịch hung thú mang về chăng?',
        '哦，那你说我的实力能不能顶得住？': 'Ồ, vậy ngươi bảo thực lực của ta có chống đỡ nổi không?',
        '呜呜。': 'Hu hu.',
        '什么声音？那是什么东西，我过去看看。': 'Âm thanh gì vậy? Đằng kia là thứ gì, ta qua xem thử.',
        '呜呜~': 'Hu hu~',
        '哇，怎么说变脸就变脸，你以为我怕你呀！': 'Oa, sao nói lật mặt là lật mặt ngay thế, ngươi tưởng ta sợ ngươi chắc!'
    }
    dict_map.update(story_dialogues_part6a)
    story_dialogues_part6b = {
        '哦，在哪里？快快拿来我看下。': 'Ồ, ở đâu vậy? Mau mang qua cho ta xem thử.',
        '哈哈，看来我是个福将啊。': 'Haha, xem ra ta đúng là một vị phúc tướng rồi.',
        '长者赐，不敢辞。': 'Trưởng giả ban thưởng, vãn bối không dám từ chối.',
        '好的，晚辈先下去休息了。': 'Vâng, vãn bối xin lui xuống nghỉ ngơi trước.',
        '我已多年不管俗事，少侠有何事找我？': 'Lão hủ đã nhiều năm không quản tục sự, thiếu hiệp có chuyện chi tìm ta?',
        '祖师你看，这就是苍祖师要我送来之物。': 'Tổ sư xem này, đây chính là vật mà Thương tổ sư bảo vãn bối mang tới.',
        '不，我现在先不去，我一定要劝化鬼族！': 'Không, ta chưa đi vội, ta nhất định phải cảm hóa Quỷ tộc!',
        '你们不要拦我，我一定要这么做！': 'Các ngươi chớ cản ta, ta nhất định phải làm điều này!',
        '好，晚辈现在就去。': 'Vâng, vãn bối đi ngay bây giờ.',
        '哇，好厉害！那百叶前辈你快制作吧。': 'Oa, lợi hại quá! Vậy Bách Diệp tiền bối mau chế tạo đi thôi.',
        '咦，百叶祖师终于解开心结了吗？': 'Ủa, Bách Diệp tổ sư rốt cuộc đã cởi bỏ tâm kết rồi sao?',
        '辛苦仙子，我这就回去。': 'Tiên tử vất vả rồi, ta quay về ngay đây.',
        '祖师，月华结晶我已带来了。': 'Tổ sư, Nguyệt Hoa kết tinh con đã mang tới rồi.',
        '哇，这陶笛怎么边透明了，太神奇了吧。': 'Oa, cây đào địch này sao lại hóa trong suốt rồi, thần kỳ quá đi mất.',
        '晚辈这就前往。': 'Vãn bối lập tức xuất phát ngay.',
        '此乃我鬼族之地，活人勿近！': 'Nơi đây là đất của Quỷ tộc ta, người sống chớ bén mảng!',
        '百叶飘踪他已走出自责了吗？': 'Bách Diệp Phiêu Tung ngài ấy đã thoát khỏi nỗi tự trách rồi sao?',
        '百叶祖师想让你们退出这场战争。': 'Bách Diệp tổ sư mong các vị rút khỏi cuộc chiến tranh này.',
        '这样就够了，多谢前辈。': 'Như vậy là đủ rồi, đa tạ tiền bối.',
        '鬼族族长是否答应不参与仙魔之战？': 'Tộc trưởng Quỷ tộc đã đồng ý không nhúng tay vào trận chiến Tiên Ma chăng?',
        '凌云界要怎么重建？': 'Lăng Vân Giới phải tái thiết ra sao?',
        '那祖师何时去提取五行元气？': 'Vậy khi nào tổ sư mới đi rút lấy Ngũ Hành Nguyên Khí?',
        '我？为何是我？': 'Con sao? Vì sao lại là con?',
        '啊，那我要怎么提取？': 'A, vậy con phải rút lấy nguyên khí thế nào?',
        '好吧，请祖师赐教。': 'Được rồi, xin tổ sư chỉ giáo.',
        '祖师，五行元气已全部采集完毕。': 'Bạch tổ sư, Ngũ Hành Nguyên Khí đã thu thập đầy đủ.',
        '晚辈拜见祖师。': 'Vãn bối bái kiến tổ sư.',
        '不用客气了，苍师兄最近身体可好？': 'Không cần khách sáo, Thương sư huynh gần đây thân thể có khỏe chăng?',
        '那怎么办？': 'Vậy phải làm sao?',
        '这下麻烦了。': 'Phen này phiền toái to rồi.',
        '孟章神将遇到什么烦心事啊！': 'Mạnh Chương thần tướng gặp phải chuyện phiền lòng gì sao!',
        '这么严重，难道应合了孙祖师的卦象？': 'Nghiêm trọng thế sao, lẽ nào đã ứng nghiệm quẻ bói của Tôn tổ sư?',
        '什么卦象？': 'Quẻ bói gì vậy?',
        '拜见祖师。': 'Bái kiến tổ sư.',
        '是你呀，你不是跟在苍师兄身边修行吗？': 'Là ngươi sao, ngươi chẳng phải đang tu hành bên cạnh Thương sư huynh ư?',
        '晚辈现在就去。': 'Vãn bối xin đi ngay.',
        '咦，你不是仙盟那小鬼吗，怎么到这来了？': 'Ủa, ngươi chẳng phải là tên nhóc bên Tiên Minh sao, sao lại tới tận đây?',
        '魔族长老天伤星，今天来了你就别想走了！': 'Trưởng lão Ma tộc Thiên Thương Tinh, hôm nay đã tới thì đừng hòng rời đi!',
        '年纪不大，口气不小！': 'Tuổi tác không lớn, khẩu khí không nhỏ!',
        '哼，看招！': 'Hừ, đỡ chiêu!',
        '你就是天运之子？今天我就让你上西天！': 'Ngươi chính là Thiên Vận Chi Tử? Hôm nay ta sẽ tiễn ngươi về tây thiên!',
        '哼，看剑！': 'Hừ, xem kiếm!',
        '小鬼，速速受死！': 'Tên nhãi ranh, mau nộp mạng!',
        '小友，快避开！': 'Tiểu hữu, mau tránh ra!',
        '你败了！': 'Ngươi bại rồi!',
        '什么计谋？': 'Mưu kế gì?',
        '你们自己去猜吧，哈哈哈哈！': 'Các ngươi tự mình đoán lấy đi, ha ha ha ha!',
        '你当前实力还没不够，还不去提升实力。': 'Thực lực hiện tại của ngươi vẫn chưa đủ, còn không mau đi nâng cao tu vi.',
        '你来了，可是已然吸收完毕力量？': 'Ngươi đã tới, lẽ nào đã hấp thu hoàn tất nguồn sức mạnh?',
        '糟糕。烈焰谷居然也已开始异动！': 'Hỏng bét. Liệt Diễm Cốc vậy mà cũng đã bắt đầu dị động!',
        '此番探查可有什么收获？': 'Chuyến thám thính này có thu hoạch được gì chăng?',
        '就是类似这个图案！': 'Chính là đồ án tương tự thế này!',
        '好的，晚辈这就去！': 'Vâng, vãn bối xin đi ngay!',
        '那要怎么解封呢？': 'Vậy phải giải phong thế nào?',
        '那我马上出发。': 'Vậy ta lập tức xuất hành ngay.',
        '你手上拿的是什么！你怎么会有虚空之石！': 'Thứ trên tay ngươi là gì! Sao ngươi lại có Hư Không Chi Thạch!',
        '怕了吧，看我将你重新放逐虚空。': 'Sợ rồi chứ gì, xem ta trục xuất ngươi trở lại hư không đây.',
        '自古邪不胜正，你还是回去你的虚空中吧！': 'Từ xưa tà không thắng chính, ngươi mau quay về trong cõi hư không của ngươi đi!',
        '是，祖师！': 'Vâng, thưa tổ sư!',
        '目前你实力还不够，等你能保证自身的安全后，我才让你过去，你现在先去提升实力吧。': 'Hiện tại thực lực của ngươi vẫn chưa đủ, đợi khi nào ngươi có thể tự bảo vệ an toàn của bản thân ta mới cho ngươi qua, lúc này hãy đi nâng cao tu vi trước đi.',
        '少侠找我有何事？': 'Thiếu hiệp tìm ta có việc gì?',
        '你不是队长，请让队长过来！': 'Ngươi không phải đội trưởng, xin mời đội trưởng lại đây!',
        '当前五行已经平衡！': 'Hiện tại Ngũ Hành đã đạt tới trạng thái cân bằng!',
        '你找我有何事？': 'Ngươi tìm ta có việc chi?',
        '抱歉，我现在很忙。': 'Thứ lỗi, hiện tại ta đang rất bận.',
        '稍等一会，我先去杀杀怪。': 'Chờ một lát, ta đi tiêu diệt quái thú đã.',
        '我怕实力不够，等我找些帮手来助助阵。': 'Ta sợ thực lực không đủ, để ta tìm thêm viện thủ tới trợ trận.',
        '抱歉，我有其他任务要先完成。': 'Thứ lỗi, ta có nhiệm vụ khác cần phải hoàn thành trước.',
        '要想修行快，任务不能赖': 'Muốn tu hành tấn tốc, chớ trễ nải nhiệm vụ',
        '吾乃孟章，少侠有何指教？': 'Bản tọa là Mạnh Chương, thiếu hiệp có gì muốn thỉnh giáo?',
        '做人~哦不~做妖岂能忘恩负义': 'Làm người... à không... làm yêu quái há có thể vong ân bội nghĩa',
        '吾乃陵光，少侠有何指教？': 'Bản tọa là Lăng Quang, thiếu hiệp có gì muốn thỉnh giáo?',
        '弟子们的技艺真是大有长进': 'Tài nghệ của các đệ tử quả thực tiến bộ vượt bậc',
        '这凶兽聚集，大战将启啊！': 'Hung thú tụ tập rầm rộ, đại chiến sắp sửa bùng nổ rồi!',
        '少侠可敢与我一战？': 'Thiếu hiệp có dám cùng ta quyết đấu một trận chăng?',
        '今天师门任务做了没？': 'Hôm nay nhiệm vụ Sư môn đã hoàn thành chưa?',
        '心入冰镜，万魔不侵。': 'Tâm như gương băng, vạn ma bất xâm.',
        '师门任务，不可懈怠。': 'Nhiệm vụ Sư môn, tuyệt đối không được chểnh mảng.',
        '常回师门看看': 'Hãy thường xuyên về thăm Sư môn',
        '我是您的管家，随时听候您的吩咐': 'Tôi là tổng quản của ngài, luôn sẵn sàng lắng nghe mọi sai phái',
        '一个人在这里好无聊啊，好想出去走走': 'Một mình ở đây chán ngắt, chỉ muốn ra ngoài ngao du',
        '再见，少侠': 'Hẹn gặp lại, thiếu hiệp',
        '药医不死病，佛度有缘人': 'Thuốc chữa bệnh chẳng chết, Phật độ kẻ hữu duyên',
        '老朽如何才能帮到您？': 'Lão hủ có thể giúp gì cho ngài đây?',
        '恕不远送了': 'Thứ lỗi không tiễn xa',
        '记得下次买药还来找我': 'Nhớ lần sau mua linh dược lại tới tìm ta nhé',
        '嘿，你也来采药吗': 'Này, đạo hữu cũng tới hái dược liệu à',
        '这年头，赚点小钱可真不容易啊': 'Thời buổi này, kiếm chút ngân lượng thật chẳng dễ dàng gì',
        '除魔又能赚钱，这样的好事你不试试': 'Vừa trừ ma lại vừa kiếm được tiền tài, chuyện tốt như vậy sao ngươi không thử',
        '我很忙，没事别来打扰我！': 'Ta bận lắm, không có việc gì chớ tới quấy rầy ta!',
        '魔族的怪真是怎么杀都杀不完啊': 'Quái vật Ma tộc quả thực chém giết mãi chẳng hết',
        '并不是所有妖类都是坏的': 'Không phải tất cả loài yêu đều là xấu xa ác độc đâu',
        '妖族有啥好的，还是我们魔族快活': 'Yêu tộc thì có gì hay ho, vẫn là Ma tộc bọn ta khoái hoạt hơn nhiều',
        '少侠找我什么事？': 'Thiếu hiệp tìm ta có việc gì?',
        '你是何人，竟擅闯我狼族领地。': 'Ngươi là kẻ nào, dám tự tiện xông vào lãnh địa Lang tộc ta!',
        '这些凶兽还真是厉害': 'Đám hung thú này quả thực rất hung hãn',
        '谁要欺负我狼族，哼哼~': 'Kẻ nào dám ức hiếp Lang tộc bọn ta, hừ hừ~',
        '魔族必将崛起！': 'Ma tộc ắt sẽ quật khởi!',
        '人族不过是我等口粮而已。': 'Nhân tộc chẳng qua chỉ là lương thực của chúng ta mà thôi.',
        '这地火龙蛇兽复活起来真费功夫。': 'Hồi sinh con Địa Hỏa Long Xà Thú này thật tốn không ít công phu.',
        '陵回，为了你，与世界为敌又何妨！': 'Lăng Hồi, vì nàng, dẫu đối nghịch với cả thế gian thì đã sao!',
        '仙盟驻地，不得喧哗！': 'Trọng địa Tiên Minh, cấm lớn tiếng ồn ào!',
        '放我出去！': 'Thả ta ra!',
        '此乃我鬼族之地，活人勿扰！': 'Nơi đây là lãnh địa Quỷ tộc ta, người sống chớ quấy rầy!',
        '誓死追随魔主！': 'Thề chết đi theo Ma Chủ!',
        '天地不仁，以万物为刍狗': 'Trời đất bất nhân, coi vạn vật như rơm rác',
        '我的诞生只为毁灭这个世界。': 'Sự ra đời của ta chỉ vì hủy diệt thế giới này.',
        '一分钱一分货，来的都是回头客。': 'Tiền nào của nấy, khách tới đây đều quay lại lần hai.',
        '天怕乌云地怕荒，谁买水货谁遭殃。': 'Trời sợ mây mù đất sợ hoang, ai mua đồ rởm kẻ đó mang họa.',
        '少侠，想买点什么？': 'Thiếu hiệp, ngài muốn mua vật phẩm gì?',
        '少侠请慢走，记得常来看看': 'Thiếu hiệp đi thong thả, nhớ thường xuyên ghé qua thăm quán',
        '嘿，我这里有好多可爱的宠物，来看看吧': 'Này, chỗ ta có rất nhiều linh sủng đáng yêu, mau lại đây xem thử đi',
        '你喜欢什么类型的宠物和坐骑呢？': 'Ngươi thích loại linh thú nuôi và tọa kỵ như thế nào?',
        '你一定要善待你的宠物哦': 'Ngươi nhất định phải đối xử tử tế với linh thú của mình nhé',
        '别人怀宝剑，我有笔如刀。': 'Kẻ khác mang bảo kiếm, ta có bút tựa đao.',
        '万般皆下品，唯有读书高。': 'Vạn ban giai hạ phẩm, duy hữu độc thư cao.',
        '曲终人不见， 江上数峰青。': 'Khúc chung nhân bất kiến, giang thượng sổ phong thanh (Khúc dứt bóng người đâu, trên sông mấy rặng biếc).',
        '不要忘记参加每日的活动哦': 'Đừng quên tham gia các hoạt động mỗi ngày nhé',
        '我云游四方，知晓各种奇闻轶事': 'Ta chu du bốn phương, thông hiểu đủ mọi kỳ văn dị sự',
        '少侠请慢走，有空再找我算上一卦': 'Thiếu hiệp đi thong thả, khi nào rảnh lại tới tìm ta gieo một quẻ',
        '百年恩爱双心结，千里姻缘一线牵': 'Trăm năm ân ái song tâm kết, ngàn dặm nhân duyên một sợi tơ',
        '对月形单望相护，只羡鸳鸯不羡仙': 'Đối nguyệt hình đơn mong che chở, chỉ ước uyên ương chẳng ước tiên',
        '祈福、工资通通归我管': 'Cầu phúc, phát bổng lộc thảy đều do ta quản lý',
        '多吃吃才会更健康': 'Ăn uống đầy đủ mới càng thêm khỏe khoắn',
        '帮会重地，不得喧哗': 'Trọng địa Bang hội, cấm gây ồn ào',
        '众人同心，其利断金。': 'Mọi người đồng lòng, sắc bén chặt đứt vàng (Đồng tâm hiệp lực, việc gì cũng thành).',
        '仙师果然医术高明，待我再去与魔族一战': 'Tiên sư quả nhiên y thuật cao minh, để ta lại đi quyết chiến một trận với Ma tộc',
        '我们要齐心协力，早日重建凌云界': 'Chúng ta phải đồng tâm hiệp lực, sớm ngày tái thiết Lăng Vân Giới'
    }
    dict_map.update(story_dialogues_part6b)

    # 12. Giao diện & Luật chơi giải trí / mini-game (global-metadata.dat)
    dict_map.update({
        '1.娱乐模式：不会消耗什么，也不会获得什么，纯娱乐练习；\n2.道具模式：每次分出胜负需要消耗1个金创药，胜可随机得到800 - 1200的仙币，败也可随机获得400 - 600的仙币，平局不消耗金创药，也不会获得仙币；\n3.限时活动：每天下午4点到8点开放，在活动开放时间内，玩家可参与该模式活动，每个玩家每天可参与10次，胜利后可随机获得2000 - 3000仙币，还有概率获得道具奖励': '1. Chế độ giải trí: Không tiêu hao gì và cũng không nhận được gì, thuần túy luyện tập giải trí;\n2. Chế độ đạo cụ: Mỗi lần phân định thắng phụ tiêu hao 1 Kim Sáng Dược, thắng ngẫu nhiên nhận 800 - 1200 Tiên tệ, thua ngẫu nhiên nhận 400 - 600 Tiên tệ, hòa không tốn dược và không nhận Tiên tệ;\n3. Hoạt động giới hạn giờ: Mở từ 16h đến 20h mỗi ngày, trong thời gian mở hoạt động, người chơi có thể tham gia, mỗi người mỗi ngày được tham gia 10 lần, sau khi thắng ngẫu nhiên nhận 2000 - 3000 Tiên tệ và có tỷ lệ nhận phần thưởng đạo cụ',
        '角色拥有血气，攻击和斗气这3种属性，血气和攻击是随机生成的。每回合可以进行攻击、防御、瓦解、必杀这4种操作。必杀需要70斗气才可以使用，攻击対防御的敌人造成少量伤害，不增加斗气，对方防御反而增加20点斗气；攻击对瓦解的一方造成大量伤害，增加10点斗气；瓦解对防御的一方造成大量的伤害,增加30点斗气；必杀对攻击和瓦解的一方造成大量伤害，対防御的一方造成中等伤害。血气低于0的一方失败。': 'Nhân vật sở hữu 3 thuộc tính: Khí huyết, Tấn công và Đấu khí. Khí huyết và tấn công được sinh ngẫu nhiên. Mỗi hiệp có thể thực hiện 4 loại thao tác: Tấn công, Phòng thủ, Ngói lở (Phá thủ), Tất sát. Tất sát cần 70 đấu khí mới có thể thi triển. Tấn công kẻ địch phòng thủ gây lượng nhỏ sát thương, không tăng đấu khí, phòng thủ của đối phương ngược lại tăng 20 điểm đấu khí; Tấn công phe ngói lở gây lượng lớn sát thương, tăng 10 điểm đấu khí; Ngói lở đối với kẻ phòng thủ gây lượng lớn sát thương, tăng 30 điểm đấu khí; Tất sát gây sát thương cực lớn lên kẻ tấn công hoặc ngói lở, gây sát thương trung bình lên kẻ phòng thủ. Bên nào khí huyết dưới 0 sẽ thất bại.',
        '你很强，我打不过你，你赢了': 'Ngươi rất mạnh, ta đánh không lại ngươi, ngươi thắng rồi',
        '实力也不过如此，你输了': 'Thực lực chẳng qua cũng chỉ đến thế, ngươi thua rồi',
        '五轮过后,平局': 'Sau năm lượt đấu, kết quả hòa',
        '五轮过后，平局': 'Sau năm lượt đấu, kết quả hòa',
        '请选择放生方式：': 'Vui lòng chọn phương thức phóng sinh:',
        '充值转移是专为内测服角色将充值数据转移到新区的一个功能，转移成功后，老区角色将被删除，并且不可找回，可以使用相同的账号下的角色在新区领取这部分充值数据。': 'Chuyển đổi nạp tiền là tính năng chuyển đổi dữ liệu nạp tiền sang máy chủ mới. Sau khi chuyển thành công, nhân vật máy chủ cũ sẽ bị xóa và không thể khôi phục, có thể dùng nhân vật cùng tài khoản ở máy chủ mới để nhận lại phần dữ liệu nạp tiền này.',
        '中国象棋的32个棋子背面朝上随机分布在4乘8格子的棋盘上。\n红黑双方交替轮流行动，可以选择翻开一个背面朝上的棋子，或者移动一个己方的棋子，每个棋子每次只能移动一格。\n按照将/帅>士>相>车>马>兵/卒>将/帅的规则吃子，相同类型的棋子也可以互吃。\n炮可以吃任何棋子，但需要中间间隔一子，除兵/卒外任何棋子也都可以吃炮。\n率先吃掉对方所有棋子的一方获得胜利。': '32 quân Cờ Tướng úp mặt được phân bố ngẫu nhiên trên bàn cờ 4x8 ô.\nHai bên Đỏ Đen luân phiên hành động, có thể chọn lật một quân cờ úp hoặc di chuyển một quân cờ của mình, mỗi quân cờ mỗi lần chỉ được đi một ô.\nĂn quân theo quy tắc: Tướng/Soái > Sĩ > Tượng > Xe > Mã > Tốt/Binh > Tướng/Soái, quân cùng loại cũng có thể ăn nhau.\nPháo có thể ăn bất kỳ quân cờ nào nhưng phải có một quân cờ ở giữa làm ngòi, mọi quân cờ (trừ Tốt/Binh) đều có thể ăn Pháo.\nBên nào ăn hết toàn bộ quân cờ của đối phương trước sẽ giành chiến thắng.',
        '双方交替轮流叫数，如3个2，对方可以选择相信或不信。\n选择相信则需要叫数，叫数的数量不能比对方的低，数量和对方相同时点数必须高于对方。\n选择不信则查看双方6个数字，6个数字中叫数点数是否至少有叫数数量那么多，有则叫数方获胜，质疑方失败，反之质疑方获胜，叫数方失败。\n数字1可以代替任意点数。': 'Hai bên luân phiên gọi điểm số, ví dụ 3 con 2, đối phương có thể chọn tin hoặc không tin.\nNếu chọn tin thì cần gọi tiếp, số lượng gọi không được thấp hơn đối phương, khi số lượng bằng nhau thì điểm số phải cao hơn đối phương.\nNếu chọn không tin thì kiểm tra 6 con số của cả hai bên xem điểm số gọi có đạt đủ số lượng không. Nếu đủ thì bên gọi thắng, bên nghi ngờ thua; ngược lại bên nghi ngờ thắng, bên gọi thua.\nSố 1 có thể thay thế cho bất kỳ điểm số nào.',
        '本地文件出现错误，无法进行更新，请前往官网www.fsscwlkj.com或官方QQ群下载安装完整版': 'Tập tin trên máy xảy ra lỗi, không thể cập nhật. Vui lòng truy cập trang chủ www.fsscwlkj.com hoặc Nhóm QQ chính thức để tải và cài đặt bản đầy đủ.',
        '远程文件错误，暂时无法更新，请联系客服': 'Tập tin từ xa xảy ra lỗi, tạm thời chưa thể cập nhật, vui lòng liên hệ CSKH.',
        '解压资源失败，下滑退出，请检查您的存储空间是否足够，保证存储空间2G以上': 'Giải nén tài nguyên thất bại, vuốt xuống để thoát. Vui lòng kiểm tra dung lượng bộ nhớ trống (yêu cầu trên 2GB).',
        '请横向手持设备， 如您的读屏软件没有自动暂停，请手动暂停您的读屏软件，首次启动，正在解压资源……': 'Vui lòng cầm ngang thiết bị. Nếu trình đọc màn hình không tự tạm dừng, xin hãy tạm dừng thủ công. Lần đầu khởi động, đang giải nén tài nguyên...',
        '首次启动，正在解压资源……': 'Lần đầu khởi động, đang giải nén tài nguyên...',
        '请用三指下滑打开触摸浏览，再进行新手引导': 'Vui lòng dùng 3 ngón vuốt xuống để bật duyệt cảm ứng, sau đó tiếp tục hướng dẫn tân thủ.',
        '角色进入地图进度卡在百分之0等情况可通过此功能解决。如果跨服卡住，返回登录界面后重新登录即可。': 'Tính năng này dùng để xử lý khi tiến độ vào bản đồ bị kẹt ở 0%. Nếu bị kẹt liên server, hãy quay lại giao diện đăng nhập rồi vào lại.',
        '与服务器连接断开，确定要重新连接吗？10秒后将自动重连': 'Đã mất kết nối tới máy chủ, bạn có muốn kết nối lại không? Hệ thống sẽ tự động kết nối lại sau 10 giây.',
        '下载更新包（无法使用在线更新进行安装时可点击此选项通过浏览器下载更新包手动安装）': 'Tải gói cập nhật (khi không thể cập nhật trực tuyến, có thể chọn mục này để tải qua trình duyệt và cài đặt thủ công)',
        '不显示周围玩家，可节省性能, 屏蔽周围玩家无法跟随，适合网络不好时使用': 'Ẩn người chơi xung quanh giúp tăng hiệu năng (không thể dùng tính năng đi theo), thích hợp khi mạng yếu.',
        '设置登录密码并绑定手机号后您可以在任何设备使用手机号或用户名+密码的验证方式登录游戏，您可在首创网络官网www.fsscwlkj.com设置修改用户名': 'Sau khi đặt mật khẩu và liên kết số điện thoại, bạn có thể đăng nhập trên mọi thiết bị bằng số điện thoại hoặc tài khoản + mật khẩu. Bạn có thể đổi tên tài khoản tại trang chủ www.fsscwlkj.com.',
        '请选择视野显示玩家模式，当前模式为<color=red>{0}</color>，屏蔽周围玩家后您可以在网络较差的环境下继续游戏，但是将不能进行组队跟随等操作。': 'Vui lòng chọn chế độ hiển thị người chơi, hiện tại là <color=red>{0}</color>. Khi ẩn người chơi, bạn có thể trải nghiệm mượt hơn lúc mạng yếu nhưng không thể đi theo đội.',
        '欢迎您来到凌云仙旅，如果要进行新手指引请向右切换焦点到确定按钮，按上光标进入，否则按下光标退出。请注意新手请不要在此退出。': 'Chào mừng bạn đến với Lăng Vân Tiên Lữ! Nếu muốn xem hướng dẫn tân thủ, vui lòng chuyển tiêu điểm sang phải đến nút Xác nhận rồi bấm mũi tên Lên để vào, hoặc bấm mũi tên Xuống để thoát (Tân thủ vui lòng không thoát tại đây).',
        '更新失败：资源不匹配，请稍后再试': 'Cập nhật thất bại: Tài nguyên không khớp, vui lòng thử lại sau.',
        '更新失败：资源错误': 'Cập nhật thất bại: Lỗi tài nguyên.',
        '更新失败：': 'Cập nhật thất bại: ',
        '更新完成': 'Cập nhật hoàn tất.',
        '正在下载更新，共': 'Đang tải bản cập nhật, tổng cộng ',
        '正在检查更新': 'Đang kiểm tra cập nhật...',
        '正在检查更新……': 'Đang kiểm tra cập nhật...',
        '正在安装更新': 'Đang cài đặt bản cập nhật...',
        '正在解压文件:>': 'Đang giải nén tập tin: >',
        '检查更新失败：': 'Kiểm tra cập nhật thất bại: ',
        '网络不可用，无法发起连接': 'Mạng không khả dụng, không thể kết nối.',
        '网络连接不成功': 'Kết nối mạng không thành công.',
        '网络连接失败': 'Kết nối mạng thất bại.',
        '网络连接失败：': 'Kết nối mạng thất bại: ',
        '网络错误：': 'Lỗi mạng: ',
        '获取服务器列表失败': 'Lấy danh sách máy chủ thất bại.',
        '获取服务器列表失败，请检查网络连接': 'Lấy danh sách máy chủ thất bại, vui lòng kiểm tra kết nối mạng.',
        '获取版本号失败：': 'Lấy thông tin phiên bản thất bại: ',
        '挂机下线会退出游戏然后持续获得角色经验，是否确定现在挂机下线？': 'Treo máy ngoại tuyến sẽ thoát game và tiếp tục nhận kinh nghiệm nhân vật, bạn có chắc chắn muốn treo máy ngoại tuyến không?',
        '今天累计挂机时间已达上限，是否继续退出游戏？': 'Thời gian treo máy hôm nay đã đạt giới hạn tối đa, bạn vẫn muốn thoát game chứ?',
        '你确定要退出游戏吗?': 'Bạn có chắc chắn muốn thoát game không?',
        '你的账号已在其他设备登录，确定要重新登录吗？': 'Tài khoản của bạn đã đăng nhập ở thiết bị khác, bạn có chắc muốn đăng nhập lại không?',
        '你确定要清除当前账号信息吗': 'Bạn có chắc chắn muốn xóa thông tin tài khoản hiện tại không?',
        '你确定要注销登录吗？': 'Bạn có chắc chắn muốn đăng xuất không?',
        '两次输入密码不一致': 'Mật khẩu nhập hai lần không trùng khớp.',
        '两次输入密码不一致，请检查后重新输入': 'Mật khẩu hai lần không khớp, vui lòng kiểm tra và nhập lại.',
        '清除当前账号密码信息': 'Xóa thông tin mật khẩu tài khoản hiện tại',
        '记住密码': 'Ghi nhớ mật khẩu',
        '记住银行密码': 'Ghi nhớ mật khẩu ngân hàng',
        '设置代理IP': 'Cài đặt IP Proxy',
        '设置密码或手机号成功': 'Thiết lập mật khẩu hoặc số điện thoại thành công',
        '设置登录密码成功': 'Đặt mật khẩu đăng nhập thành công',
        '请先输入银行密码': 'Vui lòng nhập mật khẩu ngân hàng trước',
        '请按下光标退出到主菜单': 'Vui lòng nhấn mũi tên xuống để về Menu chính',
        '请输入新的银行密码': 'Vui lòng nhập mật khẩu ngân hàng mới',
        '请输入银行密码': 'Vui lòng nhập mật khẩu ngân hàng',
        '返回登录': 'Quay lại đăng nhập',
        '返回登录游戏界面': 'Quay lại giao diện đăng nhập game',
        '退出游戏': 'Thoát trò chơi',
        '退出队伍': 'Rời đội',
        '退出观战': 'Thoát quan chiến',
        '重置银行密码': 'Đặt lại mật khẩu ngân hàng',
        '重连': 'Kết nối lại',
        '银行密码': 'Mật khẩu ngân hàng',
        '下半屏上下左右滑切换棋子焦点，上半屏上滑选择棋子/走棋/翻棋，上半屏下滑退出游戏，上半屏左滑朗读当前棋局信息，上半屏右滑重复朗读最近一步走棋信息': 'Nửa dưới màn hình vuốt lên xuống trái phải để đổi tiêu điểm quân cờ; nửa trên vuốt lên để chọn quân/đi cờ/lật cờ, vuốt xuống để thoát trò chơi, vuốt sang trái để đọc thông tin ván cờ, vuốt sang phải để đọc lại nước cờ vừa đi.',
        '\n55级后组成2人以上队伍可进入，每日首次通关后可获得战灵宝箱奖励。': '\nSau cấp 55 lập đội từ 2 người trở lên có thể vào, mỗi ngày vượt ải lần đầu nhận thưởng Rương Chiến Linh.',
        '\n单人副本\n进入等级要求：10': '\nPhụ bản đơn nhân\nYêu cầu cấp độ vào: 10',
        '\n建议5人组队，至少2人组队\n进入等级要求：40': '\nKhuyên dùng đội 5 người, tối thiểu 2 người\nYêu cầu cấp độ vào: 40',
        '\n建议5人组队，至少2人组队\n进入等级要求：45': '\nKhuyên dùng đội 5 người, tối thiểu 2 người\nYêu cầu cấp độ vào: 45',
        '\n建议5人组队，至少3人组队\n进入等级要求：90': '\nKhuyên dùng đội 5 người, tối thiểu 3 người\nYêu cầu cấp độ vào: 90',
        '\n需要2人组队\n进入等级要求：20': '\nYêu cầu đội 2 người\nYêu cầu cấp độ vào: 20',
        '70级后前往无瑕城武曲星君处可开启命魂': 'Sau cấp 70 tới gặp Vũ Khúc Tinh Quân tại Vô Hà Thành để mở Mệnh Hồn',
        ' 坐骑属性\n 移动速度：{0}\n 增加灵力：{1}\n 增加血气上限：{2}\n 增加真气上限：{3}\n 增加速度：{4}\n 增加闪避：{5}\n 增加命中：{6}\n 增加暴击概率：{7}\n \n 五行属性\n 金系强化：{8}\n 木系强化：{9}\n 水系强化：{10}\n 火系强化：{11}\n 土系强化：{12}\n 气魄：{13}': ' Thuộc tính Tọa kỵ\n Tốc độ di chuyển: {0}\n Tăng linh lực: {1}\n Tăng giới hạn khí huyết: {2}\n Tăng giới hạn chân khí: {3}\n Tăng tốc độ: {4}\n Tăng né tránh: {5}\n Tăng chính xác: {6}\n Tăng tỷ lệ bạo kích: {7}\n \n Thuộc tính Ngũ hành\n Cường hóa hệ Kim: {8}\n Cường hóa hệ Mộc: {9}\n Cường hóa hệ Thủy: {10}\n Cường hóa hệ Hỏa: {11}\n Cường hóa hệ Thổ: {12}\n Khí phách: {13}',
        '{0}你的血气<color=red>{1}</color>攻击<color=green>{2}</color>斗气<color=yellow>{3}</color>\n铁匠血气<color=red>{4}</color>攻击<color=green>{5}</color>斗气<color=yellow>{6}</color>\n<color=green>你很强，我打不过你，你赢了</color>': '{0} Khí huyết của ngươi <color=red>{1}</color> Tấn công <color=green>{2}</color> Đấu khí <color=yellow>{3}</color>\nKhí huyết thợ rèn <color=red>{4}</color> Tấn công <color=green>{5}</color> Đấu khí <color=yellow>{6}</color>\n<color=green>Ngươi rất mạnh, ta đánh không lại ngươi, ngươi thắng rồi</color>',
        '{0}你的血气<color=red>{1}</color>攻击<color=green>{2}</color>斗气<color=yellow>{3}</color>\n铁匠血气<color=red>{4}</color>攻击<color=green>{5}</color>斗气<color=yellow>{6}</color>\n<color=red>实力也不过如此，你输了</color>': '{0} Khí huyết của ngươi <color=red>{1}</color> Tấn công <color=green>{2}</color> Đấu khí <color=yellow>{3}</color>\nKhí huyết thợ rèn <color=red>{4}</color> Tấn công <color=green>{5}</color> Đấu khí <color=yellow>{6}</color>\n<color=red>Thực lực chẳng qua cũng chỉ đến thế, ngươi thua rồi</color>',
        '{0}你的血气<color=red>{1}</color>攻击<color=green>{2}</color>斗气<color=yellow>{3}</color>\n铁匠血气<color=red>{4}</color>攻击<color=green>{5}</color>斗气<color=yellow>{6}</color>\n请选择操作': '{0} Khí huyết của ngươi <color=red>{1}</color> Tấn công <color=green>{2}</color> Đấu khí <color=yellow>{3}</color>\nKhí huyết thợ rèn <color=red>{4}</color> Tấn công <color=green>{5}</color> Đấu khí <color=yellow>{6}</color>\nVui lòng chọn thao tác'
    })

    # 12.1. Bản dịch chuẩn Tiên Hiệp & Tính năng mới v367, Linh thú, Hoạt động
    dict_map.update({
        # Thuật ngữ & Kinh mạch v367
        'Baihui': 'Bách Hội',
        'Shenting': 'Thần Đình',
        'Fengfu': 'Phong Phủ',
        'Lingtai': 'Linh Đài',
        'Shendao': 'Thần Đạo',
        'Zhiyang': 'Chí Dương',
        'Mingmen': 'Mệnh Môn',
        'Yaoyu': 'Yêu Du',
        'Changqiang': 'Trường Cường',
        'Huiyin': 'Hội Âm',
        'Qugu': 'Khúc Cốt',
        'Guanyuan': 'Quan Nguyên',
        'Qihai': 'Khí Hải',
        'Shimen': 'Thạch Môn',
        'Juque': 'Cự Khuyết',
        'Danzhong': 'Đản Trung',
        'Zigong': 'Tử Cung',
        'Xuanji': 'Tuyền Cơ',
        'Tiantu': 'Thiên Đột',
        'Yangguan': 'Dương Quan',
        'Immortal Coin is less than {1}, currently have {0}': 'Tiên tệ ít hơn {1}, hiện có {0}',
        'Start lottery': 'Bắt đầu quay thưởng',
        # Linh thú & Tọa kỵ
        '如意灵猴': 'Như Ý Linh Hầu',
        '蟹将军': 'Tạ Tướng Quân',
        '疾风狼': 'Tật Phong Lang',
        '豪猪': 'Hào Trư',
        '树人': 'Thụ Nhân',
        '猫贼': 'Miêu Tặc',
        '小松鼠': 'Tiểu Tùng Thử',
        '小犀牛': 'Tiểu Tê Ngưu',
        '牛战士': 'Ngưu Chiến Sĩ',
        '变异如意灵猴': 'Như Ý Linh Hầu Biến Dị',
        '变异蟹将军': 'Tạ Tướng Quân Biến Dị',
        '变异疾风狼': 'Tật Phong Lang Biến Dị',
        '变异豪猪': 'Hào Trư Biến Dị',
        '变异树人': 'Thụ Nhân Biến Dị',
        '变异猫贼': 'Miêu Tặc Biến Dị',
        '珍兽·吉祥虎': 'Trân Thú · Cát Tường Hổ',
        '珍兽·白猴王': 'Trân Thú · Bạch Hầu Vương',
        '珍兽·玲珑狐': 'Trân Thú · Linh Lung Hồ',
        '仙兽·大熊猫': 'Tiên Thú · Đại Hùng Miêu',
        '精灵·小双': 'Tinh Linh · Tiểu Song',
        '仙兽·小松鼠': 'Tiên Thú · Tiểu Tùng Thử',
        '神兽·火猫': 'Thần Thú · Hỏa Miêu',
        '神兽·小犀牛': 'Thần Thú · Tiểu Tê Ngưu',
        '精灵·小欣': 'Tinh Linh · Tiểu Hân',
        '精灵·小凤': 'Tinh Linh · Tiểu Phượng',
        '九霄': 'Cửu Tiêu',
        '轻羽': 'Khinh Vũ',
        '新手赠送、使用50个宠物之灵在仙兽使者处兑换': 'Tân thủ tặng thưởng, dùng 50 Sủng Vật Chi Linh đổi tại Tiên Thú Sứ Giả',
        '使用50个宠物之灵在仙兽使者处兑换': 'Dùng 50 Sủng Vật Chi Linh đổi tại Tiên Thú Sứ Giả',
        '对如意灵猴还童有概率获得': 'Hoàn đồng Như Ý Linh Hầu có tỷ lệ nhận được',
        '对蟹将军还童有概率获得': 'Hoàn đồng Tạ Tướng Quân có tỷ lệ nhận được',
        '对疾风狼还童有概率获得': 'Hoàn đồng Tật Phong Lang có tỷ lệ nhận được',
        '对豪猪还童有概率获得': 'Hoàn đồng Hào Trư có tỷ lệ nhận được',
        '对树人还童有概率获得': 'Hoàn đồng Thụ Nhân có tỷ lệ nhận được',
        '使用50个珍兽之灵在仙兽使者处兑换': 'Dùng 50 Trân Thú Chi Linh đổi tại Tiên Thú Sứ Giả',
        '使用50个仙兽之灵在仙兽使者处兑换': 'Dùng 50 Tiên Thú Chi Linh đổi tại Tiên Thú Sứ Giả',
        '总累计充值金额达到5000元可在福利界面累计充值奖励中领取': 'Tổng nạp tích lũy đạt 5000 tệ có thể nhận trong giao diện Phúc Lợi nạp tích lũy',
        '限时累计充值活动中累计充值达到一定金额时可领取': 'Trong hoạt động nạp tích lũy có hạn, nạp đạt mốc quy định có thể nhận',
        '每周六拍卖行竞拍获得': 'Đấu giá tại Nhà Đấu Giá mỗi thứ Bảy nhận được',
        '每周日拍卖行竞拍获得': 'Đấu giá tại Nhà Đấu Giá mỗi Chủ Nhật nhận được',
        '每周五拍卖行竞拍获得': 'Đấu giá tại Nhà Đấu Giá mỗi thứ Sáu nhận được',
        '商城购买、月光宝盒、充值活动': 'Mua trong Thương Thành, Hộp Ánh Trăng, hoạt động nạp',
        # Hoạt động & Nhiệm vụ
        '活动时间内完成师门任务将会获得双倍奖励': 'Trong thời gian hoạt động, hoàn thành nhiệm vụ Sư môn sẽ nhận gấp đôi phần thưởng',
        '活动时间内完成宝图任务将会获得双倍奖励': 'Trong thời gian hoạt động, hoàn thành nhiệm vụ Tàng Bảo Đồ sẽ nhận gấp đôi phần thưởng',
        '活动时间内完成驱魔任务将会获得双倍奖励': 'Trong thời gian hoạt động, hoàn thành nhiệm vụ Trừ Ma sẽ nhận gấp đôi phần thưởng',
        '活动时间内进行封妖战斗将会获得双倍奖励': 'Trong thời gian hoạt động, tham gia chiến đấu Phong Yêu sẽ nhận gấp đôi phần thưởng',
        '活动时间内击杀虚空恶魔将会获得双倍奖励': 'Trong thời gian hoạt động, tiêu diệt Hư Không Ác Ma sẽ nhận gấp đôi phần thưởng',
        '活动时间内击杀虚空之主将会获得双倍奖励': 'Trong thời gian hoạt động, tiêu diệt Hư Không Chi Chủ sẽ nhận gấp đôi phần thưởng',
        '活动时间内每日首次成功帮惊鸿岭无名寻找到五行精元可获得奖励': 'Trong thời gian hoạt động, mỗi ngày lần đầu giúp Vô Danh ở Kinh Hồng Lĩnh tìm Ngũ Hành Tinh Nguyên sẽ nhận phần thưởng',
        '活动时间内进行击杀妖魔首领将会获得双倍奖励': 'Trong thời gian hoạt động, tiêu diệt Yêu Ma Thủ Lĩnh sẽ nhận gấp đôi phần thưởng',
        '活动时间内每日首次赢得行酒令道具模式胜利可额外获得奖励': 'Trong thời gian hoạt động, mỗi ngày lần đầu thắng đạo cụ Hành Tửu Lệnh sẽ nhận thêm phần thưởng',
        '活动时间内每日参与熊猫进化论首次进化到6星熊猫可获得奖励': 'Trong thời gian hoạt động, mỗi ngày lần đầu tiến hóa thành Gấu Trúc 6 sao sẽ nhận phần thưởng',
        '活动时间内累计充值满足下列额度': 'Trong thời gian hoạt động, tích lũy nạp đạt các mức sau',
        '即可额外获得对应奖励': 'sẽ nhận thêm phần thưởng tương ứng',
        '奖励通过邮件发送': 'phần thưởng được gửi qua Thư',
        # Câu thoại tương tác & Cảnh báo game
        '当前境界已达服务器上限，当前功德已超过提升境界功德{0}': 'Cảnh giới hiện tại đã đạt giới hạn máy chủ, công đức hiện tại đã vượt mức công đức đột phá {0}',
        '当前等级已达服务器上限，当前经验已超过升级经验{0}': 'Cấp độ hiện tại đã đạt giới hạn máy chủ, kinh nghiệm hiện tại đã vượt mức thăng cấp {0}',
        '休息状态无法使用技能，但可以使用道具或召唤宠物，你确定要继续无效操作吗？': 'Trạng thái nghỉ ngơi không thể dùng kỹ năng, nhưng có thể dùng đạo cụ hoặc triệu hoán linh thú, bạn có chắc muốn thao tác không?',
        '休息状态无法使用特技，但可以使用道具或召唤宠物，你确定要继续无效操作吗？': 'Trạng thái nghỉ ngơi không thể dùng đặc kỹ, nhưng có thể dùng đạo cụ hoặc triệu hoán linh thú, bạn có chắc muốn thao tác không?',
        '休息状态无法保护，但可以使用道具或召唤宠物，你确定要继续无效操作吗？': 'Trạng thái nghỉ ngơi không thể bảo hộ, nhưng có thể dùng đạo cụ hoặc triệu hoán linh thú, bạn có chắc muốn thao tác không?',
        '休息状态无法防御，但可以使用道具或召唤宠物，你确定要继续无效操作吗？': 'Trạng thái nghỉ ngơi không thể phòng thủ, nhưng có thể dùng đạo cụ hoặc triệu hoán linh thú, bạn có chắc muốn thao tác không?',
        '你不是棋桌的主人，不能进行游戏': 'Bạn không phải chủ bàn cờ, không thể tham gia ván đấu',
        '你不是棋桌的主人，不能邀请': 'Bạn không phải chủ bàn cờ, không thể mời người chơi khác',
        '你不是酒桌的主人，不能进行游戏': 'Bạn không phải chủ bàn rượu, không thể tham gia ván đấu',
        '你不是酒桌的主人，不能邀请': 'Bạn không phải chủ bàn rượu, không thể mời người chơi khác',
        '你可以帮我寻找五行精元吗？': 'Đạo hữu có thể giúp ta tìm Ngũ Hành Tinh Nguyên không?',
        '仙石只能通过充值获得，仙石可在商城仙石商店购买游戏道具': 'Tiên thạch chỉ có thể nhận qua nạp, dùng Tiên thạch để mua đạo cụ trong Tiệm Tiên Thạch',
        '仙石成功，请在邮件领取仙石': 'Nhận Tiên thạch thành công, vui lòng kiểm tra hộp Thư',
        '价格最小为100，请输入正确的价格': 'Giá tối thiểu là 100, vui lòng nhập giá hợp lệ',
        '从第几个字符开始遮挡，填0或不填则不遮挡': 'Bắt đầu che từ ký tự thứ mấy, điền 0 hoặc bỏ trống thì không che',
        '一级活跃度奖励，已经领取': 'Phần thưởng độ sôi nổi cấp 1, đã nhận',
        '一级活跃度奖励，点击领取，领取可随机获得1个宝石': 'Phần thưởng độ sôi nổi cấp 1, nhấn để nhận, nhận ngẫu nhiên được 1 Bảo thạch',
        '一级活跃度奖励，领取需要30活跃度，领取可随机获得1个宝石': 'Phần thưởng độ sôi nổi cấp 1, cần 30 độ sôi nổi, nhận ngẫu nhiên được 1 Bảo thạch',
        '二级活跃度奖励，已经领取': 'Phần thưởng độ sôi nổi cấp 2, đã nhận',
        '二级活跃度奖励，点击领取，领取可获得1个修炼丹，飞升后可额外获得100活力': 'Phần thưởng độ sôi nổi cấp 2, nhấn để nhận, nhận 1 Tu Luyện Đan, sau khi phi thăng nhận thêm 100 Hoạt lực',
        '二级活跃度奖励，领取需要60活跃度，领取可获得1个修炼丹，飞升后可额外获得100活力': 'Phần thưởng độ sôi nổi cấp 2, cần 60 độ sôi nổi, nhận 1 Tu Luyện Đan, sau khi phi thăng nhận thêm 100 Hoạt lực',
        '三级活跃度奖励，已经领取': 'Phần thưởng độ sôi nổi cấp 3, đã nhận',
        '三级活跃度奖励，点击领取，领取可获得1个角色经验心得': 'Phần thưởng độ sôi nổi cấp 3, nhấn để nhận, nhận 1 Tâm Đắc Kinh Nghiệm Nhân Vật',
        '三级活跃度奖励，领取需要90活跃度，领取可获得1个角色经验心得': 'Phần thưởng độ sôi nổi cấp 3, cần 90 độ sôi nổi, nhận 1 Tâm Đắc Kinh Nghiệm Nhân Vật',
        '四级活跃度奖励，已经领取': 'Phần thưởng độ sôi nổi cấp 4, đã nhận',
        '四级活跃度奖励，点击领取，领取可获得2个落雪之卷': 'Phần thưởng độ sôi nổi cấp 4, nhấn để nhận, nhận 2 Lạc Tuyết Chi Quyển',
        '四级活跃度奖励，领取需要120活跃度，领取可获得2个落雪之卷': 'Phần thưởng độ sôi nổi cấp 4, cần 120 độ sôi nổi, nhận 2 Lạc Tuyết Chi Quyển',
        '一键吞噬将会自动选取1级0经验的C品和B品战灵进行吞噬，每次最多吞噬20个战灵，你确定要继续吗？': 'Nuốt nhanh sẽ tự động chọn Chiến Linh phẩm C và phẩm B cấp 1 (0 kinh nghiệm) để nuốt, mỗi lần tối đa 20 Chiến Linh, bạn có chắc muốn tiếp tục không?',
        '一键施水成功，共对{0}个田园施水，获得{1}家园经验': 'Tưới nước nhanh thành công, đã tưới {0} mảnh điền viên, nhận {1} kinh nghiệm Gia Viên',
        '一键铲除成功，共对{0}个田园铲除，获得{1}家园经验': 'Nhổ cây nhanh thành công, đã nhổ {0} mảnh điền viên, nhận {1} kinh nghiệm Gia Viên',
        '上阵战灵会占用统御度，统御度不够则无法上阵战灵': 'Chiến Linh xuất trận sẽ chiếm điểm Thống Ngự, Thống Ngự không đủ sẽ không thể xuất trận',
        '上滑增加数量，下滑减少数量': 'Vuốt lên tăng số lượng, vuốt xuống giảm số lượng',
        '今日开启修炼宝箱数量{0}，使用修炼丹获得额外加成数量{1}': 'Hôm nay đã mở {0} Rương Tu Luyện, dùng Tu Luyện Đan nhận thêm cộng hưởng {1}',
        '今日提交次数已达上限，请明天再来': 'Số lượt nộp hôm nay đã đạt giới hạn, vui lòng quay lại vào ngày mai',
        '今天积累仙池修炼时间：{0}': 'Thời gian tu luyện Tiên Trì tích lũy hôm nay: {0}',
        '今日已增加{0}点胜利场次进度，上限10': 'Hôm nay đã tăng {0} điểm tiến độ trận thắng, giới hạn 10',
        '举报成功，感谢您的反馈': 'Tố cáo thành công, cảm ơn phản hồi của bạn',
        '五行转换功能会将你的所有增加五行强化属性的命魂和命魂碎片互相转换类型，转换需要100仙石，请选择你要转换的五行强化属性': 'Tính năng Chuyển đổi Ngũ Hành sẽ chuyển đổi tương ứng tất cả Mệnh Hồn và Mảnh Mệnh Hồn tăng thuộc tính Cường hóa Ngũ Hành, tốn 100 Tiên thạch. Vui lòng chọn loại thuộc tính muốn chuyển đổi',
        '交换子女初始资质需要1个子女换骨丹（仙石商店购买获得），交换后当前资质不会变化，重置资质时将按照交换后的初始资质来生成当前资质，请选择要交换的资质': 'Đổi tư chất ban đầu của Con cái cần 1 Đan Hoán Cốt Con Cái (mua tại Tiệm Tiên Thạch), sau khi đổi tư chất hiện tại không đổi, khi đặt lại tư chất sẽ căn cứ vào tư chất ban đầu mới để sinh ngẫu nhiên. Vui lòng chọn tư chất muốn đổi'
    })

    # 13. Tự động trích xuất và chuyển ngữ toàn bộ các bảng dữ liệu game (Toàn bộ 865 lời thoại, 413 Buff, Hoạt động, Câu đố, Metadata)
    try:
        def read_7bit_str(data, offset):
            if offset >= len(data): return '', offset
            length, shift = 0, 0
            while True:
                b = data[offset]; offset += 1; length |= (b & 0x7f) << shift
                if (b & 0x80) == 0: break
                shift += 7
            s = data[offset:offset+length].decode('utf-8', errors='ignore')
            return s, offset + length

        def tr_clause(cl):
            res = []; i = 0; n = len(cl); last = False
            while i < n:
                c = cl[i]
                if c in ' \t\r\n': i += 1; continue
                ml = min(50, n - i); matched = False
                for l in range(ml, 0, -1):
                    sub = cl[i:i+l]
                    if sub in dict_map:
                        v = dict_map[sub]
                        if v:
                            if last: res.append(' ')
                            res.append(v)
                            last = True
                        i += l; matched = True; break
                if not matched:
                    res.append(c); i += 1; last = False
            s = ''.join(res)
            return re.sub(r'\\s+', ' ', s).strip()

        def clean_vietnamese_sentence(s):
            # Tỷ lệ & phần trăm
            s = re.sub(r'phần trăm ([0-9]+)', r'\1%', s)
            s = re.sub(r'phần trăm ba mươi', '30%', s)
            s = re.sub(r'phần trăm hai mươi', '20%', s)
            s = re.sub(r'phần trăm mười', '10%', s)
            s = re.sub(r'phần trăm bốn mươi', '40%', s)
            s = re.sub(r'phần trăm năm mươi', '50%', s)
            s = re.sub(r'phần trăm sáu mươi', '60%', s)
            s = re.sub(r'phần trăm bảy mươi', '70%', s)
            s = re.sub(r'phần trăm tám mươi', '80%', s)
            s = re.sub(r'phần trăm chín mươi', '90%', s)
            s = re.sub(r'phần trăm một trăm', '100%', s)
            # Khử triệt để văn convert thô & chuẩn hóa Tiên Hiệp tự nhiên
            s = re.sub(r'\b(phía chính phủ trò chơi|chính phủ trò chơi)\b', 'Ban điều hành game', s, flags=re.IGNORECASE)
            s = re.sub(r'\b(phía chính phủ|chính phủ)\b', 'Ban điều hành', s, flags=re.IGNORECASE)
            s = re.sub(r'\b(bản địa tập tin|tập tin bản địa)\b', 'tập tin trên máy', s, flags=re.IGNORECASE)
            s = re.sub(r'\b(văn kiện xuất hiện sai lầm|xuất hiện sai lầm văn kiện)\b', 'tập tin xảy ra lỗi', s, flags=re.IGNORECASE)
            s = re.sub(r'\b(xuất hiện sai lầm)\b', 'xảy ra lỗi', s, flags=re.IGNORECASE)
            s = re.sub(r'\b(văn kiện)\b', 'tập tin', s, flags=re.IGNORECASE)
            s = re.sub(r'\b(không cách nào tiến hành đổi mới|không thể tiến hành đổi mới)\b', 'không thể cập nhật', s, flags=re.IGNORECASE)
            s = re.sub(r'\b(không cách nào|không có cách nào)\b', 'không thể', s, flags=re.IGNORECASE)
            s = re.sub(r'\b(tiến hành đổi mới)\b', 'cập nhật', s, flags=re.IGNORECASE)
            s = re.sub(r'\b(đổi mới)\b', 'cập nhật', s, flags=re.IGNORECASE)
            s = re.sub(r'\b(tiến hành cập nhật)\b', 'cập nhật', s, flags=re.IGNORECASE)
            s = re.sub(r'\b(mời đi đến)\b', 'vui lòng đến', s, flags=re.IGNORECASE)
            s = re.sub(r'\b(đón đỡ)\b', 'đỡ đòn', s, flags=re.IGNORECASE)
            s = re.sub(r'\b(trúng đích)\b', 'chính xác', s, flags=re.IGNORECASE)
            s = re.sub(r'\b(sư môn nhiệm vụ)\b', 'nhiệm vụ Sư môn', s, flags=re.IGNORECASE)
            s = re.sub(r'\b(chủ tuyến nhiệm vụ)\b', 'nhiệm vụ cốt truyện', s, flags=re.IGNORECASE)
            s = re.sub(r'\b(chi tuyến nhiệm vụ)\b', 'nhiệm vụ phụ', s, flags=re.IGNORECASE)
            s = re.sub(r'\b(hàng ngày nhiệm vụ)\b', 'nhiệm vụ hằng ngày', s, flags=re.IGNORECASE)
            s = re.sub(r'\b(bang phái nhiệm vụ)\b', 'nhiệm vụ Bang', s, flags=re.IGNORECASE)
            s = re.sub(r'\b(cao cấp đan dược)\b', 'đan dược cao cấp', s, flags=re.IGNORECASE)
            s = re.sub(r'\b(sơ cấp đan dược)\b', 'đan dược sơ cấp', s, flags=re.IGNORECASE)
            s = re.sub(r'\b(trung cấp đan dược)\b', 'đan dược trung cấp', s, flags=re.IGNORECASE)
            s = re.sub(r'\b(cực phẩm đan dược)\b', 'đan dược cực phẩm', s, flags=re.IGNORECASE)
            s = re.sub(r'\b(cao cấp trang bị)\b', 'trang bị cao cấp', s, flags=re.IGNORECASE)
            s = re.sub(r'\b(sơ cấp trang bị)\b', 'trang bị sơ cấp', s, flags=re.IGNORECASE)
            s = re.sub(r'\b(truyền thuyết trang bị)\b', 'trang bị truyền thuyết', s, flags=re.IGNORECASE)
            s = re.sub(r'\bchiến đấu qua trình bên trong\b', 'Trong quá trình chiến đấu', s, flags=re.IGNORECASE)
            s = re.sub(r'\bmỗi lần hợp\b', 'mỗi hiệp', s, flags=re.IGNORECASE)
            s = re.sub(r'\bkhôi phục tự thân\b', 'hồi phục bản thân', s, flags=re.IGNORECASE)
            s = re.sub(r'\bchân khí giá trị\b', 'chân khí', s, flags=re.IGNORECASE)
            s = re.sub(r'\bkhí huyết giá trị\b', 'khí huyết', s, flags=re.IGNORECASE)
            s = re.sub(r'\bmáu khí\b', 'khí huyết', s, flags=re.IGNORECASE)
            s = re.sub(r'\bnhận sát thương thường có\b', 'Khi chịu sát thương có', s, flags=re.IGNORECASE)
            s = re.sub(r'\blàm sát thương biến thành\b', 'khiến sát thương giảm về', s, flags=re.IGNORECASE)
            s = re.sub(r'\bthú cưng lúc công kích\b', 'Khi linh thú tấn công', s, flags=re.IGNORECASE)
            s = re.sub(r'\bhấp thụ đối phương chỗ mất máu lượng\b', 'hút lượng máu tổn thất của địch', s, flags=re.IGNORECASE)
            s = re.sub(r'\btự thân HP\b', 'cho bản thân', s, flags=re.IGNORECASE)
            s = re.sub(r'\bnhất định chí mạng\b', 'chắc chắn bạo kích', s, flags=re.IGNORECASE)
            s = re.sub(r'\bsau khi chết hiệp mạt đầy máu khí phục sinh\b', 'Sau khi tử vong, cuối hiệp hồi sinh đầy khí huyết', s, flags=re.IGNORECASE)
            s = re.sub(r'\bsự kiện thời gian bên trong tính gộp lại nạp tiền thỏa mãn dưới đây hạn mức\b', 'Trong thời gian hoạt động, tích lũy nạp đạt các mức sau', s, flags=re.IGNORECASE)
            s = re.sub(r'\bhiện tại cảnh giới đã đạt máy chủ tối đa\b', 'Cảnh giới hiện tại đã đạt giới hạn máy chủ', s, flags=re.IGNORECASE)
            s = re.sub(r'\bhiện tại cấp độ đã đạt máy chủ tối đa\b', 'Cấp độ hiện tại đã đạt giới hạn máy chủ', s, flags=re.IGNORECASE)
            s = re.sub(r'\bđã vượt qua tăng lên cảnh giới công đức\b', 'đã vượt mức công đức đột phá cảnh giới', s, flags=re.IGNORECASE)
            s = re.sub(r'\bđã vượt qua nâng cấp kinh nghiệm\b', 'đã vượt mức kinh nghiệm thăng cấp', s, flags=re.IGNORECASE)
            s = re.sub(r'\btấn công tăng lên\b', 'tấn công tăng', s, flags=re.IGNORECASE)
            s = re.sub(r'\bphòng thủ tăng lên\b', 'phòng thủ tăng', s, flags=re.IGNORECASE)
            s = re.sub(r'\bthú cưng\b', 'linh thú', s, flags=re.IGNORECASE)
            s = re.sub(r'\s*([,!?.;:])\s*', r'\1 ', s)
            s = re.sub(r'([.!?])\s*,\s*', r'\1 ', s)
            s = re.sub(r',\s*$', '', s)
            return re.sub(r'\s+', ' ', s).strip()

        def tr_sentence(s):
            parts = re.split(r'([，、。！？；\n])', s)
            out = []
            for p in parts:
                if not p: continue
                if p in '，、': out.append(', ')
                elif p in '。；': out.append('. ')
                elif p in '！': out.append('! ')
                elif p in '？': out.append('? ')
                elif p == '\n': out.append('\n')
                elif p.strip(): out.append(tr_clause(p.strip()))
            res = ''.join(out).strip()
            res = re.sub(r'([.!?])\s*,\s*', r'\1 ', res)
            res = re.sub(r',\s*$', '', res)
            return clean_vietnamese_sentence(res)

        with zipfile.ZipFile(INPUT_APK, 'r') as z:
            # 13.1. Toàn bộ 865 lời thoại trong NpcDialogue.bytes
            if 'assets/Tables/NpcDialogue.bytes' in z.namelist():
                raw_npc = lzma.decompress(z.read('assets/Tables/NpcDialogue.bytes'))
                cnt_npc = struct.unpack('<I', raw_npc[:4])[0]; o_n = 4
                for _ in range(cnt_npc):
                    rid = struct.unpack('<i', raw_npc[o_n:o_n+4])[0]; o_n += 4
                    r, o_n = read_7bit_str(raw_npc, o_n); dia, o_n = read_7bit_str(raw_npc, o_n)
                    _, o_n = read_7bit_str(raw_npc, o_n); _, o_n = read_7bit_str(raw_npc, o_n); o_n += 1
                    er, o_n = read_7bit_str(raw_npc, o_n); ed, o_n = read_7bit_str(raw_npc, o_n)
                    if dia:
                        if dia not in dict_map:
                            dict_map[dia] = tr_sentence(dia)
                        if r and r != 'r':
                            tr_r = role_translations.get(r, tr_clause(r))
                            dict_map[f"{r}：{dia}"] = f"{tr_r}: {dict_map[dia]}"
                            dict_map[f"{r}:{dia}"] = f"{tr_r}: {dict_map[dia]}"

            # 13.2. Toàn bộ 413 Buff trong Buff.bytes
            if 'assets/Tables/Buff.bytes' in z.namelist():
                raw_bf = lzma.decompress(z.read('assets/Tables/Buff.bytes'))
                cnt_bf = struct.unpack('<I', raw_bf[:4])[0]; o_b = 4
                for _ in range(cnt_bf):
                    if o_b + 2 > len(raw_bf): break
                    bid = struct.unpack('<H', raw_bf[o_b:o_b+2])[0]; o_b += 2
                    bname, o_b = read_7bit_str(raw_bf, o_b); bdesc, o_b = read_7bit_str(raw_bf, o_b)
                    en_bname, o_b = read_7bit_str(raw_bf, o_b); en_bdesc, o_b = read_7bit_str(raw_bf, o_b)
                    o_b += 4
                    if bname and bname not in dict_map:
                        dict_map[bname] = tr_clause(bname)
                    if bdesc and bdesc not in dict_map:
                        dict_map[bdesc] = tr_sentence(bdesc)

            # 13.3. LimitTimeActivity và CoupleQuestion
            if 'assets/Tables/LimitTimeActivity.bytes' in z.namelist():
                raw_act = lzma.decompress(z.read('assets/Tables/LimitTimeActivity.bytes'))
                for s in re.findall(r'[\u4e00-\u9fa5]{4,}', raw_act.decode('utf-8', 'ignore')):
                    if s not in dict_map:
                        dict_map[s] = tr_sentence(s)
            if 'assets/Tables/CoupleQuestion.bytes' in z.namelist():
                raw_cq = lzma.decompress(z.read('assets/Tables/CoupleQuestion.bytes'))
                for s in re.findall(r'[\u4e00-\u9fa5]{3,}', raw_cq.decode('utf-8', 'ignore')):
                    if s not in dict_map:
                        dict_map[s] = tr_sentence(s)

            # 13.4. Toàn bộ câu và đoạn văn dài trong global-metadata.dat
            meta = z.read('assets/bin/Data/Managed/Metadata/global-metadata.dat')
            header = struct.unpack('<IIIIII', meta[:24])
            str_lit_off, str_lit_size, data_off, data_size = header[2], header[3], header[4], header[5]
            count = str_lit_size // 8
            for i in range(count):
                length, offset = struct.unpack('<II', meta[str_lit_off + i*8 : str_lit_off + (i+1)*8])
                s = meta[data_off + offset : data_off + offset + length].decode('utf-8', errors='ignore')
                if any('\u4e00' <= c <= '\u9fa5' for c in s) and (any(p in s for p in ['。', '！', '？', '\n', '，']) or len(s) >= 10):
                    if not s.startswith('0:') and not s.startswith(':;A') and len(s) < 500:
                        if s not in dict_map:
                            dict_map[s] = tr_sentence(s)
    except Exception as e:
        print("Lưu ý khi trích xuất bảng dữ liệu:", e)

    # 14. Bổ sung các tính năng và giao diện mới của bản v368 (Chợ bày sạp, Ký gửi, Thăng cấp tâm pháp)
    dict_map.update({
        '一键升级已选中的心法': 'Tăng cấp nhanh tâm pháp đã chọn',
        '一键升级心法': 'Tăng cấp nhanh tâm pháp',
        '今日寄售物品数量已达上限': 'Hôm nay số lượng vật phẩm ký gửi đã đạt giới hạn',
        '今日已寄售物品数量：{0}/10': 'Số vật phẩm đã ký gửi hôm nay: {0}/10',
        '今日还可寄售物品数量：{0}': 'Hôm nay còn có thể ký gửi: {0} vật phẩm',
        '升级需要仙币：{0}\n当前拥有仙币：{1}': 'Tăng cấp cần Tiên Tệ: {0}\nHiện có Tiên Tệ: {1}',
        '摆摊': 'Mở sạp',
        '摊位占用：{0}/{1}': 'Sạp hàng đã dùng: {0}/{1}',
        '正在出售物品': 'Vật phẩm đang bán',
        '物品': 'Vật phẩm',
        '逛摊': 'Xem sạp hàng',
        '，总摊位': ', tổng sạp hàng ',
        '，每日可寄售物品数量': ', số vật phẩm có thể ký gửi mỗi ngày ',
        '，点击增加摊位': ', nhấp để mở thêm sạp hàng.',
        'Manage your stalls': 'Quản lý sạp hàng',
        'My selling': 'Vật phẩm đang bán',
        'Number of consignment items for today: {0} / 10': 'Số vật phẩm đã ký gửi hôm nay: {0}/10',
        'Number of occupied stalls: {0} / {1}': 'Sạp hàng đã dùng: {0}/{1}',
        'One-Click Upgrade Inner Force': 'Tăng cấp nhanh tâm pháp',
        'One-Click Upgrade selected inner force': 'Tăng cấp nhanh tâm pháp đã chọn',
        'Strolling through stalls': 'Dạo xem các sạp hàng',
        'The number of items that can still be consigned for sale today: {0}': 'Hôm nay còn có thể ký gửi: {0} vật phẩm',
        "Today's consignment items limit reached": 'Hôm nay số lượng vật phẩm ký gửi đã đạt giới hạn',
        'Upgrade requires Immortal Coins: {0}\nCurrent Immortal Coins: {1}': 'Tăng cấp cần Tiên Tệ: {0}\nHiện có Tiên Tệ: {1}',
        '. Click to add stalls.': '. Nhấp để mở thêm sạp hàng.',
    })

    # Lọc sạch từ đệm rác tiếng Trung
    dict_map['的'] = ''
    dict_map['了'] = ''
    dict_map['之'] = ''
    dict_map['而'] = ''

    # Chuyển thành bytes
    lines = [f'{k}={v}' for k, v in dict_map.items()]
    data_str = '\n'.join(lines)
    dict_bytes = data_str.encode('utf-8')
    print(f'  -> Bảng từ điển Tiên Hiệp tối ưu hoàn tất: {len(dict_map):,} mục ({len(dict_bytes):,} bytes).')
    return dict_bytes

def step5_package_and_sign(new_dex):
    print("[5/5] Nạp viet_dict.dat vào assets, tạo APK và ký số...")
    temp_apk = os.path.join(BUILD_DIR, "temp_unsigned.apk")
    
    if not os.path.exists(VIET_DICT_SRC):
        print("Lỗi: Không tìm thấy", VIET_DICT_SRC)
        sys.exit(1)
        
    viet_dict_bytes = build_xianxia_game_dict()
        
    with open(new_dex, "rb") as f:
        dex_bytes = f.read()

    # Re-create APK with new classes.dex and assets/viet_dict.dat
    with zipfile.ZipFile(INPUT_APK, 'r') as zin:
        with zipfile.ZipFile(temp_apk, 'w', compression=zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                if item.filename.startswith("META-INF/") and any(item.filename.endswith(ext) for ext in [".SF", ".RSA", ".DSA", ".MF"]):
                    continue
                if item.filename == "classes.dex":
                    continue
                if item.filename == "assets/viet_dict.dat":
                    continue
                zout.writestr(item, zin.read(item.filename))
            # Write new classes.dex
            zout.writestr("classes.dex", dex_bytes)
            # Write viet_dict.dat into assets
            zout.writestr("assets/viet_dict.dat", viet_dict_bytes)
            # Write current_etag.txt into assets if present
            etag_file = os.path.join(PROJECT_ROOT, "current_etag.txt")
            if os.path.exists(etag_file):
                with open(etag_file, "rb") as ef:
                    zout.writestr("assets/current_etag.txt", ef.read().strip())
            
    # Sign with uber-apk-signer in-place using fixed release.keystore
    keystore_path = os.path.join(TOOLS_DIR, "release.keystore")
    sign_cmd = [
        JAVA_EXE, "-jar", SIGNER_JAR,
        "-a", temp_apk,
        "--overwrite",
        "--allowResign"
    ]
    if os.path.exists(keystore_path):
        sign_cmd.extend([
            "--ks", keystore_path,
            "--ksAlias", "androiddebugkey",
            "--ksPass", "android",
            "--ksKeyPass", "android"
        ])
    res = subprocess.run(sign_cmd, capture_output=True, text=True, errors="replace")
    if res.returncode != 0:
        print("Lỗi Ký APK:", res.stderr)
        sys.exit(1)
        
    shutil.copy2(temp_apk, OUTPUT_APK)
    print(f"\n HOÀN TẤT XUẤT SẮC! File APK Việt hóa hoàn chỉnh đã sẵn sàng tại:\n{OUTPUT_APK}")
    print(f"Dung lượng APK: {os.path.getsize(OUTPUT_APK):,} bytes")
    # Tự động dọn dẹp thư mục tạm lyxl_build để tiết kiệm dung lượng đĩa
    if os.path.exists(BUILD_DIR):
        print("  -> Đang dọn dẹp thư mục tạm lyxl_build...")
        shutil.rmtree(BUILD_DIR, ignore_errors=True)

if __name__ == "__main__":
    init_paths_from_args()
    print("=" * 65)
    print("QUY TRÌNH CI NẠP BỘ TỪ ĐIỂN CHUẨN TIÊN HIỆP VÀO LYXL2")
    print(f"Java: {JAVA_EXE}")
    print(f"Javac: {JAVAC_EXE}")
    print(f"Input APK: {INPUT_APK}")
    print(f"Output APK: {OUTPUT_APK}")
    print(f"Dictionary: {VIET_DICT_SRC}")
    print(f"Tools Dir: {TOOLS_DIR}")
    print("=" * 65)
    smali_dir = step1_extract_and_disassemble()
    step2_compile_vietnamese_translator()
    step3_patch_smali(smali_dir)
    new_dex = step4_assemble_dex(smali_dir)
    step5_package_and_sign(new_dex)
