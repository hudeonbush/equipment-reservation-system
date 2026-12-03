"""桌面版启动器：双击即用。

启动本地服务（SQLite 本地库，数据存 %APPDATA%\\设备预约系统），
自动打开浏览器到 http://127.0.0.1:<端口>。关闭窗口即退出。
"""
import os
import sys
import socket
import threading
import webbrowser

APP_NAME = "设备预约系统"
DEFAULT_ADMIN_PASSWORD = "Rs2026Ers@Ab1"


def resource_dir() -> str:
    """打包后资源在 sys._MEIPASS（onedir 的 _internal）；源码运行时是仓库根。"""
    if getattr(sys, "frozen", False):
        return getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(sys.executable)))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def pick_port(start: int = 8000) -> int:
    for p in range(start, start + 40):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", p))
                return p
            except OSError:
                continue
    return start


def main() -> None:
    res = resource_dir()
    backend = os.path.join(res, "backend")
    data_dir = os.path.join(os.environ.get("APPDATA") or res, APP_NAME)
    os.makedirs(data_dir, exist_ok=True)

    # 桌面版永远用本地 SQLite，不读云端连接串
    os.environ.pop("DATABASE_URL", None)
    os.environ["ERS_DATA_DIR"] = data_dir
    # 首次建库才注入初始管理员密码；之后保留用户自己改过的密码
    if os.path.exists(os.path.join(data_dir, "admin.db")):
        os.environ.pop("ADMIN_PASSWORD", None)
    else:
        os.environ["ADMIN_PASSWORD"] = DEFAULT_ADMIN_PASSWORD

    sys.path.insert(0, backend)
    os.chdir(backend)

    port = pick_port()
    url = f"http://127.0.0.1:{port}/"

    import uvicorn
    from main import app

    if "--no-browser" not in sys.argv:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    print("=" * 58)
    print(f"  {APP_NAME} 已启动")
    print(f"  访问地址：{url}")
    print(f"  数据目录：{data_dir}")
    print("  关闭此窗口即停止服务（数据不会丢）")
    print("=" * 58)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
