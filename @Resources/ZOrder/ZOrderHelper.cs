// WeeklyCalendar z-order helper.
//
// Rainmeter keeps "On Desktop" skins (ZPos=-2) visible in "Show desktop" mode by making
// them topmost. Windows 11 often enters that mode just by clicking the desktop, so a
// dialog opened from there (e.g. "Empty Recycle Bin") appears behind the calendar.
//
// While Rainmeter is in that mode, this helper moves those skins just below the window
// that becomes active (so dialogs and windows are always above the calendar) and puts
// them back when the desktop is active again. Outside that mode it does nothing.
// Window classes and z-order rules follow Rainmeter's System.cpp / Skin.cpp.
// KeepDialogsOnTop=0 turns this off: the skin then leaves NoZOrder.txt next to the helper.
//
// It also keeps what is typed in the skin's text boxes. The InputText plugin gives the
// skin the text only on Enter: a click elsewhere (e.g. on the card's Save) closes the box
// and drops it. While Typed.txt exists next to this helper (the skin creates it when it
// opens a box and deletes it when the box closes), the text of the Rainmeter text box that
// has the keyboard is copied into it, after a "WC" line (see edit.typedTake in Calendar.lua).
// When the skin wrote END in it, the cursor goes after the text first: the plugin selects
// the text it shows, and typing on after a click (e.g. on Task) would replace it. The box is
// read only while it has the keyboard (the plugin selects the text when it gets it), and a
// box that becomes empty is copied only when it stays so: a closing box reads as empty for
// a moment. Ctrl+Backspace, which types a DEL character in the plugin's box (a WinForms text
// box), deletes the word before the cursor instead, as in other text boxes.
// Shift+Enter in a multiline box (description, details) inserts a new line instead of
// closing the box (WinForms treats Shift+Enter as the form's AcceptButton by default).
//
// And it lets the skin follow the cursor while its resize grip is held: Rainmeter tells a
// skin only where the mouse was pressed and released. While Resize.txt exists (the skin
// creates it, with its config name, when the grip is pressed), the cursor position over the
// skin's window is sent to Calendar.lua (ResizeMove) the way Rainmeter.exe sends bangs.
//
// And it tells the skin when a drag of its window ends (Rainmeter tells a skin nothing then,
// and its KeepOnScreen lets the skin end up under the taskbar): KeepInWorkArea puts it back.
//
// And it suggests places while the place of an event is typed, as Google Calendar does:
// while Places.txt exists (the skin writes it when it opens that box), what is typed there
// is searched on photon.komoot.io (OpenStreetMap data) a moment after the typing stops, and
// the places found go to PlacesOut.txt for the skin (PlaceList). While they show, Up and
// Down choose one (PlaceSel), Enter puts the chosen one in the box before the plugin gets
// the Enter, and Esc hides them.
//
// Built on first load by launch.cmd with the C# compiler included in Windows (.NET 4,
// C# 5 syntax only). It exits by itself when Rainmeter closes.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.Net;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Win32;

static class ZOrderHelper
{
    delegate void WinEventProc(IntPtr hook, uint ev, IntPtr hwnd, int idObject, int idChild, uint thread, uint time);
    delegate bool EnumProc(IntPtr hwnd, IntPtr param);
    delegate IntPtr KeyboardProc(int code, IntPtr wp, IntPtr lp);

    [DllImport("user32.dll")] static extern IntPtr SetWinEventHook(uint min, uint max, IntPtr mod, WinEventProc proc, uint pid, uint tid, uint flags);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern IntPtr FindWindow(string cls, string name);
    [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] static extern IntPtr GetWindow(IntPtr hwnd, uint cmd);
    [DllImport("user32.dll")] static extern int GetWindowLong(IntPtr hwnd, int index);
    [DllImport("user32.dll")] static extern bool IsWindow(IntPtr hwnd);
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr hwnd);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetClassName(IntPtr hwnd, StringBuilder buf, int max);
    [DllImport("user32.dll")] static extern bool SetWindowPos(IntPtr hwnd, IntPtr after, int x, int y, int cx, int cy, uint flags);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr hwnd, out uint pid);
    [DllImport("user32.dll")] static extern bool EnumChildWindows(IntPtr parent, EnumProc proc, IntPtr param);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern IntPtr SendMessageTimeout(IntPtr hwnd, uint msg, IntPtr wp, IntPtr lp, uint flags, uint ms, out IntPtr result);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern IntPtr SendMessageTimeout(IntPtr hwnd, uint msg, IntPtr wp, StringBuilder lp, uint flags, uint ms, out IntPtr result);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern IntPtr SendMessageTimeout(IntPtr hwnd, uint msg, IntPtr wp, string lp, uint flags, uint ms, out IntPtr result);
    [DllImport("user32.dll")] static extern IntPtr SendMessageTimeout(IntPtr hwnd, uint msg, IntPtr wp, ref COPYDATASTRUCT lp, uint flags, uint ms, out IntPtr result);
    [DllImport("user32.dll")] static extern bool GetCursorPos(out POINT p);
    [DllImport("user32.dll")] static extern IntPtr WindowFromPoint(POINT p);
    [DllImport("user32.dll")] static extern IntPtr GetAncestor(IntPtr hwnd, uint flags);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetWindowText(IntPtr hwnd, StringBuilder s, int n);
    [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr hwnd, out RECT r);
    [DllImport("user32.dll")] static extern bool GetGUIThreadInfo(uint thread, ref GUITHREADINFO info);
    [DllImport("user32.dll")] static extern IntPtr SetWindowsHookEx(int id, KeyboardProc proc, IntPtr mod, uint thread);
    [DllImport("user32.dll")] static extern bool UnhookWindowsHookEx(IntPtr hook);
    [DllImport("user32.dll")] static extern IntPtr CallNextHookEx(IntPtr hook, int code, IntPtr wp, IntPtr lp);
    [DllImport("user32.dll")] static extern short GetAsyncKeyState(int key);
    [DllImport("user32.dll")] static extern int GetMessage(out MSG msg, IntPtr hwnd, uint min, uint max);
    [DllImport("user32.dll")] static extern bool PeekMessage(out MSG msg, IntPtr hwnd, uint min, uint max, uint remove);
    [DllImport("user32.dll")] static extern bool PostMessage(IntPtr hwnd, uint msg, IntPtr wp, IntPtr lp);
    [DllImport("user32.dll")] static extern bool PostThreadMessage(uint thread, uint msg, IntPtr wp, IntPtr lp);
    [DllImport("kernel32.dll")] static extern uint GetCurrentThreadId();
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)] static extern IntPtr GetModuleHandle(string name);

    [StructLayout(LayoutKind.Sequential)] struct POINT { public int X, Y; }
    [StructLayout(LayoutKind.Sequential)] struct MSG { public IntPtr hwnd; public uint message; public IntPtr wParam, lParam; public uint time; public POINT pt; }
    [StructLayout(LayoutKind.Sequential)] struct RECT { public int Left, Top, Right, Bottom; }
    [StructLayout(LayoutKind.Sequential)] struct COPYDATASTRUCT { public IntPtr dwData; public int cbData; public IntPtr lpData; }
    [StructLayout(LayoutKind.Sequential)] struct GUITHREADINFO
    {
        public int cbSize, flags;
        public IntPtr hwndActive, hwndFocus, hwndCapture, hwndMenuOwner, hwndMoveSize, hwndCaret;
        public RECT rcCaret;
    }

    const uint EVENT_SYSTEM_FOREGROUND = 3;
    const uint EVENT_SYSTEM_MOVESIZEEND = 0x000B;
    const uint GW_HWNDPREV = 3;
    const int GWL_EXSTYLE = -20;
    const int WS_EX_TOPMOST = 0x8;
    const int GWL_STYLE = -16;
    const int ES_PASSWORD = 0x20;
    const uint WM_SETTEXT = 0x000C, WM_GETTEXT = 0x000D, WM_GETTEXTLENGTH = 0x000E, EM_GETSEL = 0x00B0, EM_SETSEL = 0x00B1, EM_SCROLLCARET = 0x00B7, BM_CLICK = 0x00F5, WM_CHAR = 0x0102;
    const uint SMTO_ABORTIFHUNG = 0x2;
    const uint WM_COPYDATA = 0x004A, GA_ROOT = 2;
    static readonly IntPtr HWND_TOPMOST = new IntPtr(-1);
    static readonly IntPtr HWND_NOTOPMOST = new IntPtr(-2);
    // Same flags Rainmeter uses: SWP_NOSENDCHANGING bypasses the skin's own z-order lock.
    const uint FLAGS = 0x0001 | 0x0002 | 0x0010 | 0x0200 | 0x0400; // NOSIZE|NOMOVE|NOACTIVATE|NOOWNERZORDER|NOSENDCHANGING

    static readonly HashSet<string> Ignored = new HashSet<string> {
        "Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "RainmeterMeterWindow",
        "RainmeterSystem", "RainmeterTrayClass", "#32768", "NotifyIconOverflowWindow",
        "TopLevelWindowForOverflowXamlIsland", "Windows.UI.Core.CoreWindow", "ForegroundStaging",
        "MultitaskingViewFrame", "XamlExplorerHostIslandWindow", "XamlExplorerHostIslandWindow_WASDK",
    };

    static readonly List<IntPtr> lowered = new List<IntPtr>();
    static WinEventProc hookProc; // referenced so the delegate is not garbage collected
    static WinEventProc movedProc;
    static int missing;
    static uint rainmeterPid;

    static readonly string typedPath = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "Typed.txt");
    static readonly string noZOrderPath = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "NoZOrder.txt");
    static IntPtr typedBox;  // the box and the text last copied
    static string typedText;
    static IntPtr seenBox;   // the box whose hook was already refreshed
    static IntPtr caretBox;  // the box whose cursor went after its text, and until when to keep it there
    static string caretText;
    static int caretUntil;
    static IntPtr emptyBox;  // a box seen empty once (copied when seen so again)
    static readonly string resizePath = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "Resize.txt");
    static IntPtr resizeSkin; // the window of the skin being resized and the bang last sent
    static string resizeSent;

    [STAThread]
    static void Main()
    {
        // An older build (WeeklyCalendarZOrder<N>.exe, see launch.cmd) still running gives way
        string me = Process.GetCurrentProcess().ProcessName;
        foreach (var p in Process.GetProcesses())
        {
            try
            {
                if (p.ProcessName.StartsWith("WeeklyCalendarZOrder") && p.ProcessName != me)
                {
                    p.Kill();
                    p.WaitForExit(2000);
                }
            }
            catch (Exception) { }
        }
        bool first;
        using (var mutex = new Mutex(true, @"Local\WeeklyCalendarZOrderHelper", out first))
        {
            if (!first) return;
            hookProc = (h, e, hwnd, o, c, t, tm) => Check();
            SetWinEventHook(EVENT_SYSTEM_FOREGROUND, EVENT_SYSTEM_FOREGROUND, IntPtr.Zero, hookProc, 0, 0, 0);
            movedProc = (h, e, hwnd, o, c, t, tm) => { if (o == 0) Moved(hwnd); };
            SetWinEventHook(EVENT_SYSTEM_MOVESIZEEND, EVENT_SYSTEM_MOVESIZEEND, IntPtr.Zero, movedProc, 0, 0, 0);
            var timer = new System.Windows.Forms.Timer();
            timer.Interval = 250;
            timer.Tick += delegate { Check(); };
            timer.Start();
            // The fast timer runs only while Typed.txt or Resize.txt exists: the skin creates one
            // when it opens a box or when the grip is pressed. A watcher wakes it at once; Check()
            // does too (every 250 ms) in case the watcher missed the file.
            typing = new System.Windows.Forms.Timer();
            typing.Interval = 40;
            typing.Tick += delegate
            {
                bool typed = CopyTyped();
                bool resizing = FollowResize();
                if (!typed && !resizing) typing.Stop();
            };
            sync = new Control();
            IntPtr handle = sync.Handle; // (creates the window on this thread: the events arrive here)
            keyProc = OnKey;
            ServicePointManager.SecurityProtocol |= (SecurityProtocolType)3072; // TLS 1.2
            var watcher = new FileSystemWatcher(AppDomain.CurrentDomain.BaseDirectory);
            watcher.NotifyFilter = NotifyFilters.FileName | NotifyFilters.LastWrite;
            watcher.SynchronizingObject = sync;
            FileSystemEventHandler wake = delegate { WakeTyping(); };
            watcher.Created += wake;
            watcher.Changed += wake;
            watcher.Renamed += delegate { WakeTyping(); };
            watcher.Deleted += wake;
            watcher.EnableRaisingEvents = true;
            WakeTyping();
            SessionSwitchEventHandler onSwitch = delegate(object s, SessionSwitchEventArgs e)
            {
                if (e.Reason == SessionSwitchReason.SessionUnlock) Post(delegate { RefreshHook(); });
            };
            PowerModeChangedEventHandler onPower = delegate(object s, PowerModeChangedEventArgs e)
            {
                if (e.Mode == PowerModes.Resume) Post(delegate { RefreshHook(); });
            };
            SystemEvents.SessionSwitch += onSwitch;
            SystemEvents.PowerModeChanged += onPower;
            try { Application.Run(); }
            finally
            {
                DisposeToast();
                SystemEvents.SessionSwitch -= onSwitch;
                SystemEvents.PowerModeChanged -= onPower;
            }
        }
    }

    // The text box (not a password) of a Rainmeter window, or zero
    static IntPtr TextBoxOf(IntPtr window)
    {
        IntPtr found = IntPtr.Zero;
        EnumChildWindows(window, (w, p) =>
        {
            string cls = ClassOf(w);
            if ((cls.Equals("Edit", StringComparison.OrdinalIgnoreCase) || cls.IndexOf(".EDIT.", StringComparison.OrdinalIgnoreCase) >= 0)
                && (GetWindowLong(w, GWL_STYLE) & ES_PASSWORD) == 0)
            {
                found = w;
                return false;
            }
            return true;
        }, IntPtr.Zero);
        return found;
    }

    // The hidden OK button (AcceptButton) of InputText's InputBox, or zero
    static IntPtr OkButtonOf(IntPtr window)
    {
        IntPtr found = IntPtr.Zero;
        EnumChildWindows(window, (w, p) =>
        {
            string cls = ClassOf(w);
            if ((cls.Equals("Button", StringComparison.OrdinalIgnoreCase) || cls.IndexOf(".BUTTON.", StringComparison.OrdinalIgnoreCase) >= 0)
                && TextOf(w) == "OK")
            {
                found = w;
                return false;
            }
            return true;
        }, IntPtr.Zero);
        return found;
    }

    static string TextOf(IntPtr box)
    {
        IntPtr len;
        if (SendMessageTimeout(box, WM_GETTEXTLENGTH, IntPtr.Zero, IntPtr.Zero, SMTO_ABORTIFHUNG, 200, out len) == IntPtr.Zero) return null;
        var sb = new StringBuilder(len.ToInt32() + 1);
        IntPtr got;
        if (SendMessageTimeout(box, WM_GETTEXT, new IntPtr(sb.Capacity), sb, SMTO_ABORTIFHUNG, 200, out got) == IntPtr.Zero) return null;
        return sb.ToString();
    }

    // The window that has the keyboard in a thread
    static IntPtr FocusOf(uint thread)
    {
        var info = new GUITHREADINFO();
        info.cbSize = Marshal.SizeOf(info);
        return GetGUIThreadInfo(thread, ref info) ? info.hwndFocus : IntPtr.Zero;
    }

    static void CaretToEnd(IntPtr box, string text)
    {
        IntPtr r;
        SendMessageTimeout(box, EM_SETSEL, new IntPtr(text.Length), new IntPtr(text.Length), SMTO_ABORTIFHUNG, 200, out r);
        SendMessageTimeout(box, EM_SCROLLCARET, IntPtr.Zero, IntPtr.Zero, SMTO_ABORTIFHUNG, 200, out r);
    }

    // Ctrl+Backspace typed DEL characters: each deletes itself and the word before it
    static string DeleteWords(IntPtr box, string text)
    {
        int caret = 0;
        for (int i = text.IndexOf('\x7f'); i >= 0; i = text.IndexOf('\x7f'))
        {
            int j = i;
            while (j > 0 && char.IsWhiteSpace(text[j - 1])) j--;
            while (j > 0 && !char.IsWhiteSpace(text[j - 1])) j--;
            text = text.Substring(0, j) + text.Substring(i + 1);
            caret = j;
        }
        IntPtr r;
        SendMessageTimeout(box, WM_SETTEXT, IntPtr.Zero, text, SMTO_ABORTIFHUNG, 200, out r);
        SendMessageTimeout(box, EM_SETSEL, new IntPtr(caret), new IntPtr(caret), SMTO_ABORTIFHUNG, 200, out r);
        return text;
    }

    // True when all the text of the box is selected
    static bool SelectsAll(IntPtr box, string text)
    {
        IntPtr sel;
        if (text.Length == 0 || SendMessageTimeout(box, EM_GETSEL, IntPtr.Zero, IntPtr.Zero, SMTO_ABORTIFHUNG, 200, out sel) == IntPtr.Zero) return false;
        long s = sel.ToInt64();
        return (s & 0xFFFF) == 0 && ((s >> 16) & 0xFFFF) == text.Length;
    }

    static System.Windows.Forms.Timer typing; // copies Typed.txt / follows Resize.txt (40 ms)

    // Starts the typing timer when one of its files exists (it stops itself when neither does)
    static void WakeTyping()
    {
        bool typedNow = File.Exists(typedPath);
        bool undoNow = File.Exists(undoPath);
        bool redoNow = File.Exists(redoPath);
        bool keysNow = File.Exists(keysPath);
        if (keysNow)
        {
            try
            {
                DateTime wt = File.GetLastWriteTimeUtc(keysPath);
                if (!hasKeys || wt != keysWriteTime)
                {
                    string[] kl = File.ReadAllText(keysPath, Utf8).Replace("\r", "").Split('\n');
                    string cfgName = kl.Length > 0 ? kl[0].Trim() : "";
                    if (cfgName != "" && !cfgName.Contains("\""))
                    {
                        keysConfig = cfgName;
                        keysCardOpen = kl.Length > 1 && kl[1].Trim() == "card";
                        keysWriteTime = wt;
                    }
                    else keysNow = false;
                }
            }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
        }
        else
        {
            keysCardOpen = false;
            keysWriteTime = DateTime.MinValue;
        }
        bool opened = (typedNow && !hasTyped) || (undoNow && !hasUndo) || (redoNow && !hasRedo) || (keysNow && !hasKeys);
        bool wasOn = hookOn;
        hasTyped = typedNow;
        hasUndo = undoNow;
        hasRedo = redoNow;
        hasKeys = keysNow;
        UpdateHook();
        if (opened && wasOn && hookOn) RefreshHook();
        if (typing != null && !typing.Enabled && (typedNow || File.Exists(resizePath))) typing.Start();
        CheckNotify();
    }

    // False when there is nothing to copy (no Typed.txt): the timer may stop
    static bool CopyTyped()
    {
        if (rainmeterPid == 0 || !File.Exists(typedPath))
        {
            hasTyped = false;
            typedBox = IntPtr.Zero;
            seenBox = IntPtr.Zero;
            hookFresh = false;
            PlacesEnd();
            FindEnd();
            UpdateHook();
            return false;
        }
        hasTyped = true;
        UpdateHook();
        IntPtr fg = GetForegroundWindow();
        uint pid;
        uint thread = GetWindowThreadProcessId(fg, out pid);
        if (fg == IntPtr.Zero || pid != rainmeterPid || ClassOf(fg) == "RainmeterMeterWindow") return true;
        IntPtr box = TextBoxOf(fg);
        if (box == IntPtr.Zero || FocusOf(thread) != box) return true;
        if (box != seenBox)
        {
            seenBox = box;
            if (hookFresh) hookFresh = false;
            else if (hookOn) RefreshHook();
        }
        string text = TextOf(box);
        if (text == null) return true;
        if (text.IndexOf('\x7f') >= 0) text = DeleteWords(box, text);
        PlacesTick(box, text);
        try
        {
            // (no copy in it: the skin opened another box since the last one)
            string had = File.ReadAllText(typedPath);
            bool copied = had.StartsWith("WC\n");
            if (had == "END")
            {
                CaretToEnd(box, text);
                caretBox = box;
                caretText = text;
                caretUntil = Environment.TickCount + 250;
            }
            else if (box == caretBox && text == caretText && Environment.TickCount - caretUntil < 0 && SelectsAll(box, text))
            {
                CaretToEnd(box, text); // the plugin selected it again
            }
            if (box == typedBox && text == typedText && copied)
            {
                FindTick(box, text);
                return true;
            }
            if (text != "") emptyBox = IntPtr.Zero;
            else if (copied && had.Length > 3 && box != emptyBox)
            {
                emptyBox = box;
                FindTick(box, text);
                return true;
            }
            byte[] data = new UTF8Encoding(false).GetBytes("WC\n" + text);
            // Truncate: never creates the file the skin has deleted
            using (var f = new FileStream(typedPath, FileMode.Truncate, FileAccess.Write, FileShare.ReadWrite | FileShare.Delete))
            {
                f.Write(data, 0, data.Length);
            }
            typedBox = box;
            typedText = text;
        }
        catch (IOException) { }
        catch (UnauthorizedAccessException) { }
        FindTick(box, text);
        return true;
    }

    // False when there is nothing to follow (no Resize.txt): the timer may stop
    static bool FollowResize()
    {
        if (rainmeterPid == 0 || !File.Exists(resizePath))
        {
            resizeSkin = IntPtr.Zero;
            resizeSent = null;
            return false;
        }
        POINT p;
        if (!GetCursorPos(out p)) return true;
        if (resizeSkin == IntPtr.Zero || !IsWindow(resizeSkin))
        {
            // The grip was just pressed: the window under the cursor is the skin's
            IntPtr w = GetAncestor(WindowFromPoint(p), GA_ROOT);
            uint pid;
            GetWindowThreadProcessId(w, out pid);
            if (pid != rainmeterPid || ClassOf(w) != "RainmeterMeterWindow") return true;
            resizeSkin = w;
        }
        string config;
        try { config = File.ReadAllText(resizePath).Trim(); }
        catch (IOException) { return true; }
        catch (UnauthorizedAccessException) { return true; }
        RECT r;
        if (config == "" || config.Contains("\"") || !GetWindowRect(resizeSkin, out r)) return true;
        string bang = string.Format("!CommandMeasure MeasureScript \"ResizeMove({0}, {1}, {2}, {3})\" \"{4}\"",
            p.X - r.Left, p.Y - r.Top, r.Right - r.Left, r.Bottom - r.Top, config);
        if (bang == resizeSent) return true;
        resizeSent = bang;
        Bang(bang);
        return true;
    }

    // A move (or a resize) of a window ended: when it is this skin's (Rainmeter titles a skin's
    // window with the path of its .ini, which is in the skin's folder, two above this helper),
    // the skin checks it is still above the taskbar
    static readonly string skinDir = Path.GetFullPath(Path.Combine(AppDomain.CurrentDomain.BaseDirectory, @"..\.."));

    static void Moved(IntPtr hwnd)
    {
        uint pid;
        GetWindowThreadProcessId(hwnd, out pid);
        if (pid == 0 || pid != rainmeterPid || ClassOf(hwnd) != "RainmeterMeterWindow") return;
        var sb = new StringBuilder(520);
        GetWindowText(hwnd, sb, sb.Capacity);
        string dir;
        try { dir = Path.GetDirectoryName(sb.ToString()); }
        catch (ArgumentException) { return; }
        catch (PathTooLongException) { return; }
        if (dir == null || !string.Equals(dir.TrimEnd('\\'), skinDir.TrimEnd('\\'), StringComparison.OrdinalIgnoreCase)) return;
        string config = Path.GetFileName(skinDir.TrimEnd('\\'));
        if (config == "" || config.Contains("\"")) return;
        Bang(string.Format("!CommandMeasure MeasureScript \"KeepInWorkArea()\" \"{0}\"", config));
    }

    // As Rainmeter.exe passes a bang to the running Rainmeter
    static void Bang(string command)
    {
        IntPtr rainmeter = FindWindow("DummyRainWClass", null);
        if (rainmeter == IntPtr.Zero) return;
        IntPtr text = Marshal.StringToHGlobalUni(command);
        try
        {
            var cds = new COPYDATASTRUCT { dwData = new IntPtr(1), cbData = (command.Length + 1) * 2, lpData = text };
            IntPtr r;
            SendMessageTimeout(rainmeter, WM_COPYDATA, IntPtr.Zero, ref cds, SMTO_ABORTIFHUNG, 500, out r);
        }
        finally { Marshal.FreeHGlobal(text); }
    }

    // ---- Place suggestions ----------------------------------------------------------------
    // Places.txt: the skin's config, the number of the box (its Lua actions give it back), the
    // language (en, de, fr: names in it; else as they are written locally) and where to search
    // first (a place, "lat,lon", or nothing: the country of Windows' region settings).
    // PlacesOut.txt: "WC <box number>", then a line per place: name, where, the text to keep
    // (tab separated). Photon is a free service: a search goes out only a moment after the
    // typing stops, one at a time, and what was found is kept for the next time.
    class PlaceBox { public string config, lang, near; public int n; }

    static readonly string placesPath = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "Places.txt");
    static readonly string placesOutPath = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "PlacesOut.txt");
    static readonly UTF8Encoding Utf8 = new UTF8Encoding(false);
    const string PhotonUrl = "https://photon.komoot.io/api/?q=";
    const int Pause = 250;   // ms of no typing before a search
    const int Spacing = 300; // ms between two searches (3 s after the service said it is busy)
    static Control sync;     // runs the answers of the searches on the main thread
    static string plFile;    // what Places.txt had, and the box it described
    static PlaceBox pl;
    static string plBase;    // the text the box opened with: not searched until it changes
    static string plText;    // the text last seen
    static int plDue;        // when to search plText (0: nothing to search)
    static bool plBusy;      // a request on its way
    static int plFree;       // no request before this time
    static bool plHidden;    // Esc hid the list: not shown again until the text changes
    static string plShown;   // the search whose places show
    static PlaceBox plNoNear; // the box for which where to search could not be found: searched everywhere
    static readonly Dictionary<string, string[]> plCache = new Dictionary<string, string[]>();
    static readonly Dictionary<string, string> plBias = new Dictionary<string, string>(); // near -> &lat=..&lon=..
    // (read by the keyboard hook's thread)
    static volatile string[] plRows; // the texts of the places shown, or null
    static volatile IntPtr plBox;
    static volatile int plSel;       // the place chosen with the keyboard (1..), 0: none

    static bool Due(int time) { return Environment.TickCount - time >= 0; }

    // The box Places.txt describes, or null
    static PlaceBox ReadPlaces()
    {
        string t;
        try
        {
            if (!File.Exists(placesPath)) return null;
            t = File.ReadAllText(placesPath, Utf8);
        }
        catch (IOException) { return pl; }
        catch (UnauthorizedAccessException) { return pl; }
        if (t == plFile && pl != null) return pl;
        string[] lines = t.Replace("\r", "").Split('\n');
        int n;
        if (lines.Length < 2 || !int.TryParse(lines[1].Trim(), out n)) return null;
        var b = new PlaceBox { config = lines[0].Trim(), n = n };
        b.lang = lines.Length > 2 ? lines[2].Trim().ToLowerInvariant() : "";
        b.near = lines.Length > 3 ? lines[3].Trim() : "";
        if (b.config == "" || b.config.Contains("\"")) return null;
        plFile = t;
        return b;
    }

    // Every 40 ms while the box that has the keyboard shows text
    static void PlacesTick(IntPtr box, string text)
    {
        PlaceBox b = ReadPlaces();
        if (b == null)
        {
            PlacesEnd();
            return;
        }
        if (pl == null || b.n != pl.n || box != plBox)
        {
            // A new box: what it shows is not searched (the place an edited event has)
            PlacesEnd();
            pl = b;
            plBox = box;
            plText = text;
            plBase = Query(text);
            if (!plBias.ContainsKey(NearKey(b))) plDue = Environment.TickCount; // (where to search; it opens the connection)
            return;
        }
        if (text != plText)
        {
            plText = text;
            plHidden = false;
            string q = Query(text);
            string[] rows;
            if (q.Length < 3)
            {
                plDue = 0;
                Show(null, null);
            }
            else if (plCache.TryGetValue(CacheKey(q), out rows))
            {
                plDue = 0;
                Show(q, rows);
            }
            else plDue = (Environment.TickCount + Pause) | 1; // (never 0)
        }
        if (plDue != 0 && !plBusy && Due(plDue) && Due(plFree)) Search();
    }

    // The box closed: nothing shows, no search goes out
    static void PlacesEnd()
    {
        pl = null;
        plFile = plBase = plText = plShown = null;
        plRows = null;
        plBox = IntPtr.Zero;
        plSel = 0;
        plDue = 0;
        plHidden = false;
        UpdateHook();
    }

    static string Query(string text)
    {
        string q = string.Join(" ", (text ?? "").Split(new[] { ' ', '\t', '\r', '\n' }, StringSplitOptions.RemoveEmptyEntries));
        return q.Length > 200 ? q.Substring(0, 200) : q;
    }

    static string NearKey(PlaceBox b) { return b.lang + "|" + b.near; }

    static string CacheKey(string q) { return NearKey(pl) + "|" + q.ToLowerInvariant(); }

    static string LangParam(string lang)
    {
        return (lang == "en" || lang == "de" || lang == "fr") ? "&lang=" + lang : "";
    }

    // Searches what the box has (first where to search, once)
    static void Search()
    {
        plDue = 0;
        PlaceBox b = pl;
        string bias;
        if (!plBias.TryGetValue(NearKey(b), out bias))
        {
            if (b != plNoNear)
            {
                FindNear(b);
                return;
            }
            bias = "";
        }
        string q = Query(plText);
        if (q.Length < 3 || q == plBase) return;
        string key = CacheKey(q);
        plBusy = true;
        Fetch(PhotonUrl + Uri.EscapeDataString(q) + "&limit=15" + LangParam(b.lang) + bias, delegate(string json, int status)
        {
            plBusy = false;
            plFree = Environment.TickCount + Wait(json, status);
            string[] rows = json != null ? Rows(json) : null;
            if (rows != null) plCache[key] = rows;
            if (pl != b) return;
            if (rows == null && plDue == 0 && Query(plText) == q) plDue = plFree | 1; // (try again)
            else if (rows != null && Query(plText) == q) Show(q, rows);
        });
    }

    // Where to search first: the place of PlaceSearchNear (or "lat,lon"), else the country of
    // Windows' region settings. Then the search.
    static void FindNear(PlaceBox b)
    {
        string key = NearKey(b);
        string[] ll = b.near.Split(',');
        double lat, lon;
        if (ll.Length == 2 && double.TryParse(ll[0].Trim(), NumberStyles.Float, CultureInfo.InvariantCulture, out lat)
            && double.TryParse(ll[1].Trim(), NumberStyles.Float, CultureInfo.InvariantCulture, out lon))
        {
            plBias[key] = Bias(lat, lon, null);
            plDue = Environment.TickCount | 1;
            return;
        }
        string q = b.near, tag = "place", zoom = null;
        if (q == "")
        {
            q = CountryName();
            tag = "place:country";
            zoom = "5";
        }
        if (q == null)
        {
            plBias[key] = "";
            plDue = Environment.TickCount | 1;
            return;
        }
        plBusy = true;
        Fetch(PhotonUrl + Uri.EscapeDataString(q) + "&limit=1&osm_tag=" + tag + LangParam(b.lang), delegate(string json, int status)
        {
            plBusy = false;
            plFree = Environment.TickCount + Wait(json, status);
            if (json != null)
            {
                // (nothing found: searched everywhere)
                double[] p = FirstPoint(json);
                plBias[key] = p != null ? Bias(p[1], p[0], zoom) : "";
            }
            else plNoNear = b; // (tried again for the next box)
            if (pl == b) plDue = plFree | 1;
        });
    }

    // ms before the next request: more after a refusal (busy) or no answer (offline)
    static int Wait(string json, int status)
    {
        return json != null ? Spacing : (status == 429 || status == 503) ? 3000 : 5000;
    }

    static string Bias(double lat, double lon, string zoom)
    {
        return "&lat=" + lat.ToString("0.#####", CultureInfo.InvariantCulture) + "&lon="
            + lon.ToString("0.#####", CultureInfo.InvariantCulture) + (zoom != null ? "&zoom=" + zoom : "");
    }

    // English name of the country of Windows' region settings (Italy), or null
    static string CountryName()
    {
        try
        {
            using (var k = Registry.CurrentUser.OpenSubKey(@"Control Panel\International\Geo"))
            {
                string code = k != null ? k.GetValue("Name") as string : null;
                if (!string.IsNullOrEmpty(code)) return new RegionInfo(code).EnglishName;
            }
        }
        catch (Exception) { }
        try { return RegionInfo.CurrentRegion.EnglishName; }
        catch (Exception) { return null; }
    }

    // Gets url on a thread of the pool; done(json or null, HTTP status or 0) runs on this thread
    static void Fetch(string url, Action<string, int> done)
    {
        ThreadPool.QueueUserWorkItem(delegate
        {
            string json = null;
            int status = 0;
            try
            {
                var req = (HttpWebRequest)WebRequest.Create(url);
                req.UserAgent = "WeeklyCalendar (Rainmeter skin; https://github.com/RobertoReale/WeeklyCalendar)";
                req.Timeout = req.ReadWriteTimeout = 8000;
                req.AutomaticDecompression = DecompressionMethods.GZip | DecompressionMethods.Deflate;
                using (var resp = (HttpWebResponse)req.GetResponse())
                using (var r = new StreamReader(resp.GetResponseStream(), Encoding.UTF8))
                {
                    status = (int)resp.StatusCode;
                    json = r.ReadToEnd();
                }
            }
            catch (WebException e)
            {
                var resp = e.Response as HttpWebResponse;
                if (resp != null) status = (int)resp.StatusCode;
            }
            catch (Exception) { }
            try { sync.BeginInvoke((MethodInvoker)delegate { done(json, status); }); }
            catch (Exception) { }
        });
    }

    static Dictionary<string, object> Obj(object o) { return o as Dictionary<string, object>; }

    static object[] Features(string json)
    {
        try
        {
            var root = Obj(new JavaScriptSerializer().DeserializeObject(json));
            object f;
            return root != null && root.TryGetValue("features", out f) ? f as object[] : null;
        }
        catch (Exception) { return null; }
    }

    // [lon, lat] of the first place found
    static double[] FirstPoint(string json)
    {
        object[] fs = Features(json);
        if (fs == null || fs.Length == 0) return null;
        try
        {
            var geo = Obj(Obj(fs[0])["geometry"]);
            var c = (object[])geo["coordinates"];
            return new[] { Convert.ToDouble(c[0], CultureInfo.InvariantCulture), Convert.ToDouble(c[1], CultureInfo.InvariantCulture) };
        }
        catch (Exception) { return null; }
    }

    // A text of the answer on one line, without tabs
    static string Prop(Dictionary<string, object> p, string k)
    {
        object v;
        if (p == null || !p.TryGetValue(k, out v) || v == null) return "";
        var sb = new StringBuilder();
        foreach (char ch in v.ToString()) sb.Append(char.IsControl(ch) ? ' ' : ch);
        return Query(sb.ToString());
    }

    static void AddPart(List<string> parts, string s)
    {
        if (s != "" && !parts.Contains(s)) parts.Add(s);
    }

    // Up to 5 places: name, where (street, town, area, country) and the text the event keeps,
    // as Google's addresses ("Via Roma, 12, 00184 Roma, Italia"); null: not an answer
    static string[] Rows(string json)
    {
        object[] fs = Features(json);
        if (fs == null) return null;
        var rows = new List<string>();
        var seen = new HashSet<string>();
        foreach (object f in fs)
        {
            if (rows.Count == 5) break;
            Dictionary<string, object> p;
            try { p = Obj(Obj(f)["properties"]); }
            catch (Exception) { continue; }
            string name = Prop(p, "name"), street = Prop(p, "street"), num = Prop(p, "housenumber");
            string postcode = Prop(p, "postcode"), town = Prop(p, "city"), county = Prop(p, "county");
            string state = Prop(p, "state"), country = Prop(p, "country"), type = Prop(p, "type");
            if (Minor(Prop(p, "osm_key"), Prop(p, "osm_value"))) continue;
            bool area = type == "city" || type == "county" || type == "state" || type == "country";
            if (town == "") town = Prop(p, "locality");
            if (area) town = "";
            string region = county != "" && county != town ? county : state;
            string road = street != "" ? (num != "" ? street + ", " + num : street) : "";
            string title = name;
            if (title == "") { title = road; road = ""; }
            if (title == "") continue;
            var where = new List<string> { title };
            AddPart(where, road);
            AddPart(where, town);
            AddPart(where, region);
            AddPart(where, country);
            where.RemoveAt(0);
            var keep = new List<string> { title };
            AddPart(keep, road);
            if (town != "" && town != title) keep.Add(postcode != "" ? postcode + " " + town : town);
            else if (area) AddPart(keep, region);
            AddPart(keep, country);
            string sub = string.Join(", ", where.ToArray());
            if (!seen.Add(title + "\t" + sub)) continue; // (the pieces of one street)
            rows.Add(title + "\t" + sub + "\t" + string.Join(", ", keep.ToArray()));
        }
        return rows.ToArray();
    }

    // Stops, platforms, entrances, tunnels...: many have the name of the place looked for
    static bool Minor(string key, string value)
    {
        switch (key)
        {
            case "public_transport": case "tunnel": case "entrance": case "barrier": return true;
            case "railway": return value != "station" && value != "halt";
            case "highway":
                switch (value)
                {
                    case "bus_stop": case "platform": case "elevator": case "crossing": case "traffic_signals":
                    case "stop": case "give_way": case "turning_circle": case "street_lamp": case "speed_camera":
                    case "emergency_access_point": case "motorway_junction": return true;
                }
                return false;
        }
        return false;
    }

    // Shows rows (null: hides what shows) through PlacesOut.txt and PlaceList
    static void Show(string q, string[] rows)
    {
        if (pl == null) return;
        bool none = rows == null || rows.Length == 0;
        if (none ? plRows == null : (plHidden || q == plShown)) return;
        var keep = new List<string>();
        if (!none) foreach (string r in rows) keep.Add(r.Split('\t')[2]);
        try { File.WriteAllText(placesOutPath, "WC " + pl.n + "\n" + (none ? "" : string.Join("\n", rows)), Utf8); }
        catch (IOException) { return; }
        catch (UnauthorizedAccessException) { return; }
        plShown = none ? null : q;
        plSel = 0;
        plRows = none ? null : keep.ToArray();
        Bang(string.Format("!CommandMeasure MeasureScript \"PlaceList({0})\" \"{1}\"", pl.n, pl.config));
        UpdateHook();
    }

    // ---- Keys while places show: on a thread of its own, so that a busy moment of this one
    // (a bang Rainmeter takes its time with) never slows down the keyboard. The hook is set
    // only while places show, and acts only while their box has the keyboard.
    static KeyboardProc keyProc; // referenced so the delegate is not garbage collected
    static uint hookThread;
    static bool hookOn;
    static bool hookFresh;
    static volatile bool hookInstalled;
    static volatile bool hasTyped;
    static volatile bool hasUndo;
    static volatile bool hasRedo;
    static volatile bool hasKeys;
    static volatile bool keysCardOpen;
    static volatile string keysConfig;
    static DateTime keysWriteTime;
    static bool swallowEnterUp;
    const uint WM_APP = 0x8000;

    // ---- Live search & date jump (Find.txt) ----------------------------------------------
    // Find.txt: <config>\n<boxN>\n<rowCount>. While it exists, typing triggers FindLive(n)
    // after a 60 ms micro-debounce, and Up / Down arrows send FindStep(n, +-1).
    class FindBox { public string config; public int n, rows; }

    static readonly string findPath = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "Find.txt");
    static readonly string undoPath = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "Undo.txt");
    static readonly string redoPath = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "Redo.txt");
    static readonly string keysPath = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "Keys.txt");
    static readonly string notifyPath = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "Notify.txt");
    static NotifyIcon activeToast;
    static System.Windows.Forms.Timer toastTimer;

    static void DisposeToast()
    {
        if (toastTimer != null)
        {
            toastTimer.Stop();
            toastTimer.Dispose();
            toastTimer = null;
        }
        if (activeToast != null)
        {
            try { activeToast.Visible = false; activeToast.Dispose(); }
            catch (Exception) { }
            activeToast = null;
        }
    }

    // Discrete Windows notification balloon triggered by Calendar.lua writing Notify.txt
    static void CheckNotify()
    {
        if (!File.Exists(notifyPath)) return;
        string raw;
        try { raw = File.ReadAllText(notifyPath, Utf8); }
        catch (IOException) { return; }
        catch (UnauthorizedAccessException) { return; }
        try { File.Delete(notifyPath); }
        catch (IOException) { }
        catch (UnauthorizedAccessException) { }
        string[] lines = raw.Replace("\r", "").Split('\n');
        string title = lines.Length > 0 ? lines[0].Trim() : "";
        string body = lines.Length > 1 ? lines[1].Trim() : "";
        string url = lines.Length > 2 ? lines[2].Trim() : "";
        if (title == "") return;
        DisposeToast();
        try
        {
            var ni = new NotifyIcon();
            ni.Icon = SystemIcons.Information;
            ni.Text = "WeeklyCalendar";
            if (url.StartsWith("https://", StringComparison.OrdinalIgnoreCase)
                || url.StartsWith("http://", StringComparison.OrdinalIgnoreCase))
            {
                string link = url;
                ni.BalloonTipClicked += delegate
                {
                    try { Process.Start(link); }
                    catch (Exception) { }
                };
            }
            ni.Visible = true;
            ni.ShowBalloonTip(7000, title, body == "" ? "WeeklyCalendar" : body, ToolTipIcon.Info);
            activeToast = ni;
            toastTimer = new System.Windows.Forms.Timer();
            toastTimer.Interval = 10000;
            toastTimer.Tick += delegate { DisposeToast(); };
            toastTimer.Start();
        }
        catch (Exception) { DisposeToast(); }
    }
    static string fnFile;
    static volatile FindBox fn;
    static volatile IntPtr fnBox;
    static string fnText;
    static int fnDue;

    static FindBox ReadFind()
    {
        string t;
        try
        {
            if (!File.Exists(findPath)) return null;
            t = File.ReadAllText(findPath, Utf8);
        }
        catch (IOException) { return fn; }
        catch (UnauthorizedAccessException) { return fn; }
        if (t == fnFile && fn != null) return fn;
        string[] lines = t.Replace("\r", "").Split('\n');
        int n, rows = 0;
        if (lines.Length < 2 || !int.TryParse(lines[1].Trim(), out n)) return null;
        if (lines.Length > 2) int.TryParse(lines[2].Trim(), out rows);
        var b = new FindBox { config = lines[0].Trim(), n = n, rows = rows };
        if (b.config == "" || b.config.Contains("\"")) return null;
        fnFile = t;
        return b;
    }

    static void FindTick(IntPtr box, string text)
    {
        FindBox b = ReadFind();
        if (b == null)
        {
            FindEnd();
            return;
        }
        if (fn == null || b.n != fn.n || box != fnBox)
        {
            FindEnd();
            fn = b;
            fnBox = box;
            fnText = text;
            UpdateHook();
            return;
        }
        fn = b;
        fnBox = box;
        if (text != fnText)
        {
            fnText = text;
            fnDue = (Environment.TickCount + 60) | 1;
        }
        if (fnDue != 0 && Due(fnDue))
        {
            fnDue = 0;
            Bang(string.Format("!CommandMeasure MeasureScript \"FindLive({0})\" \"{1}\"", fn.n, fn.config));
        }
        UpdateHook();
    }

    static void FindEnd()
    {
        fn = null;
        fnFile = fnText = null;
        fnBox = IntPtr.Zero;
        fnDue = 0;
        UpdateHook();
    }

    static bool FindKey(int vk)
    {
        FindBox b = fn;
        IntPtr box = fnBox;
        if (b == null || b.rows <= 0 || box == IntPtr.Zero) return false;
        if (vk != 0x26 && vk != 0x28) return false;
        if ((GetAsyncKeyState(0x11) & 0x8000) != 0 || (GetAsyncKeyState(0x12) & 0x8000) != 0) return false;
        uint pid;
        if (FocusOf(GetWindowThreadProcessId(GetForegroundWindow(), out pid)) != box) return false;
        int d = vk == 0x28 ? 1 : -1;
        Post(delegate
        {
            if (fn != null) Bang(string.Format("!CommandMeasure MeasureScript \"FindStep({0}, {1})\" \"{2}\"", b.n, d, b.config));
        });
        return true;
    }

    static void UpdateHook()
    {
        FindBox b = fn;
        Hook(plRows != null || (b != null && b.rows > 0) || hasTyped || hasUndo || hasRedo || hasKeys);
    }

    static void EnsureHookThread()
    {
        if (hookThread != 0) return;
        var ready = new ManualResetEvent(false);
        var t = new Thread(delegate()
        {
            MSG m;
            PeekMessage(out m, IntPtr.Zero, 0, 0, 0); // (creates its message queue)
            hookThread = GetCurrentThreadId();
            ready.Set();
            IntPtr hook = IntPtr.Zero;
            while (GetMessage(out m, IntPtr.Zero, 0, 0) > 0)
            {
                if (m.message == WM_APP + 1)
                {
                    if (hook == IntPtr.Zero) hook = SetWindowsHookEx(13, keyProc, GetModuleHandle(null), 0); // WH_KEYBOARD_LL
                    hookInstalled = hook != IntPtr.Zero;
                }
                else if (m.message == WM_APP + 2)
                {
                    if (hook != IntPtr.Zero)
                    {
                        UnhookWindowsHookEx(hook);
                        hook = IntPtr.Zero;
                    }
                    hookInstalled = false;
                }
                else if (m.message == WM_APP + 3)
                {
                    if (hook != IntPtr.Zero)
                    {
                        UnhookWindowsHookEx(hook);
                        hook = IntPtr.Zero;
                    }
                    hook = SetWindowsHookEx(13, keyProc, GetModuleHandle(null), 0); // WH_KEYBOARD_LL
                    hookInstalled = hook != IntPtr.Zero;
                }
            }
        });
        t.IsBackground = true;
        t.Start();
        ready.WaitOne(2000);
    }

    static void Hook(bool on)
    {
        if (on == hookOn && (!on || hookInstalled)) return;
        hookOn = on;
        if (on)
        {
            EnsureHookThread();
            hookFresh = true;
            if (hookThread != 0) PostThreadMessage(hookThread, WM_APP + 1, IntPtr.Zero, IntPtr.Zero);
        }
        else
        {
            hookFresh = false;
            if (hookThread != 0) PostThreadMessage(hookThread, WM_APP + 2, IntPtr.Zero, IntPtr.Zero);
        }
    }

    // Re-installs the hook (recovers if Windows silently dropped it after a lock/sleep/timeout)
    static void RefreshHook()
    {
        if (!hookOn) return;
        EnsureHookThread();
        hookFresh = true;
        if (hookThread != 0) PostThreadMessage(hookThread, WM_APP + 3, IntPtr.Zero, IntPtr.Zero);
    }

    static IntPtr OnKey(int code, IntPtr wp, IntPtr lp)
    {
        if (code >= 0)
        {
            long msg = wp.ToInt64();
            int vk = Marshal.ReadInt32(lp);
            if (msg == 0x100) // WM_KEYDOWN
            {
                if ((vk == 0x26 || vk == 0x28) && FindKey(vk)) return new IntPtr(1);
                if ((vk == 0x26 || vk == 0x28 || vk == 0x0D || vk == 0x1B) && PlaceKey(vk))
                {
                    if (vk == 0x0D) swallowEnterUp = true;
                    return new IntPtr(1);
                }
                if (vk == 0x0D && ShiftEnterKey())
                {
                    swallowEnterUp = true;
                    return new IntPtr(1);
                }
                if (vk == 0x0D) swallowEnterUp = false;
                if ((vk == 0x5A || vk == 0x59) && UndoRedoKey(vk)) return new IntPtr(1);
                if (SkinShortcutKey(vk)) return new IntPtr(1);
            }
            else if (msg == 0x101 && vk == 0x0D && swallowEnterUp) // WM_KEYUP
            {
                swallowEnterUp = false;
                return new IntPtr(1);
            }
        }
        return CallNextHookEx(IntPtr.Zero, code, wp, lp);
    }

    // Ctrl+Z (0x5A): undo; Ctrl+Y (0x59) or Ctrl+Shift+Z: redo, while the cursor is over the skin and no text box is open
    static bool UndoRedoKey(int vk)
    {
        if (hasTyped) return false;
        bool ctrl = (GetAsyncKeyState(0x11) & 0x8000) != 0 || (GetAsyncKeyState(0xA2) & 0x8000) != 0 || (GetAsyncKeyState(0xA3) & 0x8000) != 0;
        if (!ctrl) return false;
        bool alt = (GetAsyncKeyState(0x12) & 0x8000) != 0 || (GetAsyncKeyState(0xA4) & 0x8000) != 0 || (GetAsyncKeyState(0xA5) & 0x8000) != 0;
        if (alt) return false;
        bool shift = (GetAsyncKeyState(0x10) & 0x8000) != 0 || (GetAsyncKeyState(0xA0) & 0x8000) != 0 || (GetAsyncKeyState(0xA1) & 0x8000) != 0;
        bool redo;
        if (vk == 0x5A) redo = shift;
        else if (vk == 0x59 && !shift) redo = true;
        else return false;
        if (redo ? !hasRedo : !hasUndo) return false;
        POINT p;
        if (!GetCursorPos(out p)) return false;
        IntPtr w = GetAncestor(WindowFromPoint(p), GA_ROOT);
        uint pid;
        GetWindowThreadProcessId(w, out pid);
        if (w == IntPtr.Zero || pid != rainmeterPid || ClassOf(w) != "RainmeterMeterWindow") return false;
        string path = redo ? redoPath : undoPath;
        string call = redo ? "ItemRedo()" : "ItemUndo()";
        Post(delegate
        {
            string config;
            try { config = File.ReadAllText(path, Utf8).Trim(); }
            catch (IOException) { return; }
            catch (UnauthorizedAccessException) { return; }
            if (config != "" && !config.Contains("\""))
                Bang(string.Format("!CommandMeasure MeasureScript \"{0}\" \"{1}\"", call, config));
        });
        return true;
    }

    // Navigation, view and Esc shortcuts while cursor is over the skin, no text box is open,
    // and either Rainmeter or the desktop is active (never stealing keys from other apps)
    static bool SkinShortcutKey(int vk)
    {
        if (!hasKeys || hasTyped) return false;
        string cfgName = keysConfig;
        if (string.IsNullOrEmpty(cfgName)) return false;
        bool alt = (GetAsyncKeyState(0x12) & 0x8000) != 0 || (GetAsyncKeyState(0xA4) & 0x8000) != 0 || (GetAsyncKeyState(0xA5) & 0x8000) != 0;
        if (alt) return false;
        bool ctrl = (GetAsyncKeyState(0x11) & 0x8000) != 0 || (GetAsyncKeyState(0xA2) & 0x8000) != 0 || (GetAsyncKeyState(0xA3) & 0x8000) != 0;
        bool shift = (GetAsyncKeyState(0x10) & 0x8000) != 0 || (GetAsyncKeyState(0xA0) & 0x8000) != 0 || (GetAsyncKeyState(0xA1) & 0x8000) != 0;

        string call = null;
        if (keysCardOpen)
        {
            if (vk == 0x1B && !ctrl && !shift) call = "CardBackOrClose()";
            else return false;
        }
        else
        {
            if (ctrl && !shift)
            {
                if (vk == 0x46) call = "FindOpen()";
                else if (vk == 0x4E) call = "CreateNew()";
                else return false;
            }
            else if (!ctrl && !shift)
            {
                if (vk == 0x25) call = "ShiftWeek(-1)";
                else if (vk == 0x27) call = "ShiftWeek(1)";
                else if (vk == 0x54) call = "GoToday()";
                else if (vk == 0x4E) call = "CreateNew()";
                else if (vk == 0xBF) call = "FindOpen()";
                else if (vk == 0x31) call = "SetView('day')";
                else if (vk == 0x33) call = "SetView('3day')";
                else if (vk == 0x57) call = "SetView('week')";
                else if (vk == 0x4D) call = "SetView('month')";
                else if (vk == 0x52 || vk == 0x74) call = "Refresh()";
                else return false;
            }
            else return false;
        }

        POINT p;
        if (!GetCursorPos(out p)) return false;
        IntPtr w = GetAncestor(WindowFromPoint(p), GA_ROOT);
        uint pid;
        GetWindowThreadProcessId(w, out pid);
        if (w == IntPtr.Zero || pid != rainmeterPid || ClassOf(w) != "RainmeterMeterWindow") return false;

        IntPtr fg = GetForegroundWindow();
        if (fg != IntPtr.Zero)
        {
            uint fgPid;
            GetWindowThreadProcessId(fg, out fgPid);
            string fgCls = ClassOf(fg);
            if (fgPid != rainmeterPid && fgCls != "Progman" && fgCls != "WorkerW") return false;
        }

        string cmd = call;
        string target = cfgName;
        Post(delegate
        {
            Bang(string.Format("!CommandMeasure MeasureScript \"{0}\" \"{1}\"", cmd, target));
        });
        return true;
    }

    // Up / Down (0x26 / 0x28), Enter (0x0D) or Esc (0x1B) in the box: true when it is used up
    static bool PlaceKey(int vk)
    {
        string[] rows = plRows;
        IntPtr box = plBox;
        if (rows == null || box == IntPtr.Zero) return false;
        if ((GetAsyncKeyState(0x11) & 0x8000) != 0 || (GetAsyncKeyState(0x12) & 0x8000) != 0) return false; // Ctrl, Alt
        IntPtr fg = GetForegroundWindow();
        uint pid;
        if (FocusOf(GetWindowThreadProcessId(fg, out pid)) != box) return false;
        if (vk == 0x1B)
        {
            Post(delegate
            {
                plHidden = true;
                plDue = 0;
                Show(null, null);
            });
            return true;
        }
        if (vk == 0x0D)
        {
            // The chosen place goes into the box and submits it on the main thread
            // (never blocking WH_KEYBOARD_LL with cross-process SendMessageTimeout / disk I/O)
            int s = plSel;
            if (s < 1 || s > rows.Length) return false;
            string chosen = rows[s - 1];
            IntPtr fgWin = fg;
            plRows = null;
            Post(delegate
            {
                IntPtr r;
                SendMessageTimeout(box, WM_SETTEXT, IntPtr.Zero, chosen, SMTO_ABORTIFHUNG, 200, out r);
                CaretToEnd(box, chosen);
                try
                {
                    byte[] data = Utf8.GetBytes("WC\n" + chosen);
                    using (var f = new FileStream(typedPath, FileMode.Truncate, FileAccess.Write, FileShare.ReadWrite | FileShare.Delete))
                    {
                        f.Write(data, 0, data.Length);
                    }
                    typedBox = box;
                    typedText = chosen;
                }
                catch (IOException) { }
                catch (UnauthorizedAccessException) { }
                IntPtr okBtn = OkButtonOf(fgWin);
                if (okBtn != IntPtr.Zero) PostMessage(okBtn, BM_CLICK, IntPtr.Zero, IntPtr.Zero);
            });
            return true;
        }
        // Down from the last one, or Up from the first, goes back to the text typed
        int sel = plSel + (vk == 0x28 ? 1 : -1);
        if (sel > rows.Length) sel = 0;
        if (sel < 0) sel = rows.Length;
        plSel = sel;
        Post(delegate
        {
            if (pl != null && plRows != null) Bang(string.Format("!CommandMeasure MeasureScript \"PlaceSel({0}, {1})\" \"{2}\"", pl.n, sel, pl.config));
        });
        return true;
    }

    // Shift+Enter in a multiline box (desc, notes): inserts a new line instead of closing the box.
    // Runs inside WH_KEYBOARD_LL, so it never calls blocking SendMessageTimeout or file writes.
    static bool ShiftEnterKey()
    {
        if ((GetAsyncKeyState(0x10) & 0x8000) == 0 && (GetAsyncKeyState(0xA0) & 0x8000) == 0 && (GetAsyncKeyState(0xA1) & 0x8000) == 0) return false; // Shift
        if ((GetAsyncKeyState(0x12) & 0x8000) != 0) return false; // Alt
        uint rpid = rainmeterPid;
        if (rpid == 0) return false;
        IntPtr fg = GetForegroundWindow();
        if (fg == IntPtr.Zero) return false;
        uint pid;
        uint thread = GetWindowThreadProcessId(fg, out pid);
        if (pid != rpid || ClassOf(fg) == "RainmeterMeterWindow") return false;
        IntPtr box = TextBoxOf(fg);
        if (box == IntPtr.Zero || FocusOf(thread) != box) return false;
        if (!hasTyped && !File.Exists(typedPath)) return false;
        RECT rc;
        if (!GetWindowRect(box, out rc)) return false;
        if (rc.Bottom - rc.Top < 35) return true; // in a single-line box, ignore Shift+Enter (do not submit)
        // Post WM_CHAR '\n' (0x0A): Win32 multiline Edit inserts \r\n and scrolls the caret
        // without triggering WinForms Form.AcceptButton, never blocks WH_KEYBOARD_LL, and
        // stays strictly ordered before any subsequent keystrokes.
        PostMessage(box, WM_CHAR, new IntPtr(0x0A), IntPtr.Zero);
        return true;
    }

    static void Post(MethodInvoker fn)
    {
        try { sync.BeginInvoke(fn); }
        catch (Exception) { }
    }

    static string ClassOf(IntPtr hwnd)
    {
        var sb = new StringBuilder(64);
        GetClassName(hwnd, sb, sb.Capacity);
        return sb.ToString();
    }

    static bool IsTopmost(IntPtr hwnd)
    {
        return (GetWindowLong(hwnd, GWL_EXSTYLE) & WS_EX_TOPMOST) != 0;
    }

    // The topmost window right above the skins Rainmeter raised (they go just below it)
    static IntPtr TopmostAnchor(IntPtr helper)
    {
        for (IntPtr w = GetWindow(helper, GW_HWNDPREV); w != IntPtr.Zero; w = GetWindow(w, GW_HWNDPREV))
        {
            if (!IsTopmost(w)) break;
            if (ClassOf(w) != "RainmeterMeterWindow") return w;
        }
        return HWND_TOPMOST;
    }

    static void Check()
    {
        IntPtr helper = FindWindow("RainmeterSystem", "PositioningHelper");
        if (helper == IntPtr.Zero)
        {
            if (++missing > 40) Application.Exit(); // Rainmeter closed (~10 s)
            return;
        }
        missing = 0;
        GetWindowThreadProcessId(helper, out rainmeterPid);
        WakeTyping();

        // KeepDialogsOnTop=0: the skin leaves this file, and only the typing is kept
        if (File.Exists(noZOrderPath))
        {
            lowered.Clear();
            return;
        }

        // Rainmeter makes its positioning helper topmost only in "Show desktop" mode
        if (!IsTopmost(helper))
        {
            lowered.Clear();
            return;
        }

        IntPtr fg = GetForegroundWindow();
        if (fg == IntPtr.Zero) return;
        string cls = ClassOf(fg);

        if (cls == "Progman" || cls == "WorkerW")
        {
            // Desktop active again: put the skins back where Rainmeter keeps them,
            // right below the backmost topmost window that is not a skin
            IntPtr after = TopmostAnchor(helper);
            foreach (IntPtr w in lowered)
            {
                if (IsWindow(w) && !IsTopmost(w))
                {
                    SetWindowPos(w, after, 0, 0, 0, 0, FLAGS);
                    after = w;
                }
            }
            lowered.Clear();
            return;
        }

        if (Ignored.Contains(cls) || IsTopmost(fg) || !IsWindowVisible(fg)) return;

        // Skins raised by Rainmeter sit right above the helper, at the bottom of the topmost band
        var skins = new List<IntPtr>();
        for (IntPtr w = GetWindow(helper, GW_HWNDPREV); w != IntPtr.Zero && IsTopmost(w); w = GetWindow(w, GW_HWNDPREV))
        {
            if (ClassOf(w) != "RainmeterMeterWindow") break;
            skins.Insert(0, w); // keep them in z-order, top first
        }
        if (skins.Count == 0) return;

        IntPtr below = fg;
        foreach (IntPtr w in skins)
        {
            SetWindowPos(w, HWND_NOTOPMOST, 0, 0, 0, 0, FLAGS);
            SetWindowPos(w, below, 0, 0, 0, 0, FLAGS);
            below = w;
            if (!lowered.Contains(w)) lowered.Add(w);
        }
    }
}
