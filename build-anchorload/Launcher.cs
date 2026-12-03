using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Text;
using System.Windows.Forms;

[assembly: AssemblyTitle("AnchorLoad")]
[assembly: AssemblyProduct("AnchorLoad")]
[assembly: AssemblyDescription("AnchorLoad Downloadmanager")]
[assembly: AssemblyVersion("0.1.3.0")]
[assembly: AssemblyFileVersion("0.1.3.0")]

internal static class AnchorLoadLauncher
{
    // Win32 command-line arguments are a single string (CommandLineToArgvW convention).
    private static string Quote(string value)
    {
        StringBuilder escaped = new StringBuilder("\"");
        int slashes = 0;
        foreach (char ch in value)
        {
            if (ch == '\\')
            {
                slashes++;
                continue;
            }
            escaped.Append('\\', ch == '"' ? 2 * slashes + 1 : slashes);
            escaped.Append(ch);
            slashes = 0;
        }
        escaped.Append('\\', 2 * slashes);
        return escaped.Append('"').ToString();
    }

    [STAThread]
    private static int Main(string[] args)
    {
        try
        {
            string launcher = Assembly.GetExecutingAssembly().Location;
            string root = Path.GetDirectoryName(launcher);
            StringBuilder command = new StringBuilder("-E -s -B ");
            command.Append(Quote(Path.Combine(root, "anchorload_start.py")));
            foreach (string arg in args) command.Append(' ').Append(Quote(arg));
            ProcessStartInfo start = new ProcessStartInfo();
            start.FileName = Path.Combine(root, "runtime", "pythonw.exe");
            start.Arguments = command.ToString();
            start.WorkingDirectory = root;
            start.UseShellExecute = false;
            start.CreateNoWindow = true;
            start.EnvironmentVariables["HAFEN_LAUNCHER"] = launcher;
            start.EnvironmentVariables["HAFEN_CALLER_DIR"] = Environment.CurrentDirectory;
            using (Process child = Process.Start(start))
            {
                child.WaitForExit();
                return child.ExitCode;
            }
        }
        catch (Exception ex)
        {
            MessageBox.Show("AnchorLoad konnte nicht starten. Entpacke zuerst den gesamten Programmordner.\n\n" + ex.Message, "AnchorLoad", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }
}
