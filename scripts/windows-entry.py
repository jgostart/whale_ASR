"""Desktop launcher. Linux and source-server startup retain the normal CLI."""
import argparse
import errno
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.request
import webbrowser


def bind_available(host, port):
    """Keep the selected socket open, avoiding a check-then-bind race."""
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    candidates = [0] if port == 0 else list(range(port, min(port + 100, 65536))) + [0]
    for candidate in candidates:
        sock = socket.socket(family, socket.SOCK_STREAM)
        try:
            if sys.platform == "win32":
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            sock.bind((host, candidate))
            sock.listen(128)
            sock.setblocking(False)
            return sock
        except OSError as exc:
            sock.close()
            if exc.errno != errno.EADDRINUSE and getattr(exc, "winerror", None) != 10048:
                raise
    raise OSError("No available port")


def browser_candidates():
    import winreg

    roots = [os.environ.get("PROGRAMFILES", ""), os.environ.get("PROGRAMFILES(X86)", ""),
             os.environ.get("LOCALAPPDATA", "")]
    for exe, relative in [("msedge.exe", "Microsoft/Edge/Application/msedge.exe"),
                          ("chrome.exe", "Google/Chrome/Application/chrome.exe"),
                          ("firefox.exe", "Mozilla Firefox/firefox.exe")]:
        paths = []
        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
                try:
                    with winreg.OpenKey(hive, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe}",
                                        0, winreg.KEY_READ | view) as key:
                        paths.append(winreg.QueryValue(key, None).strip('"'))
                except OSError:
                    pass
        paths += [str(Path(root) / relative) for root in roots if root]
        paths.append(shutil.which(exe) or "")
        for path in dict.fromkeys(paths):
            if path and Path(path).is_file():
                yield path


def open_browser(url):
    for path in browser_candidates():
        try:
            subprocess.Popen([path, url])
            return
        except OSError:
            continue
    if not webbrowser.open(url):
        print(f"无法自动打开浏览器，请手动访问：{url}", flush=True)


def open_when_ready(url, stopped):
    for _ in range(120):
        if stopped.wait(.5):
            return
        try:
            with urllib.request.urlopen(url + "health", timeout=1) as response:
                if response.status != 200:
                    continue
        except OSError:
            continue
        if not stopped.is_set():
            try:
                open_browser(url)
            except Exception as exc:
                print(f"浏览器启动失败：{exc}；请手动访问 {url}", flush=True)
        return
    print(f"服务启动较慢，请稍后手动访问：{url}", flush=True)


def windows_main():
    maintenance = {"--set-password", "--reset-password", "--create-token", "--list-tokens"}
    if maintenance.intersection(arg.split("=", 1)[0] for arg in sys.argv[1:]):
        from main import _cli_main
        return _cli_main()
    parser = argparse.ArgumentParser(description="WhaleASR Windows 启动器")
    parser.add_argument("--host", default=os.environ.get("WHALEASR_HOST", "0.0.0.0"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "12888")))
    parser.add_argument("--no-browser", action="store_true", help="不自动打开浏览器")
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("端口范围必须是 0–65535")
    stopped = threading.Event()
    with bind_available(args.host, args.port) as sock:
        port = sock.getsockname()[1]
        if port != args.port:
            print(f"端口 {args.port} 不可用，已自动选择 {port}", flush=True)
        browser_host = "127.0.0.1" if args.host == "0.0.0.0" else "::1" if args.host == "::" else args.host
        if ":" in browser_host:
            browser_host = f"[{browser_host}]"
        url = f"http://{browser_host}:{port}/"
        print(f"WhaleASR：{url}\n关闭此窗口或按 Ctrl+C 停止服务。", flush=True)
        import uvicorn
        from main import app
        server = uvicorn.Server(uvicorn.Config(app, host=args.host, port=port))
        if not args.no_browser:
            threading.Thread(target=open_when_ready, args=(url, stopped), daemon=True).start()
        try:
            server.run(sockets=[sock])
        finally:
            stopped.set()


def report_error():
    detail = traceback.format_exc()
    print("\nWhaleASR 启动或运行失败：\n" + detail, file=sys.stderr, flush=True)
    root = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).parent
    for directory in (root, Path(tempfile.gettempdir()) / "WhaleASR"):
        try:
            directory.mkdir(parents=True, exist_ok=True)
            log = directory / "startup-error.log"
            with log.open("a", encoding="utf-8") as file:
                file.write(time.strftime("\n%Y-%m-%d %H:%M:%S\n") + detail)
            print(f"错误日志：{log}", flush=True)
            break
        except OSError:
            continue
    try:
        input("按回车键关闭窗口……")
    except (EOFError, KeyboardInterrupt):
        pass


def launch():
    if sys.platform != "win32":
        from main import _cli_main
        return _cli_main()
    try:
        windows_main()
    except KeyboardInterrupt:
        pass
    except SystemExit as exc:
        if exc.code:
            report_error()
        raise
    except Exception:
        report_error()
        raise SystemExit(1)

if __name__ == "__main__":
    launch()
