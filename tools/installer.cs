// The Gallery's installer and uninstaller (one source, built twice by tools/build_installer.py with the C# compiler that
// comes with Windows, .NET Framework 4.5 or newer).
//
// Setup (Model-Librarian-Gallery-<version>-setup.exe) carries the portable folder (payload.zip) and the uninstaller.
// It installs for you alone, with no administrator: into %LOCALAPPDATA%\Programs\Model Librarian Gallery, where the
// Gallery can also update itself. A Gallery there already is replaced (an update, or a repair), once it's closed:
// the new one is unpacked whole into mlg-setup\ in that folder first, then swapped in, and if anything fails the old
// one is put back (see Swap and PutBack). An mlg-setup\ left by a setup that was stopped is put right by the next.
// It adds the Start menu shortcut (by the Gallery's own code, so the window and a pinned icon share one taskbar
// button), a desktop one if you ask, and its entry in Settings > Apps, then starts it.
//
// Uninstall (uninstall.exe beside it, or Settings > Apps) removes the program, its shortcuts and its entry. The
// index, thumbnails and settings (%LOCALAPPDATA%\Model Librarian Gallery) stay unless you ask; your pictures and
// videos, and the libraries' own .mlgallery folders, are never touched.
//
//   setup.exe     [/S] [--dir=DIR] [--desktop-shortcut] [--no-launch] [--start-menu=DIR] [--desktop=DIR] [--no-registry]
//   uninstall.exe [/S] [--delete-data] [--data=DIR] [--start-menu=DIR] [--desktop=DIR] [--no-registry]
//     /S              silent: no window, no questions (the exit code says how it went)
//     --start-menu, --desktop, --no-registry, --data: other places than this PC's own (the tests)
//     --snapshot=PNG  the setup window drawn into a picture, not shown (checking its layout)
//     --stop-at=N, --die-at=N, --free=BYTES  setup fails, or is killed, at its Nth step; as if the drive had this much free (the tests)
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

static class Setup
{
    const string AppName = "Model Librarian Gallery";
    const string RegKey = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\Model Librarian Gallery";
    const string Url = "https://github.com/EY4O/Model-Librarian-Gallery";
    // (its own program last: whatever is cut short, the folder can still be told for a Gallery's by it; see GalleryIn)
    static readonly string[] Parts = { "python", "app", "ffmpeg", "update", "README.txt", "uninstall.exe", "running.lock", AppName + ".exe" };

    // Where setup works, in the folder it installs into (the same drive: what's in it is moved in, not copied), and what it holds:
    // setup.txt says it's setup's own, and is held open while one runs; new\ and old\, the two versions; swap.txt, there only while
    // the one takes the other's place, names what was there before.
    const string Work = "mlg-setup";
    static int stopAt, dieAt, step;
    static long freeForTests = -1;

    class Options
    {
        public bool Silent, DesktopShortcut, NoLaunch, NoRegistry, DeleteData;
        public string Dir, StartMenu, Desktop, Data, From, Snapshot;
        public int Parent;
    }

    [STAThread]
    static int Main(string[] argv)
    {
        var o = new Options();
        foreach (string a in argv)
        {
            if (a == "/S" || a == "--silent") o.Silent = true;
            else if (a == "--desktop-shortcut") o.DesktopShortcut = true;
            else if (a == "--no-launch") o.NoLaunch = true;
            else if (a == "--no-registry") o.NoRegistry = true;
            else if (a == "--delete-data") o.DeleteData = true;
            else if (a.StartsWith("--dir=")) o.Dir = a.Substring(6);
            else if (a.StartsWith("/D=")) o.Dir = a.Substring(3);
            else if (a.StartsWith("--start-menu=")) o.StartMenu = a.Substring(13);
            else if (a.StartsWith("--desktop=")) o.Desktop = a.Substring(10);
            else if (a.StartsWith("--data=")) o.Data = a.Substring(7);
            else if (a.StartsWith("--from=")) o.From = a.Substring(7);
            else if (a.StartsWith("--snapshot=")) o.Snapshot = a.Substring(11);
            else if (a.StartsWith("--parent=")) int.TryParse(a.Substring(9), out o.Parent);
            else if (a.StartsWith("--stop-at=")) int.TryParse(a.Substring(10), out stopAt);
            else if (a.StartsWith("--die-at=")) int.TryParse(a.Substring(9), out dieAt);
            else if (a.StartsWith("--free=")) long.TryParse(a.Substring(7), out freeForTests);
        }
        o.StartMenu = o.StartMenu ?? Environment.GetFolderPath(Environment.SpecialFolder.Programs);
        o.Desktop = o.Desktop ?? Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory);
        Application.EnableVisualStyles();
#if UNINSTALLER
        if (o.Snapshot != null) { AskUninstall(DataDir(o), o.Snapshot); return 0; }
        return Uninstall(o);
#else
        o.Dir = Path.GetFullPath(o.Dir ?? Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Programs", AppName)).TrimEnd('\\');
        if (o.Silent)
        {
            string err = Install(o, null);
            if (err != null) Console.Error.WriteLine(err);
            return err == null ? 0 : 1;
        }
        if (o.Snapshot != null)  // (the window drawn into a picture, never shown: checking its layout)
        {
            Snap(new SetupForm(o), o.Snapshot);
            return 0;
        }
        Application.Run(new SetupForm(o));
        return 0;
#endif
    }

    // ------------------------------------------------------------------------------------------------ installing
    static string Install(Options o, Action<int, string> told)
    {
        Action<int, string> say = told ?? ((p, s) => { });
        bool made = !Directory.Exists(o.Dir);
        string launcher = Path.Combine(o.Dir, AppName + ".exe"), work = Path.Combine(o.Dir, Work);
        try
        {
            bool cut = Ours(o.Dir);  // (a setup was stopped half-way here)
            string why = cut ? null : CheckDir(o.Dir);
            if (why != null) return why;
            if (!WaitFree(Path.Combine(o.Dir, "running.lock"), o.Silent ? 30 : 0))
                return "The Gallery is open from that folder: close it (and its tray icon), then try again.";
            if (cut)
            {
                if (!LockFree(Path.Combine(work, "setup.txt"))) return "Another setup is working in that folder: let it finish first.";
                try { PutBack(o.Dir); }
                catch (Exception ex) { return "An earlier setup was stopped half-way in that folder, and that couldn't be put right: " + Said(ex); }
                why = CheckDir(o.Dir);
                if (why != null) return why;
            }
            else if (Directory.Exists(work)) return "There's a folder called " + Work + " in " + o.Dir + ", and setup needs that name: move or rename it first.";
            Assembly me = Assembly.GetExecutingAssembly();
            using (Stream s = me.GetManifestResourceStream("payload.zip"))
            using (var zip = new ZipArchive(s, ZipArchiveMode.Read))
            {
                long total = 0;
                foreach (ZipArchiveEntry e in zip.Entries) total += e.Length;
                why = NoSpace(o.Dir, total + zip.Entries.Count * 4096L + (20L << 20));
                if (why != null) return why;
                string had = InstalledVersion(o.Dir);
                try
                {
                    Directory.CreateDirectory(work);
                    using (var mark = new FileStream(Path.Combine(work, "setup.txt"), FileMode.Create, FileAccess.ReadWrite, FileShare.None))
                    {
                        byte[] text = Encoding.UTF8.GetBytes("Model Librarian Gallery's setup works in this folder and removes it when it's done.\r\nLeft here, a setup was stopped: run it again.\r\n");
                        mark.Write(text, 0, text.Length);
                        mark.Flush();
                        Unpack(zip, me, Path.Combine(work, "new"), total, say);
                        say(86, "Putting it in place…");
                        Swap(o.Dir);
                    }
                }
                catch (Exception ex)
                {
                    try
                    {
                        PutBack(o.Dir);
                        if (made && Directory.Exists(o.Dir) && Directory.GetFileSystemEntries(o.Dir).Length == 0) Directory.Delete(o.Dir);
                    }
                    catch (Exception ex2) { return Said(ex) + " What was there couldn't all be put back (" + ex2.Message.Trim() + "): run this setup again to put it right."; }
                    return Said(ex) + (had == null ? " Nothing was installed." : " Nothing was changed: version " + had + " is as it was.");
                }
            }
            try { Step(); Clear(o.Dir); } catch (Exception) { }  // (the old one: what's left of it goes with the next setup, or uninstall)
            say(88, "Adding it to the Start menu…");
            string err = Shortcut(o.Dir, o.StartMenu);
            if (err != null) return "The Start menu shortcut wasn't made: " + err;
            if (o.DesktopShortcut)
            {
                err = Shortcut(o.Dir, o.Desktop);
                if (err != null) return "The desktop shortcut wasn't made: " + err;
            }
            if (!o.NoRegistry)
            {
                say(95, "Adding it to Settings > Apps…");
                Register(o.Dir);
            }
            say(100, "Done.");
            if (!o.NoLaunch)
                Process.Start(new ProcessStartInfo(launcher) { WorkingDirectory = o.Dir, UseShellExecute = false });
            return null;
        }
        catch (Exception ex)
        {
            return ex.Message;
        }
    }

    // The whole new Gallery, uninstaller too, into `fresh`: nothing outside it is touched yet.
    static void Unpack(ZipArchive zip, Assembly me, string fresh, long total, Action<int, string> say)
    {
        long done = 0;
        Directory.CreateDirectory(fresh);
        foreach (ZipArchiveEntry e in zip.Entries)
        {
            Step();
            string dest = Path.GetFullPath(Path.Combine(fresh, e.FullName.Replace('/', '\\')));
            if (!dest.StartsWith(fresh + "\\", StringComparison.OrdinalIgnoreCase)) continue;  // (never outside the folder)
            if (e.FullName.EndsWith("/")) { Directory.CreateDirectory(dest); continue; }
            Directory.CreateDirectory(Path.GetDirectoryName(dest));
            e.ExtractToFile(dest, true);
            done += e.Length;
            say(5 + (int)(80 * done / Math.Max(1, total)), "Copying the Gallery…");
        }
        using (Stream s = me.GetManifestResourceStream("uninstall.exe"))
        using (FileStream f = File.Create(Path.Combine(fresh, "uninstall.exe")))
            s.CopyTo(f);
        foreach (string must in new[] { AppName + ".exe", @"python\python.exe", @"app\mlgallery\__init__.py" })
            if (!File.Exists(Path.Combine(fresh, must))) throw new IOException("This installer is incomplete (no Gallery inside): download it again.");
        foreach (string e in Directory.GetFileSystemEntries(fresh))
            if (!Array.Exists(Parts, p => string.Equals(p, Path.GetFileName(e), StringComparison.OrdinalIgnoreCase)))
                throw new IOException("This installer has something in it that isn't the Gallery's (" + Path.GetFileName(e) + "): download it again.");
    }

    // The old one's parts aside, the new one's in: renames only, a moment's work. Deleting swap.txt settles it: until then
    // PutBack undoes it all, after that the old one is only rubbish.
    static void Swap(string dir)
    {
        string work = Path.Combine(dir, Work), fresh = Path.Combine(work, "new"), old = Path.Combine(work, "old"), list = Path.Combine(work, "swap.txt");
        string[] had = Array.FindAll(Parts, p => Exists(Path.Combine(dir, p)));
        Directory.CreateDirectory(old);
        using (FileStream f = File.Create(list + ".tmp"))
        {
            byte[] b = Encoding.UTF8.GetBytes(string.Join("\r\n", had));
            f.Write(b, 0, b.Length);
            f.Flush(true);
        }
        Step();
        File.Move(list + ".tmp", list);  // (whole or not there at all)
        foreach (string part in had) Shift(Path.Combine(dir, part), Path.Combine(old, part));
        for (int i = Parts.Length - 1; i >= 0; i--)  // (its program first)
            if (Exists(Path.Combine(fresh, Parts[i]))) Shift(Path.Combine(fresh, Parts[i]), Path.Combine(dir, Parts[i]));
        Step();
        File.Delete(list);
    }

    // After a setup that failed or was stopped: the old one back in its place if the swap had begun, and mlg-setup\ gone. Stopped
    // itself, it goes on from where it was.
    static void PutBack(string dir)
    {
        string work = Path.Combine(dir, Work), list = Path.Combine(work, "swap.txt");
        if (File.Exists(list))
        {
            string[] had = File.ReadAllLines(list);
            for (int i = Parts.Length - 1; i >= 0; i--)
            {
                string here = Path.Combine(dir, Parts[i]), old = Path.Combine(work, "old", Parts[i]), fresh = Path.Combine(work, "new", Parts[i]);
                if (Exists(here) && (Exists(old) || Array.IndexOf(had, Parts[i]) < 0))  // (the new one's: the old one's either waits in old\, or had none)
                {
                    if (Exists(fresh)) Wipe(fresh);
                    Shift(here, fresh);
                }
                if (Exists(old)) Shift(old, here);
            }
            File.Delete(list);
        }
        Clear(dir);
    }

    // Is there an mlg-setup\ of setup's own (not someone's folder of that name)?
    static bool Ours(string dir)
    {
        string work = Path.Combine(dir, Work);
        return Directory.Exists(work) && (File.Exists(Path.Combine(work, "setup.txt")) || Directory.GetFileSystemEntries(work).Length == 0);
    }

    // mlg-setup\ gone, setup.txt last (what's left of it is still known for setup's own).
    static void Clear(string dir)
    {
        string work = Path.Combine(dir, Work), mark = Path.Combine(work, "setup.txt");
        for (int tries = 0; Directory.Exists(work); tries++)
        {
            try
            {
                foreach (string e in Directory.GetFileSystemEntries(work))
                    if (!string.Equals(e, mark, StringComparison.OrdinalIgnoreCase)) Wipe(e);
                if (File.Exists(mark)) File.Delete(mark);
                Directory.Delete(work);
            }
            catch (Exception)
            {
                if (tries == 10) throw;
                Thread.Sleep(200);  // (an antivirus looking at a file just written)
            }
        }
    }

    static bool Exists(string p) { return File.Exists(p) || Directory.Exists(p); }

    // A file or folder deleted, read-only ones too; of a link, only the link.
    static void Wipe(string p)
    {
        FileAttributes at = File.GetAttributes(p);
        bool folder = (at & FileAttributes.Directory) != 0;
        if (folder && (at & FileAttributes.ReparsePoint) == 0)
            foreach (string e in Directory.GetFileSystemEntries(p)) Wipe(e);
        if ((at & FileAttributes.ReadOnly) != 0) File.SetAttributes(p, at & ~FileAttributes.ReadOnly);
        if (folder) Directory.Delete(p);
        else File.Delete(p);
    }

    // Renamed; tried for two seconds (an antivirus looking), then said plainly.
    static void Shift(string from, string to)
    {
        Step();
        for (int tries = 0; ; tries++)
        {
            try
            {
                if (Directory.Exists(from)) Directory.Move(from, to);
                else File.Move(from, to);
                return;
            }
            catch (Exception ex)
            {
                if (tries == 10) throw new IOException(from + " can't be moved: another program has it, or a file in it, open. Close that, then try again. (" + ex.Message.Trim() + ")");
                Thread.Sleep(200);
            }
        }
    }

    // Too little room for the new one beside the old one: said before anything is written.
    static string NoSpace(string dir, long need)
    {
        ulong mine, all, free;
        string at = dir;
        while (at != null && !Directory.Exists(at)) at = Path.GetDirectoryName(at);
        if (at == null || !GetDiskFreeSpaceEx(at, out mine, out all, out free)) return null;  // (can't tell: unpacking will)
        long have = freeForTests >= 0 ? freeForTests : (long)Math.Min(mine, (ulong)long.MaxValue);
        return have >= need ? null : "There isn't enough space on " + Path.GetPathRoot(dir) + " for the Gallery: it needs " + (need >> 20) + " MB free, and there's "
                                     + (have >> 20) + " MB. Make some room, then try again. Nothing was changed.";
    }

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    static extern bool GetDiskFreeSpaceEx(string dir, out ulong mine, out ulong total, out ulong free);

    static string Said(Exception ex)
    {
        string t = ex.Message.Trim();
        return t.EndsWith(".") || t.EndsWith(")") ? t : t + ".";
    }

    // The tests stop setup here, at each step in turn: as a failure, or as if it was killed.
    static void Step()
    {
        step++;
        if (step == dieAt) { Process.GetCurrentProcess().Kill(); Thread.Sleep(Timeout.Infinite); }
        if (step == stopAt) throw new IOException("Stopped at step " + step + " (a test).");
    }

    // Not a drive, a system folder or someone else's: an empty or missing folder, or one with a Gallery in it.
    static string CheckDir(string dir)
    {
        string root = Path.GetPathRoot(dir);
        if (string.Equals(dir.TrimEnd('\\'), root.TrimEnd('\\'), StringComparison.OrdinalIgnoreCase))
            return "Pick a folder, not a whole drive.";
        foreach (var sf in new[] { Environment.SpecialFolder.UserProfile, Environment.SpecialFolder.Windows, Environment.SpecialFolder.ProgramFiles,
                                   Environment.SpecialFolder.LocalApplicationData, Environment.SpecialFolder.ApplicationData, Environment.SpecialFolder.Desktop,
                                   Environment.SpecialFolder.MyDocuments, Environment.SpecialFolder.MyPictures })
        {
            string p = Environment.GetFolderPath(sf);
            if (p.Length > 0 && string.Equals(dir, p.TrimEnd('\\'), StringComparison.OrdinalIgnoreCase))
                return "Pick a folder of its own for the Gallery, not " + p + " itself.";
        }
        if (File.Exists(dir)) return dir + " is a file.";
        if (Directory.Exists(dir) && !GalleryIn(dir))
            return dir + " already has other things in it: pick an empty folder (or one with the Gallery in it).";
        return null;
    }

    // Is what's in the folder a Gallery: its program and its code (the program alone may sit among your downloads), or its program
    // and nothing but parts of one (an install cut short: the program is the first in and the last out)? Or nothing at all. Folders
    // called python and app alone are someone's own.
    static bool GalleryIn(string dir)
    {
        if (Directory.GetFileSystemEntries(dir).Length == 0) return true;
        if (!File.Exists(Path.Combine(dir, AppName + ".exe"))) return false;
        if (File.Exists(Path.Combine(dir, "app", "mlgallery", "__init__.py"))) return true;
        return Array.TrueForAll(Directory.GetFileSystemEntries(dir), e => Array.Exists(Parts, p => string.Equals(p, Path.GetFileName(e), StringComparison.OrdinalIgnoreCase)));
    }

    static string InstalledVersion(string dir)
    {
        try
        {
            string init = File.ReadAllText(Path.Combine(dir, "app", "mlgallery", "__init__.py"));
            Match m = Regex.Match(init, "VERSION\\s*=\\s*\"([^\"]+)\"");
            return m.Success ? m.Groups[1].Value : null;
        }
        catch (Exception)
        {
            return null;
        }
    }

    // The Gallery's own code makes the shortcut (mlgallery/shortcut.py): its icon and its app id, as Settings does.
    static string Shortcut(string dir, string folder)
    {
        string code = "import sys; sys.path.insert(0, sys.argv[1]); from mlgallery import shortcut; print(shortcut.make())";
        var psi = new ProcessStartInfo(Path.Combine(dir, "python", "python.exe"), "-I -c \"" + code + "\" \"" + Path.Combine(dir, "app") + "\"")
        {
            UseShellExecute = false, CreateNoWindow = true, RedirectStandardError = true, RedirectStandardOutput = true, WorkingDirectory = dir
        };
        psi.EnvironmentVariables["MLG_SHORTCUT_DIR"] = folder;
        using (Process p = Process.Start(psi))
        {
            string err = p.StandardError.ReadToEnd();
            p.StandardOutput.ReadToEnd();
            if (!p.WaitForExit(60000)) { try { p.Kill(); } catch (Exception) { } return "it took too long"; }
            if (p.ExitCode != 0) return err.Trim().Split('\n')[err.Trim().Split('\n').Length - 1];
        }
        return null;
    }

    static void Register(string dir)
    {
        string launcher = Path.Combine(dir, AppName + ".exe"), un = Path.Combine(dir, "uninstall.exe");
        long kb = 0;
        foreach (string f in Directory.GetFiles(dir, "*", SearchOption.AllDirectories)) kb += new FileInfo(f).Length / 1024;
        using (RegistryKey k = Registry.CurrentUser.CreateSubKey(RegKey))
        {
            k.SetValue("DisplayName", AppName);
            k.SetValue("DisplayVersion", InstalledVersion(dir) ?? Build.Version);
            k.SetValue("Publisher", "EY4O");
            k.SetValue("DisplayIcon", launcher);
            k.SetValue("InstallLocation", dir);
            k.SetValue("UninstallString", "\"" + un + "\"");
            k.SetValue("QuietUninstallString", "\"" + un + "\" /S");
            k.SetValue("URLInfoAbout", Url);
            k.SetValue("HelpLink", Url + "#readme");
            k.SetValue("NoModify", 1, RegistryValueKind.DWord);
            k.SetValue("NoRepair", 1, RegistryValueKind.DWord);
            k.SetValue("EstimatedSize", (int)Math.Min(int.MaxValue, kb), RegistryValueKind.DWord);
            k.SetValue("InstallDate", DateTime.Now.ToString("yyyyMMdd"));
        }
    }

    // The Gallery keeps running.lock open while it runs: a file nobody has open can be opened unshared.
    static bool LockFree(string path)
    {
        if (!File.Exists(path)) return true;
        try
        {
            using (new FileStream(path, FileMode.Open, FileAccess.ReadWrite, FileShare.None)) { }
            return true;
        }
        catch (IOException) { return false; }
        catch (UnauthorizedAccessException) { return false; }
    }

    static bool WaitFree(string path, int seconds)
    {
        for (int i = 0; i <= seconds * 4; i++)
        {
            if (LockFree(path)) return true;
            if (i < seconds * 4) Thread.Sleep(250);
        }
        return false;
    }

    // ------------------------------------------------------------------------------------------------ uninstalling
    static int Uninstall(Options o)
    {
        string me = Assembly.GetExecutingAssembly().Location;
        if (o.From == null)
        {
            string dir = Path.GetDirectoryName(me);
            bool cut = Ours(dir);  // (a setup was stopped half-way: what's there is a Gallery's, whole or not)
            if (!cut && (!File.Exists(Path.Combine(dir, AppName + ".exe")) || !GalleryIn(dir)))
            {
                Tell(o, "There's no Gallery beside this uninstaller.", true);
                return 1;
            }
            if (!o.Silent)
            {
                bool? delete = AskUninstall(DataDir(o));
                if (delete == null) return 0;
                o.DeleteData = delete.Value;
            }
            if (!WaitFree(Path.Combine(dir, "running.lock"), o.Silent ? 30 : 0))
            {
                Tell(o, "The Gallery is open: close it (and its tray icon), then uninstall it again.", true);
                return 1;
            }
            if (cut && !LockFree(Path.Combine(dir, Work, "setup.txt")))
            {
                Tell(o, "Setup is working in this folder: let it finish, then uninstall the Gallery.", true);
                return 1;
            }
            // run from a copy elsewhere, so this folder (this program too) can go
            string copy = Path.Combine(Path.GetTempPath(), "mlg-uninstall-" + Guid.NewGuid().ToString("N").Substring(0, 8) + ".exe");
            File.Copy(me, copy);
            var args = new StringBuilder("--from=" + Q(dir) + " --parent=" + Process.GetCurrentProcess().Id);
            if (o.Silent) args.Append(" /S");
            if (o.DeleteData) args.Append(" --delete-data");
            if (o.NoRegistry) args.Append(" --no-registry");
            args.Append(" --start-menu=" + Q(o.StartMenu)).Append(" --desktop=" + Q(o.Desktop));
            if (o.Data != null) args.Append(" --data=" + Q(o.Data));
            Process.Start(new ProcessStartInfo(copy, args.ToString()) { UseShellExecute = false, CreateNoWindow = true });
            return 0;
        }
        try { if (o.Parent > 0) Process.GetProcessById(o.Parent).WaitForExit(10000); }  // (the first one, from the folder, ends)
        catch (ArgumentException) { }  // (ended already)
        string target = Path.GetFullPath(o.From).TrimEnd('\\');
        string error = null;
        for (int tries = 0; tries < 20; tries++)  // (a file still held a moment: the program that just ended, an antivirus look)
        {
            try
            {
                if (Directory.Exists(target)) RemoveGallery(target);
                error = null;
                break;
            }
            catch (Exception ex)
            {
                error = ex.Message;
                Thread.Sleep(500);
            }
        }
        foreach (string folder in new[] { o.StartMenu, o.Desktop })
            RemoveShortcut(Path.Combine(folder, AppName + ".lnk"), target);
        if (!o.NoRegistry)
        {
            try
            {
                using (RegistryKey k = Registry.CurrentUser.OpenSubKey(RegKey))
                    if (k != null && string.Equals(((string)k.GetValue("InstallLocation") ?? "").TrimEnd('\\'), target, StringComparison.OrdinalIgnoreCase))
                    {
                        k.Close();
                        Registry.CurrentUser.DeleteSubKeyTree(RegKey, false);
                    }
            }
            catch (Exception) { }
        }
        if (!o.NoRegistry)  // starting at sign-in, when it's this Gallery that does
        {
            try
            {
                using (RegistryKey k = Registry.CurrentUser.OpenSubKey(@"Software\Microsoft\Windows\CurrentVersion\Run", true))
                    if (k != null && (k.GetValue(AppName) as string ?? "").StartsWith("\"" + target + "\\", StringComparison.OrdinalIgnoreCase))
                        k.DeleteValue(AppName, false);
            }
            catch (Exception) { }
        }
        if (o.DeleteData)
        {
            string data = DataDir(o);
            if (File.Exists(Path.Combine(data, "library.db")) || File.Exists(Path.Combine(data, "settings.json")))  // (only ever the Gallery's own)
            {
                try { RemoveData(data); }
                catch (Exception ex) { error = error ?? ("its data folder couldn't all go: " + ex.Message); }
            }
        }
        if (error != null) Tell(o, "The Gallery was mostly removed, but " + target + " couldn't all go: " + error, true);
        else if (!o.Silent) Tell(o, "Model Librarian Gallery is uninstalled." + (o.DeleteData ? "" : " Its index, thumbnails and settings are still in " + DataDir(o) + ", for a later install."), false);
        // this copy goes once it's ended
        Process.Start(new ProcessStartInfo("cmd.exe", "/c ping -n 3 127.0.0.1 >nul & del /f /q " + Q(Assembly.GetExecutingAssembly().Location))
        {
            UseShellExecute = false, CreateNoWindow = true, WindowStyle = ProcessWindowStyle.Hidden
        });
        return error == null ? 0 : 1;
    }

    static void RemoveGallery(string dir)
    {
        if (Ours(dir)) Clear(dir);
        foreach (string part in Parts)
            if (Exists(Path.Combine(dir, part))) Wipe(Path.Combine(dir, part));
        if (Directory.GetFileSystemEntries(dir).Length == 0) Directory.Delete(dir);  // (anything of yours put in it stays, and the folder with it)
    }

    // What the Gallery keeps in its data folder, by name: anything else in there is someone's own, and stays (MLG_DATA can be any folder).
    static readonly string[] DataFolders = { "thumbs", "backups", "webview", "tailscale-cert" };
    static readonly string[] DataFiles = { "library.db", "library.db-wal", "library.db-shm", "library.db-journal", "settings.json", "update.json", "window.json",
                                           "libraries.json", "gallery.lock", "settings.json.*.tmp", "update.json.*.tmp", "window.json.*.tmp", "libraries.json.*.tmp" };

    static void RemoveData(string data)
    {
        foreach (string name in DataFolders)
            if (Directory.Exists(Path.Combine(data, name))) Directory.Delete(Path.Combine(data, name), true);
        foreach (string name in DataFiles)
            foreach (string f in Directory.GetFiles(data, name)) File.Delete(f);
        if (Directory.GetFileSystemEntries(data).Length == 0) Directory.Delete(data);
    }

    // Only a shortcut to this Gallery (not one to a checkout or another copy).
    static void RemoveShortcut(string lnk, string dir)
    {
        if (!File.Exists(lnk)) return;
        try
        {
            Type t = Type.GetTypeFromProgID("WScript.Shell");
            object shell = Activator.CreateInstance(t);
            object sc = t.InvokeMember("CreateShortcut", BindingFlags.InvokeMethod, null, shell, new object[] { lnk });
            string target = (string)sc.GetType().InvokeMember("TargetPath", BindingFlags.GetProperty, null, sc, null);
            if (target != null && target.StartsWith(dir + "\\", StringComparison.OrdinalIgnoreCase)) File.Delete(lnk);
        }
        catch (Exception) { }
    }

    static string DataDir(Options o)
    {
        if (!string.IsNullOrEmpty(o.Data)) return o.Data;
        string env = Environment.GetEnvironmentVariable("MLG_DATA");
        return !string.IsNullOrEmpty(env) ? env : Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), AppName);
    }

    static bool? AskUninstall(string data, string snapshot = null)
    {
        var f = new Form
        {
            Text = "Uninstall " + AppName, FormBorderStyle = FormBorderStyle.FixedDialog, MaximizeBox = false, MinimizeBox = false,
            StartPosition = FormStartPosition.CenterScreen, Font = SystemFonts.MessageBoxFont, Icon = Icon.ExtractAssociatedIcon(Assembly.GetExecutingAssembly().Location)
        };
        int w = f.Font.Height * 30;
        var box = new CheckBox { Text = "Also delete its index, thumbnails and settings", AutoSize = true, Margin = new Padding(0, 12, 0, 0) };
        var path = Text_(data, w);
        path.ForeColor = SystemColors.GrayText;
        path.Margin = new Padding(f.Font.Height + 2, 0, 0, 0);
        var go = new Button { Text = "Uninstall", DialogResult = DialogResult.OK, AutoSize = true, Padding = new Padding(8, 2, 8, 2) };
        var no = new Button { Text = "Cancel", DialogResult = DialogResult.Cancel, AutoSize = true, Padding = new Padding(8, 2, 8, 2) };
        Column(f, w, new Control[] { Text_("Remove " + AppName + " from this PC?", w), Text_("Your pictures and videos, and your libraries, are never touched.", w), box, path }, new[] { no, go });
        f.AcceptButton = go;
        f.CancelButton = no;
        if (snapshot != null) { Snap(f, snapshot); return null; }
        if (f.ShowDialog() != DialogResult.OK) return null;
        return box.Checked;
    }

    // A window laid out to its font (and so to the screen's scaling): the controls in a column `width` wide, the buttons under them on the right.
    static void Column(Form f, int width, Control[] rows, Button[] buttons)
    {
        var col = new FlowLayoutPanel { FlowDirection = FlowDirection.TopDown, WrapContents = false, AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink, Padding = new Padding(f.Font.Height) };
        foreach (Control c in rows) col.Controls.Add(c);
        var bar = new FlowLayoutPanel { FlowDirection = FlowDirection.RightToLeft, AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink, MinimumSize = new Size(width, 0), Margin = new Padding(0, f.Font.Height, 0, 0) };
        foreach (Button b in buttons) bar.Controls.Add(b);
        col.Controls.Add(bar);
        f.Controls.Add(col);
        f.AutoSize = true;
        f.AutoSizeMode = AutoSizeMode.GrowAndShrink;
    }

    static Label Text_(string text, int width)
    {
        return new Label { Text = text, AutoSize = true, MaximumSize = new Size(width, 0), Margin = new Padding(0, 0, 0, 6) };
    }

    static void Tell(Options o, string text, bool error)
    {
        if (o.Silent) { if (error) Console.Error.WriteLine(text); return; }
        MessageBox.Show(text, AppName, MessageBoxButtons.OK, error ? MessageBoxIcon.Warning : MessageBoxIcon.Information);
    }

    static string Q(string s) { return "\"" + s.TrimEnd('\\') + "\""; }

    // A window drawn into a picture: shown off the screen and off the taskbar for a moment, never where it can be seen.
    static void Snap(Form f, string png)
    {
        f.StartPosition = FormStartPosition.Manual;
        f.Location = new Point(-32000, -32000);
        f.ShowInTaskbar = false;
        f.Shown += delegate
        {
            Application.DoEvents();
            using (var bmp = new Bitmap(f.Width, f.Height))
            {
                f.DrawToBitmap(bmp, new Rectangle(0, 0, f.Width, f.Height));
                bmp.Save(png, System.Drawing.Imaging.ImageFormat.Png);
            }
            f.Close();
        };
        Application.Run(f);
    }

#if !UNINSTALLER
    // ------------------------------------------------------------------------------------------------ the setup window
    class SetupForm : Form
    {
        readonly Options o;
        readonly TextBox dir;
        readonly CheckBox desktop, launch;
        readonly ProgressBar bar;
        readonly Label status, note;
        readonly Button go, cancel, change;
        bool busy;

        public SetupForm(Options options)
        {
            o = options;
            Text = AppName + " " + Build.Version + " Setup";
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = false;
            StartPosition = FormStartPosition.CenterScreen;
            Font = SystemFonts.MessageBoxFont;
            Icon = Icon.ExtractAssociatedIcon(Assembly.GetExecutingAssembly().Location);
            int w = Font.Height * 34;
            var title = Text_(AppName + " " + Build.Version, w);
            title.Font = new Font(Font.FontFamily, Font.Size * 1.6f, FontStyle.Bold);
            var lede = Text_("Browse every image and video you've generated, and see what made each one.", w);
            lede.Margin = new Padding(0, 0, 0, Font.Height);
            var where = Text_("Installed for you alone (no administrator needed), in:", w);
            change = new Button { Text = "Change…", AutoSize = true, Padding = new Padding(6, 0, 6, 0), Margin = new Padding(6, 0, 0, 0) };
            dir = new TextBox { Text = o.Dir, Margin = new Padding(0, 1, 0, 0) };
            var row = new FlowLayoutPanel { AutoSize = true, WrapContents = false, Margin = new Padding(0, 0, 0, Font.Height / 2) };
            row.Controls.Add(dir);
            row.Controls.Add(change);
            change.Click += delegate
            {
                using (var d = new FolderBrowserDialog { Description = "The folder for the Gallery (a folder of its own)", SelectedPath = dir.Text })
                    if (d.ShowDialog(this) == DialogResult.OK)
                        dir.Text = string.Equals(Path.GetFileName(d.SelectedPath), AppName, StringComparison.OrdinalIgnoreCase) ? d.SelectedPath : Path.Combine(d.SelectedPath, AppName);
            };
            dir.TextChanged += delegate { Paint_(); };
            desktop = new CheckBox { Text = "Add a desktop shortcut", AutoSize = true };
            launch = new CheckBox { Text = "Start the Gallery when it's done", Checked = true, AutoSize = true };
            note = Text_("", w);
            note.ForeColor = SystemColors.GrayText;
            note.Margin = new Padding(0, Font.Height / 2, 0, 0);
            bar = new ProgressBar { Size = new Size(w, Font.Height), Visible = false, Margin = new Padding(0, Font.Height / 2, 0, 0) };
            status = Text_("", w);
            go = new Button { Text = "Install", AutoSize = true, Padding = new Padding(10, 2, 10, 2) };
            cancel = new Button { Text = "Cancel", AutoSize = true, Padding = new Padding(10, 2, 10, 2) };
            cancel.Click += delegate { Close(); };
            FormClosing += (s, e) => { if (busy && e.CloseReason == CloseReason.UserClosing) e.Cancel = true; };  // (not half-way through)
            go.Click += delegate { Start(); };
            Column(this, w, new Control[] { title, lede, where, row, desktop, launch, note, bar, status }, new[] { cancel, go });
            Load += delegate { dir.Width = w - change.Width - change.Margin.Left; };
            AcceptButton = go;
            ActiveControl = go;
            Paint_();
        }

        void Paint_()
        {
            string d = dir.Text.Trim(), v = InstalledVersion(d);
            go.Text = v == null ? "Install" : v == Build.Version ? "Reinstall" : "Update";
            note.Text = (v == null ? "" : "Version " + v + " is there now: it's replaced (close the Gallery first). ")
                      + "Your index, thumbnails and settings live apart from the program and stay as they are.";
        }

        void Start()
        {
            try { o.Dir = Path.GetFullPath(dir.Text.Trim()).TrimEnd('\\'); }
            catch (Exception) { status.Text = "That isn't a folder's path."; return; }
            o.DesktopShortcut = desktop.Checked;
            o.NoLaunch = !launch.Checked;
            foreach (Control c in new Control[] { go, cancel, change, dir, desktop, launch }) c.Enabled = false;
            busy = true;
            bar.Visible = true;
            var t = new Thread(() =>
            {
                string err = Install(o, (p, s) => BeginInvoke((Action)(() => { bar.Value = Math.Min(100, p); status.Text = s; })));
                BeginInvoke((Action)(() =>
                {
                    busy = false;
                    cancel.Enabled = true;
                    if (err == null)
                    {
                        status.Text = o.NoLaunch ? "Installed. It's in the Start menu." : "Installed: the Gallery is starting.";
                        cancel.Text = "Close";
                        AcceptButton = cancel;
                        cancel.Focus();
                        if (!o.NoLaunch) { var timer = new System.Windows.Forms.Timer { Interval = 1500 }; timer.Tick += delegate { Close(); }; timer.Start(); }
                    }
                    else
                    {
                        bar.Visible = false;
                        status.Text = "";
                        MessageBox.Show(this, err, AppName, MessageBoxButtons.OK, MessageBoxIcon.Warning);
                        foreach (Control c in new Control[] { go, change, dir, desktop, launch }) c.Enabled = true;
                    }
                }));
            });
            t.IsBackground = true;
            t.Start();
        }
    }
#endif
}
