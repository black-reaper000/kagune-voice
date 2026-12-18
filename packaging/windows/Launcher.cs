using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Security.Cryptography;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;

[assembly: AssemblyTitle("Kagune")]
[assembly: AssemblyProduct("Kagune Voice")]
[assembly: AssemblyVersion("1.0.0.0")]

class Launcher
{
    static readonly string Home = Path.Combine(Environment.GetEnvironmentVariable("LOCALAPPDATA"), "Kagune");
    static Form window;
    static Label status;
    static Panel bar;
    static Process child;
    static bool testing, cpu, ready;
    static int result = 1;

    static string Extract()
    {
        using (Stream source = Assembly.GetExecutingAssembly().GetManifestResourceStream("Kagune.zip"))
        using (SHA256 sha = SHA256.Create())
        {
            string key = BitConverter.ToString(sha.ComputeHash(source), 0, 10).Replace("-", "");
            string target = Path.Combine(Home, "app-" + key);
            if (!Directory.Exists(target))
            {
                string stage = target + "-" + Guid.NewGuid().ToString("N");
                source.Position = 0;
                using (ZipArchive archive = new ZipArchive(source))
                    archive.ExtractToDirectory(stage);
                Directory.Move(stage, target);
            }
            return target;
        }
    }

    static void Report(int percent, string message)
    {
        if (testing)
            File.AppendAllText(Path.Combine(Home, "selftest.log"), percent + " " + message + Environment.NewLine);
        else
        {
            status.Text = message;
            bar.Width = bar.Parent.ClientSize.Width * percent / 100;
        }
    }

    static async Task Start()
    {
        try
        {
            Directory.CreateDirectory(Home);
            Report(1, "Preparing Kagune");
            string folder = await Task.Run(() => Extract());
            var info = new ProcessStartInfo(Path.Combine(folder, "python.exe"),
                "-I -X utf8 -u start.py" + (cpu ? " --cpu" : "") + (testing ? " --self-test" : ""));
            info.CreateNoWindow = true;
            info.WorkingDirectory = folder;
            info.UseShellExecute = false;
            info.RedirectStandardOutput = true;
            info.StandardOutputEncoding = System.Text.Encoding.UTF8;
            info.EnvironmentVariables["KAGUNE_HOME"] = Home;
            child = Process.Start(info);
            string line;
            while ((line = await child.StandardOutput.ReadLineAsync()) != null)
            {
                int split = line.IndexOf('|'), percent;
                if (split < 1 || !int.TryParse(line.Substring(0, split), out percent))
                    continue;
                string message = line.Substring(split + 1);
                if (percent < 0)
                    throw new Exception(message);
                Report(percent, message);
                if (percent == 100)
                {
                    ready = true;
                    break;
                }
            }
            if (testing) child.WaitForExit();
            if (!ready || (testing && child.ExitCode != 0))
                throw new Exception("The audio engine closed unexpectedly.");
            result = 0;
        }
        catch (Exception ex)
        {
            if (testing)
                File.AppendAllText(Path.Combine(Home, "selftest.log"), ex.ToString());
            else
                MessageBox.Show(window, ex.Message + "\n\nLog: " + Path.Combine(Home, "kagune.log"),
                    "Kagune", MessageBoxButtons.OK, MessageBoxIcon.Error);
        }
    }

    [STAThread]
    static int Main(string[] args)
    {
        testing = Array.IndexOf(args, "--self-test") >= 0;
        cpu = Array.IndexOf(args, "--cpu") >= 0;
        bool acquired;
        using (Mutex setup = new Mutex(true, @"Local\KaguneVoiceSetup", out acquired))
        {
            if (!acquired)
            {
                if (!testing) MessageBox.Show("Kagune is already starting.", "Kagune");
                return 1;
            }
            if (testing)
                Start().GetAwaiter().GetResult();
            else
            {
                Application.EnableVisualStyles();
                window = new Form {
                    Text = "Kagune", ClientSize = new Size(514, 206), MaximizeBox = false,
                    Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath),
                    FormBorderStyle = FormBorderStyle.FixedSingle, StartPosition = FormStartPosition.CenterScreen,
                    BackColor = Color.FromArgb(16, 15, 20), ForeColor = Color.White,
                    Font = new Font("Segoe UI", 10), AutoScaleMode = AutoScaleMode.Dpi
                };
                window.Controls.Add(new Label {Text = "K A G U N E", AutoSize = true, Left = 26, Top = 22,
                    Font = new Font("Segoe UI", 21, FontStyle.Bold)});
                status = new Label {Left = 30, Top = 85, Width = 454, Height = 25, AutoEllipsis = true};
                window.Controls.Add(status);
                var track = new Panel {Left = 32, Top = 120, Width = 450, Height = 6,
                    BackColor = Color.FromArgb(55, 49, 60)};
                bar = new Panel {Width = 0, Height = 6, BackColor = Color.FromArgb(239, 38, 78)};
                track.Controls.Add(bar);
                window.Controls.Add(track);
                window.Controls.Add(new Label {Text = "First launch downloads the voice engine and models.",
                    AutoSize = true, Left = 29, Top = 150, ForeColor = Color.FromArgb(190, 180, 192)});
                window.Shown += async delegate { await Start(); window.Close(); };
                window.FormClosing += delegate {
                    if (!ready && child != null && !child.HasExited)
                        try { child.Kill(); } catch (InvalidOperationException) {}
                };
                Application.Run(window);
            }
            if (child != null) child.Dispose();
            return result;
        }
    }
}
