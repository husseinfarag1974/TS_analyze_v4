import subprocess
import re
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import os
import shutil
from PIL import Image, ImageTk
import vlc  # pip install python-vlc

# =========================
# إعداد مجلد error_clips
# =========================
APP_DIR = os.path.dirname(os.path.abspath(__file__))
ERROR_DIR = os.path.join(APP_DIR, "error_clips")

if os.path.exists(ERROR_DIR):
    shutil.rmtree(ERROR_DIR)
os.makedirs(ERROR_DIR, exist_ok=True)


# =========================
# تحليل الأخطاء بالفريمات
# =========================
def detect_visual_errors(ts_file):
    cmd = ["ffmpeg", "-i", ts_file, "-f", "null", "-"]
    proc = subprocess.Popen(cmd, stderr=subprocess.PIPE, stdout=subprocess.DEVNULL, text=True)

    error_frames = []
    frame_num = 0

    for line in proc.stderr:
        line = line.strip()

        if "frame=" in line:
            m = re.search(r"frame=\s*(\d+)", line)
            if m:
                frame_num = int(m.group(1))

        lower = line.lower()
        if ("error" in lower) or ("concealing" in lower) or ("corrupt" in lower):
            error_frames.append((frame_num, line))

    proc.wait()
    return error_frames


# =========================
# استخراج المقاطع حول الأخطاء
# =========================
def save_error_clips(errors, filename, pre_sec=5, dur_sec=10, fps=25):
    clips = []
    for idx, (fnum, msg) in enumerate(errors, 1):
        start_sec = max(0, (fnum // fps) - pre_sec)
        out_file = os.path.join(ERROR_DIR, f"error_clip_{idx}_frame{fnum}.mp4")

        cmd = [
            "ffmpeg", "-y",
            "-ss", str(start_sec),
            "-i", filename,
            "-t", str(dur_sec),
            "-c", "copy",
            out_file
        ]
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        if os.path.exists(out_file):
            clips.append(out_file)
    return clips


# =========================
# واجهة المستخدم + VLC
# =========================
class App:
    def __init__(self, root):
        self.root = root
        root.title("تحليل التقطيع المرئي لملفات TS (FFmpeg + VLC)")
        root.geometry("1280x820")
        root.configure(bg="#1e1e2f")

        self.last_filename = None
        self.last_report = None
        self.error_clips = []
        self.current_clip = None

        # VLC Player
        self.instance = vlc.Instance()
        self.player = self.instance.media_player_new()

        # ========== Theme ==========
        style = ttk.Style()
        style.theme_use("clam")

        style.configure("TFrame", background="#1e1e2f")
        style.configure("TLabel", background="#1e1e2f", foreground="#f0f0f0", font=("Arial", 11))
        style.configure("TButton", background="#3a6ea5", foreground="white",
                        font=("Arial", 10, "bold"), padding=6)
        style.map("TButton", background=[("active", "#5588cc")])

        # ========== أعلى الواجهة ==========
        top = ttk.Frame(root, padding=10)
        top.pack(fill="x")

        ttk.Button(top, text="📂 اختيار ملف TS", command=self.choose_file).pack(side="left", padx=5)
        ttk.Button(top, text="🔍 ابدأ التحليل", command=self.start_analysis).pack(side="left", padx=5)
        ttk.Button(top, text="📥 استخراج المقاطع التالفة", command=self.extract_clips).pack(side="left", padx=5)

        # ========== سجل ==========
        self.txt_log = tk.Text(root, height=10, bg="#0f1620", fg="#00ff88",
                               insertbackground="white", font=("Consolas", 10))
        self.txt_log.pack(fill="x", padx=10, pady=(0,10))

        # ========== الوسط ==========
        mid = ttk.Frame(root, padding=10)
        mid.pack(fill="both", expand=True)

        # قائمة المقاطع
        left = ttk.Frame(mid)
        left.pack(side="left", fill="y")

        ttk.Label(left, text="📋 المقاطع التالفة").pack(anchor="w")
        self.lb_clips = tk.Listbox(left, width=40, height=25, bg="#2b2b3c", fg="#f0f0f0",
                                   selectbackground="#3a6ea5", selectforeground="white",
                                   font=("Arial", 10))
        self.lb_clips.pack(fill="y", expand=False, pady=5)
        self.lb_clips.bind("<<ListboxSelect>>", self.on_clip_select)

        ctrl = ttk.Frame(left)
        ctrl.pack(fill="x", pady=10)
        ttk.Button(ctrl, text="▶️ تشغيل", command=self.play_clip).pack(side="left", padx=3)
        ttk.Button(ctrl, text="⏸️ إيقاف مؤقت/استئناف", command=self.pause_resume).pack(side="left", padx=3)
        ttk.Button(ctrl, text="⏹️ إيقاف", command=self.stop_playback).pack(side="left", padx=3)

        vol_frame = ttk.Frame(left)
        vol_frame.pack(fill="x", pady=(10,0))
        ttk.Label(vol_frame, text="🔊 مستوى الصوت").pack(anchor="w")
        self.vol = tk.IntVar(value=100)
        self.s_volume = ttk.Scale(vol_frame, from_=0, to=100, orient="horizontal",
                                  command=self.on_volume_change)
        self.s_volume.set(100)
        self.s_volume.pack(fill="x")

        # منطقة العرض
        right = ttk.Frame(mid)
        right.pack(side="left", fill="both", expand=True, padx=(10,0))

        ttk.Label(right, text="🎥 المعاينة داخل التطبيق (VLC Embedded)").pack(anchor="w")
        self.video_panel = tk.Frame(right, bg="black", height=600)
        self.video_panel.pack(fill="both", expand=True, pady=5)

        self.img_label = tk.Label(right, text="(ستظهر هنا لقطة من المقطع المختار)",
                                  bg="#2b2b2b", fg="#ddd", font=("Arial", 10))
        self.img_label.pack(fill="x", pady=(5,0))

        root.protocol("WM_DELETE_WINDOW", self.on_close)

    # ================= Functions =================
    def log(self, msg):
        self.txt_log.insert(tk.END, msg + "\n")
        self.txt_log.see(tk.END)
        self.root.update_idletasks()

    def choose_file(self):
        fname = filedialog.askopenfilename(
            title="اختر ملف TS",
            filetypes=[("TS files", "*.ts"), ("All files", "*.*")]
        )
        if not fname:
            return
        self.last_filename = fname
        self.last_report = None
        self.error_clips = []
        self.lb_clips.delete(0, tk.END)
        self.img_label.config(image="", text="(ستظهر هنا لقطة من المقطع المختار)")
        self.log(f"📂 تم اختيار الملف: {fname}")

    def start_analysis(self):
        if not self.last_filename:
            messagebox.showwarning("تنبيه", "اختر ملف TS أولاً")
            return

        progress = tk.Toplevel(self.root, bg="#1e1e2f")
        progress.title("التحليل")
        ttk.Label(progress, text="⏳ جاري تحليل الفيديو...").pack(padx=20, pady=20)
        progress.update()

        try:
            errors = detect_visual_errors(self.last_filename)
            self.last_report = (self.last_filename, errors)
            self.log("🔍 التحليل انتهى.")
            if not errors:
                self.log("✅ لم يتم العثور على تقطيع مرئي.")
            else:
                self.log(f"⚠️ تم العثور على {len(errors)} فريم/أكثر بها مشاكل.")
        except Exception as e:
            messagebox.showerror("خطأ", str(e))
        finally:
            progress.destroy()

    def extract_clips(self):
        if not self.last_report:
            messagebox.showwarning("تنبيه", "قم بالتحليل أولاً")
            return

        filename, errors = self.last_report
        if not errors:
            messagebox.showinfo("معلومة", "لا توجد فريمات تالفة لاستخراجها.")
            return

        self.log("💾 جاري استخراج المقاطع...")
        self.error_clips = save_error_clips(errors, filename)

        self.lb_clips.delete(0, tk.END)
        for clip in self.error_clips:
            self.lb_clips.insert(tk.END, os.path.basename(clip))

        self.log(f"✅ تم استخراج {len(self.error_clips)} مقطع إلى المجلد: error_clips")

    def on_clip_select(self, event):
        if not self.error_clips:
            return
        sel = self.lb_clips.curselection()
        if not sel:
            return

        idx = sel[0]
        clip_file = self.error_clips[idx]
        self.current_clip = clip_file

        # استخراج صورة معاينة
        thumb_path = os.path.join(ERROR_DIR, "_thumb_preview.jpg")
        cmd = ["ffmpeg", "-y", "-ss", "1", "-i", clip_file, "-vframes", "1", "-q:v", "2", thumb_path]
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        if os.path.exists(thumb_path):
            img = Image.open(thumb_path)
            panel_w = self.video_panel.winfo_width() or 960
            panel_h = self.video_panel.winfo_height() or 540
            img.thumbnail((panel_w, panel_h))
            img_tk = ImageTk.PhotoImage(img)
            self.img_label.config(image=img_tk, text="")
            self.img_label.image = img_tk

    def _ensure_embed(self):
        handle = self.video_panel.winfo_id()
        try:
            self.player.set_hwnd(handle)  # Windows
        except Exception:
            try:
                self.player.set_xwindow(handle)  # Linux
            except Exception:
                pass

    def play_clip(self):
        if not self.current_clip:
            messagebox.showwarning("تنبيه", "اختر مقطعاً أولاً من القائمة")
            return

        self.stop_playback()
        self._ensure_embed()

        media = self.instance.media_new(self.current_clip)
        self.player.set_media(media)
        self.player.play()
        self.player.audio_set_volume(int(self.s_volume.get()))

    def pause_resume(self):
        if self.player.is_playing():
            self.player.pause()
        else:
            self.player.play()

    def stop_playback(self):
        if self.player:
            self.player.stop()

    def on_volume_change(self, _evt=None):
        self.player.audio_set_volume(int(float(self.s_volume.get())))

    def on_close(self):
        try:
            self.stop_playback()
            self.player.release()
            self.instance.release()
        except Exception:
            pass
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    app = App(root)
    root.mainloop()
