using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Text;
using System.Threading.Tasks;
using System.Threading;
using System.Windows.Forms;

class Setup {
    static string Install() {
        using (var mutex = new Mutex(false, "Local\\ResponseTunerSetup")) {
            bool acquired;
            try { acquired = mutex.WaitOne(0); } catch (AbandonedMutexException) { acquired = true; }
            if (!acquired) throw new Exception("另一个回答调节器安装程序正在运行，请等待它完成。");
            try { return Deploy(); } finally { mutex.ReleaseMutex(); }
        }
    }
    static string Deploy() {
        if (!Environment.Is64BitOperatingSystem) throw new Exception("此安装包需要 Windows 10/11 64 位系统。");
        string temporary = Path.Combine(Path.GetTempPath(), "ResponseTuner-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(temporary);
        try {
            using (Stream stream = Assembly.GetExecutingAssembly().GetManifestResourceStream("payload.zip"))
            using (ZipArchive zip = new ZipArchive(stream)) {
                foreach (ZipArchiveEntry entry in zip.Entries) {
                    string target = Path.GetFullPath(Path.Combine(temporary, entry.FullName));
                    if (!target.StartsWith(temporary + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase)) throw new Exception("Invalid package path");
                    Directory.CreateDirectory(Path.GetDirectoryName(target));
                    if (entry.Name.Length > 0) entry.ExtractToFile(target);
                }
            }
            string report = Environment.GetEnvironmentVariable("RESPONSE_TUNER_SETUP_REPORT") ?? Path.Combine(temporary, "result.json");
            var info = new ProcessStartInfo(Path.Combine(temporary, "runtime", "python.exe"));
            info.Arguments = "-X utf8 \"" + Path.Combine(temporary, "plugin", "installer_backend.py") + "\" \"" + report + "\"";
            info.UseShellExecute = false; info.CreateNoWindow = true;
            info.RedirectStandardOutput = true; info.RedirectStandardError = true;
            info.StandardOutputEncoding = Encoding.UTF8; info.StandardErrorEncoding = Encoding.UTF8;
            using (Process process = Process.Start(info)) {
                var output = process.StandardOutput.ReadToEndAsync();
                var error = process.StandardError.ReadToEndAsync();
                if (!process.WaitForExit(300000)) { process.Kill(); throw new Exception("安装超时，请重试。已存在的数据不会被删除。"); }
                Task.WaitAll(output, error);
                if (process.ExitCode != 0) throw new Exception(error.Result + output.Result);
                return output.Result;
            }
        } finally {
            // Only the private extraction directory created by this invocation is removed.
            try { Directory.Delete(temporary, true); } catch (IOException) { } catch (UnauthorizedAccessException) { }
        }
    }
    [STAThread]
    static int Main(string[] args) {
        if (Array.IndexOf(args, "--quiet") >= 0) {
            try { Install(); return 0; } catch (Exception e) {
                string report = Environment.GetEnvironmentVariable("RESPONSE_TUNER_SETUP_REPORT");
                if (report != null) File.WriteAllText(report + ".error.txt", e.ToString());
                return 1;
            }
        }
        Application.EnableVisualStyles();
        var form = new Form { Text = "Response Tuner · 回答调节器", ClientSize = new Size(570, 330), StartPosition = FormStartPosition.CenterScreen, MaximizeBox = false, FormBorderStyle = FormBorderStyle.FixedDialog };
        form.Font = new Font("Microsoft YaHei UI", 10);
        var title = new Label { Text = "安装回答调节器", Font = new Font(form.Font.FontFamily, 17, FontStyle.Bold), Location = new Point(25, 22), Size = new Size(520, 40) };
        var details = new TextBox { Multiline = true, ReadOnly = true, BorderStyle = BorderStyle.None, BackColor = form.BackColor, Location = new Point(25, 78), Size = new Size(520, 160), Text = "请先安装 Windows 版 Codex。\r\n\r\n自动准备运行环境，无需安装 Python 或 Git。\r\n新用户自动选择最后一个可写固定盘。\r\n已有设置和补充说明会保留。\r\n\r\n安装后需在 Codex 中确认信任两个自动加载钩子。" };
        var progress = new ProgressBar { Location = new Point(25, 248), Size = new Size(520, 12), Visible = false, Style = ProgressBarStyle.Marquee };
        var button = new Button { Text = "开始安装", Location = new Point(405, 278), Size = new Size(140, 34) };
        bool running = false, finished = false;
        button.Click += async (s, e) => {
            if (finished) { form.Close(); return; }
            running = true; button.Enabled = false; progress.Visible = true; details.Text = "正在准备文件、检查 Codex 并安装插件，请稍候……";
            try { details.Text = (await Task.Run(() => Install())).Replace("\n", "\r\n"); title.Text = "安装完成"; button.Text = "完成"; finished = true; }
            catch (Exception error) { title.Text = "未能完成安装"; details.Text = error.Message; details.ScrollBars = ScrollBars.Vertical; button.Text = "重试"; }
            finally { running = false; button.Enabled = true; progress.Visible = false; }
        };
        form.FormClosing += (s, e) => { if (running) e.Cancel = true; };
        form.Controls.AddRange(new Control[] { title, details, progress, button });
        Application.Run(form); return 0;
    }
}
