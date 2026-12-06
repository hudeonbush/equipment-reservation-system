"""桌面版独立窗口启动器（内嵌 WebView2，不跳浏览器）。

双击 exe → 本地服务在后台线程启动 → 原生窗口直接显示界面。
关闭窗口 → 服务退出，数据保留在 %APPDATA%\\设备预约系统。
"""
import os
import socket
import sys
import threading
import time

APP_NAME = "实验设备预约系统"
APP_VERSION = "2.4.1"
DATA_DIR_NAME = "设备预约系统"
DEFAULT_ADMIN_PASSWORD = "Rs2026Ers@Ab1"
WINDOW_SIZE = (1360, 900)
MIN_SIZE = (1100, 720)

LOADING_HTML = """<!doctype html><html><head><meta charset="utf-8"><style>
html,body{height:100%;margin:0;background:linear-gradient(135deg,#eef4ff,#f7f9fd);}
.box{height:100%;display:flex;flex-direction:column;align-items:center;justify-content:center;
font-family:"Microsoft YaHei",system-ui,sans-serif;color:#3c4a64;}
.dot{width:34px;height:34px;border-radius:50%;border:4px solid #d7e3ff;border-top-color:#3f7ef7;
animation:spin .9s linear infinite;margin-bottom:18px}
@keyframes spin{to{transform:rotate(360deg)}}
.t{font-size:17px;letter-spacing:.5px}
.s{font-size:12.5px;color:#8a97ad;margin-top:8px}
</style></head><body><div class="box"><div class="dot"></div>
<div class="t">实验设备预约系统</div><div class="s">正在启动本地服务…</div></div></body></html>"""


def resource_dir() -> str:
    if getattr(sys, "frozen", False):
        return getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(sys.executable)))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def pick_port(start: int = 8000) -> int:
    for p in range(start, start + 60):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", p))
                return p
            except OSError:
                continue
    return start


def wait_port(port: int, timeout: float = 45.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(0.6)
            try:
                s.connect(("127.0.0.1", port))
                return True
            except OSError:
                time.sleep(0.25)
    return False


def _app_dir() -> str:
    """程序所在目录：打包后是 exe 同级目录，源码运行时是 desktop 的上级。"""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_config() -> dict:
    """读取 config.json，支持三种用法：
    - 不配置：本机单机模式（数据在本机）
    - {"host": "0.0.0.0", "port": 8000}：本机做共享主机，局域网内其他人连它
    - {"server_url": "http://192.168.1.10:8000"} 或云端地址：客户端模式，直接连主机
    """
    path = os.path.join(_app_dir(), "config.json")
    if not os.path.exists(path):
        return {}
    try:
        import json
        with open(path, "r", encoding="utf-8-sig") as fh:
            cfg = json.load(fh)
        return cfg if isinstance(cfg, dict) else {}
    except Exception:
        return {}


def prepare_env(cfg: dict) -> tuple[str, str, int, str]:
    res = resource_dir()
    backend = os.path.join(res, "backend")
    data_dir = cfg.get("data_dir") or os.path.join(os.environ.get("APPDATA") or res, DATA_DIR_NAME)
    os.makedirs(data_dir, exist_ok=True)

    os.environ.pop("DATABASE_URL", None)
    os.environ["ERS_DATA_DIR"] = data_dir
    # 管理员密码以 ADMIN_PASSWORD.txt 为准，并在每次启动时同步到数据库。
    # 这样升级安装包后，README 里写的初始密码不会和旧库里的哈希对不上。
    pw_file = os.path.join(data_dir, "ADMIN_PASSWORD.txt")
    if os.path.exists(pw_file):
        try:
            with open(pw_file, "r", encoding="utf-8") as fh:
                pw = fh.read().strip()
        except Exception:
            pw = ""
        os.environ["ADMIN_PASSWORD"] = pw or DEFAULT_ADMIN_PASSWORD
    else:
        os.environ["ADMIN_PASSWORD"] = DEFAULT_ADMIN_PASSWORD

    host = str(cfg.get("host") or "127.0.0.1")
    port = int(cfg.get("port") or 0) or pick_port()
    return backend, data_dir, port, host


def main() -> None:
    cfg = load_config()
    server_url = str(cfg.get("server_url") or "").strip().rstrip("/")

    # 客户端模式：不起本地库，窗口直接连共享主机/云端，所有人共用一套数据
    if server_url:
        import webview
        window = webview.create_window(
            APP_NAME, url=server_url,
            width=WINDOW_SIZE[0], height=WINDOW_SIZE[1],
            min_size=MIN_SIZE, background_color="#F4F7FC",
        )
        webview.start()
        return

    backend, data_dir, port, host = prepare_env(cfg)
    import webview  # 必须在 chdir 之前导入，否则 pywebview 解析相对路径会失败
    sys.path.insert(0, backend)
    os.chdir(backend)

    import uvicorn
    from main import app

    config = uvicorn.Config(app, host=host, port=port, log_level="warning")
    server = uvicorn.Server(config)
    threading.Thread(target=server.run, daemon=True).start()

    window = webview.create_window(
        APP_NAME,
        html=LOADING_HTML,
        width=WINDOW_SIZE[0],
        height=WINDOW_SIZE[1],
        min_size=MIN_SIZE,
        background_color="#F4F7FC",
    )

    url = f"http://127.0.0.1:{port}/?v=20261205k"


    def repaint(*_args) -> None:
        """WebView2 在最小化恢复后偶发白屏，用一次尺寸抖动强制重绘。"""
        try:
            w, h = int(window.width), int(window.height)
            window.resize(max(w - 2, 600), h)
            time.sleep(0.12)
            window.resize(w, h)
        except Exception:
            pass

    try:
        window.events.restored += repaint
    except Exception:
        pass

    def boot() -> None:
        wait_port(port)
        time.sleep(0.3)
        window.load_url(url)

    threading.Thread(target=boot, daemon=True).start()

    webview.start()
    server.should_exit = True
    time.sleep(0.4)


def _log_path() -> str:
    base = os.path.join(os.environ.get("APPDATA") or os.path.dirname(os.path.abspath(sys.executable)), DATA_DIR_NAME)
    try:
        os.makedirs(base, exist_ok=True)
    except Exception:
        base = os.path.dirname(os.path.abspath(sys.executable))
    return os.path.join(base, "startup_error.log")


if __name__ == "__main__":
    # 打包成无控制台程序时 sys.stdout/stderr 为 None，uvicorn 的日志处理器会因此报错
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")

    try:
        main()
    except Exception:
        import traceback
        with open(_log_path(), "a", encoding="utf-8") as fh:
            fh.write("=" * 60 + "\n")
            traceback.print_exc(file=fh)
        raise




